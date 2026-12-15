"""Thread-safe live battery simulation and deterministic offline engine."""

from collections import deque
import threading
import time

from .anomaly import Detector, Fault
from .capacity import Capacity
from .capacity.forecast import forecasts
from .charging import Status, Sample, evaluate
from .pack_config import (
    DEFAULT_SCENARIO,
    SCENARIOS,
    RISK_THRESHOLDS,
    risk_level,
    variation,
)
from .pack_model import Pack, PackConfig, urban_multiplier, variable_multiplier
from .pinn_inference import load_model

CYCLE_SECONDS = 18.0  # wall-clock seconds per simulated hour at 1×
TICK_SECONDS = 0.35
HISTORY_LEN = 400
SECONDS_PER_TICK_SECOND = 3600 / CYCLE_SECONDS


class SimulationEngine:
    simulation_scale = SECONDS_PER_TICK_SECOND

    def __init__(
        self,
        background=True,
        config=None,
        scenario=DEFAULT_SCENARIO,
        healthy=False,
        detect=True,
    ):
        self.model = load_model()
        self.lock = threading.RLock()
        self.config = config or PackConfig()
        self.scenario_key = scenario
        self.healthy = healthy
        self.detect = detect
        self.running = True
        self.speed = 1.0
        self._closed = threading.Event()
        self.reset()
        if background:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    @property
    def scenario_rate(self):
        return SCENARIOS[self.scenario_key]["c_rate"]

    @property
    def ambient(self):
        override = self.config.ambient_C
        return SCENARIOS[self.scenario_key]["T_amb_C"] if override is None else override

    @property
    def t_norm(self):
        return 1 - float(self.pack.soc.mean())

    @t_norm.setter
    def t_norm(self, value):
        self.pack.soc.fill(1 - value)
        self.reference_soc = 1 - value
        self._refill = False

    def set_scenario(self, key):
        with self.lock:
            if key in SCENARIOS:
                self.scenario_key = key
                self.intervention_active = False
                self._log_event("Scenario changed", SCENARIOS[key]["name"])

    def set_running(self, running):
        with self.lock:
            self.running = running
            if not running:
                self.charge.applied = 0

    def set_speed(self, speed):
        with self.lock:
            self.speed = max(0.25, min(8.0, float(speed)))

    def reset(self):
        with self.lock:
            config = self.config
            self.params = variation(config.seed, config.size)
            self.degraded_id = min(37, config.size)
            self.pack = Pack(config, self.ambient, self.params)
            self.age = Capacity(
                self.params, config.series, config.parallel, not self.healthy
            )
            self.sim_time = 0.0
            self.cycle_count = 0
            self.degradation = self.pack.soc.copy() * 0
            self.cells = {}
            self.history = {
                i: deque(maxlen=HISTORY_LEN) for i in range(1, config.size + 1)
            }
            self.events = deque(maxlen=200)
            self.charge = Status(
                nominal_voltage=3.6 * config.series,
                max_voltage=4.2 * config.series,
                max_current=3.0 * config.parallel,
            )
            self.profile = None
            self.predictions = {}
            self.detector = Detector(config.size) if self.detect else None
            self.faults = {}
            self.active_faults = set()
            self.reference_soc = config.initial_soc
            self.intervention_active = False
            self._last_risk = dict.fromkeys(self.history, "normal")
            self._refill = False
            self._tick(0)
            self._log_event("Pack reset", "ECM and degradation reset.")

    def _log_event(self, title, detail):
        seconds = int(self.sim_time * SECONDS_PER_TICK_SECOND)
        self.events.appendleft(
            dict(
                t=f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}",
                sim_time=round(self.sim_time, 3),
                simulation_seconds=self.sim_time * self.simulation_scale,
                seed=self.config.seed,
                ambient_C=self.ambient,
                cooling=self.config.cooling,
                title=title,
                detail=detail,
            )
        )

    def _run(self):
        while not self._closed.wait(TICK_SECONDS):
            with self.lock:
                if self.running:
                    self._tick()

    def close(self):
        self._closed.set()

    def assess(self, profile, action, dt=None):
        with self.lock:
            if dt is None:
                dt = TICK_SECONDS * self.speed * SECONDS_PER_TICK_SECOND
            scheduled = profile.rated_current
            if profile.mode == "variable-current":
                scheduled *= variable_multiplier(
                    self.sim_time * SECONDS_PER_TICK_SECOND
                )
            # Search the entire compatible current interval so the returned
            # voltage constraint is independent of the user-requested current.
            volt_max = min(profile.max_voltage, self.charge.max_voltage)
            ceiling = self.pack.charge_ceiling(self.charge.max_current, dt, volt_max)
            # Report the highest predicted group voltage as the voltage limiter.
            *_, buses = self.pack.electrical_step(-ceiling, dt, self.pack.r0)
            limiting_group = int(buses.argmax())
            rows = [
                c
                | {
                    "voltage_limit_A": (
                        ceiling
                        if (c["cell_id"] - 1) // self.config.parallel == limiting_group
                        else self.charge.max_current
                    )
                }
                for c in self.cells.values()
            ]
            result = evaluate(
                profile,
                rows,
                self.capacity["soc"],
                SCENARIOS[self.scenario_key]["intervention"],
                spec=self.charge,
                parallel=self.config.parallel,
                scheduled=scheduled,
            )
            old = self.charge.last
            if (
                action != "step"
                or not old
                or (old.decision, old.factor, old.limiting_cell)
                != (result.decision, result.factor, result.limiting_cell)
            ):
                self._log_event(
                    action + " " + result.decision, " ".join(result.reasons)
                )
            if action != "evaluate":
                self.charge.last = result
                self.charge.active = result.permitted > 0
                self.profile = profile if self.charge.active else None
                self.charge.phase = (
                    "idle"
                    if not self.charge.active
                    else (
                        "CV"
                        if result.factor == "taper" and result.decision == "RESTRICTED"
                        else (
                            "variable-current"
                            if profile.mode == "variable-current"
                            else "CC"
                        )
                    )
                )
                if action == "start" or not self.charge.active:
                    self.charge.applied = 0
                if action == "start" and self.charge.active:
                    self.running = True
                    self._refill = False
            return result

    def stop_charge(self):
        with self.lock:
            self.profile = None
            self.charge.active = False
            self.charge.phase = "idle"
            self.charge.applied = 0
            self._log_event("Charging stopped", "Resuming discharge profile.")
            return self.charge.model_copy()

    def _tick(self, step=TICK_SECONDS):
        scenario = SCENARIOS[self.scenario_key]
        elapsed = step * self.speed
        dt = elapsed * SECONDS_PER_TICK_SECOND
        charging = self.charge.active
        if self._refill and not charging:
            # The scenario repeats after an idealized recharge between cycles.
            self.pack.soc.fill(1)
            self.reference_soc = 1
            if self.detector:
                self.detector.previous = None
            self.pack.polarization.fill(0)
            self._refill = False
        self._prepare_physics()
        if charging:
            result = self.assess(self.profile, "step", dt)
            self.charge.applied = result.permitted
            current = -result.permitted
            self.charge.history = (
                self.charge.history
                + [
                    Sample(
                        time=self.sim_time + elapsed,
                        requested=result.requested,
                        permitted=result.permitted,
                        applied=result.permitted,
                    )
                ]
            )[-100:]
        else:
            rate = (
                self.config.c_rate
                if self.config.c_rate is not None
                else scenario["c_rate"]
            )
            current = 3 * self.config.parallel * rate
            if self.config.discharge_profile == "urban":
                current *= urban_multiplier(self.sim_time * SECONDS_PER_TICK_SECOND)
            self.intervention_active = scenario["intervention"] and self._last_risk[
                self.degraded_id
            ] in ("warning", "critical")
            if self.intervention_active:
                current *= 0.65
            branch, _ = self.pack.split(current)
            positive = branch > 1e-9
            if positive.any():
                time_to_empty = (
                    3600
                    * self.pack.soc[positive]
                    * self.pack.capacity[positive]
                    / branch[positive]
                ).min()
                if time_to_empty <= dt and dt > 0:
                    dt = float(time_to_empty)
                    self._refill = True

        self.sim_time += elapsed
        self.reference_soc = float(
            max(
                0,
                min(
                    1,
                    self.reference_soc
                    - current * dt / (3600 * 3 * self.config.parallel),
                ),
            )
        )
        self.pack.step(current if step else 0, dt, self.ambient)
        records = {}
        for i in range(self.config.size):
            cid = i + 1
            temperature = float(self.pack.temperature[i])
            rate = float(abs(self.pack.current[i]) / self.pack.capacity[i])
            soc = float(self.pack.soc[i])
            predicted = self.model.predict_cell_state(1 - soc, rate, temperature)
            level = risk_level(
                predicted["T_C"], predicted["sigma_r_MPa"], predicted["sigma_t_MPa"]
            )
            row, col = divmod(i, self.config.columns)
            rec = dict(
                cell_id=cid,
                row=row,
                col=col,
                degradation=float(self.degradation[i]),
                T_C=predicted["T_C"],
                sigma_r_MPa=predicted["sigma_r_MPa"],
                sigma_t_MPa=predicted["sigma_t_MPa"],
                c_surface_pct=100 * predicted["c_surface_norm"],
                risk=level,
                eff_c_rate=rate,
                voltage=float(self.pack.voltage[i]),
                current_A=float(self.pack.current[i]),
                soc=soc,
                ecm_T_C=temperature,
                heat_W=float(self.pack.heat[i]),
                resistance=float(self.pack.r0[i]),
                capacity_ah=float(self.pack.capacity[i]),
            )
            records[cid] = rec
            if level != self._last_risk[cid] and (
                cid == self.degraded_id or level in ("warning", "critical")
            ):
                self._log_event(
                    f"Cell {cid} risk → {level}",
                    f"PINN temperature {rec['T_C']:.2f} °C.",
                )
            self._last_risk[cid] = level
            self.history[cid].append({"t": round(self.sim_time, 3), **rec})

        self.capacity = self.age.update(list(records.values()), 1 - self.t_norm)
        if self._refill:
            self.cycle_count += 1
            if not self.healthy:
                self.degradation[self.degraded_id - 1] = min(
                    1.0,
                    self.degradation[self.degraded_id - 1]
                    + scenario["degraded_increment"],
                )
                self.age.finish(self.cycle_count)
                self.predictions = forecasts(self.age.rows)
        self.capacity.update(
            cycle_count=self.cycle_count, watch_C=RISK_THRESHOLDS["T_watch_C"]
        )
        self.cells = records
        self._rank_anomalies()
        if self.detector:
            self.detector.update(self)

    def _prepare_physics(self):
        self.pack.capacity[:] = self.age.q0 * self.age.soh
        self.pack.resistance_multiplier[:] = (2 - self.age.soh) * (1 + self.degradation)
        self.pack.cooling_multiplier[:] = 1
        self.pack.external_heat[:] = 0
        for key, fault in self.faults.items():
            if fault.onset_s <= self.sim_time * self.simulation_scale:
                fault.apply(self.pack)
                if key not in self.active_faults:
                    self.active_faults.add(key)
                    self._log_event(f"Fault active · cell {fault.cell_id}", fault.kind)

    def inject_fault(self, fault: Fault):
        with self.lock:
            if fault.cell_id not in self.cells:
                raise ValueError("Cell is outside the current pack")
            key = (fault.cell_id, fault.kind)
            self.active_faults.discard(key)
            self.faults[key] = fault
            self._log_event(f"Fault scheduled · cell {fault.cell_id}", fault.kind)

    def clear_faults(self, cell_id=None):
        with self.lock:
            for key in list(self.faults):
                if cell_id is None or key[0] == cell_id:
                    del self.faults[key]
                    self.active_faults.discard(key)
            self._log_event(
                "Faults cleared", f"Cell {cell_id}" if cell_id else "All cells"
            )

    def fault_truth(self):
        return [
            fault.model_dump() | {"active": key in self.active_faults}
            for key, fault in self.faults.items()
        ]

    def _rank_anomalies(self):
        """Phase I baseline. Rank by positive PINN temperature deviation."""
        import numpy as np

        self.median_T = float(np.median([c["T_C"] for c in self.cells.values()]))
        self.ranking = sorted(
            ((c["cell_id"], c["T_C"] - self.median_T) for c in self.cells.values()),
            key=lambda x: -x[1],
        )[:5]

    def snapshot(self):
        with self.lock:
            scenario = SCENARIOS[self.scenario_key]
            return dict(
                anomaly=self.detector.rows if self.detector else [],
                faults=self.fault_truth(),
                series=self.config.series,
                parallel=self.config.parallel,
                scenario=self.scenario_key,
                scenario_name=scenario["name"],
                scenario_description=scenario["description"],
                sim_time=round(self.sim_time, 3),
                simulation_seconds=self.sim_time * self.simulation_scale,
                seed=self.config.seed,
                ambient_C=self.ambient,
                cooling=self.config.cooling,
                running=self.running,
                speed=self.speed,
                cycle_count=self.cycle_count,
                t_norm=self.t_norm,
                intervention_active=self.intervention_active,
                degraded_cell_id=self.degraded_id,
                charging=self.charge.model_dump(),
                capacity=self.capacity,
                cell_history_soh=[row[:, 0].tolist() for row in self.age.rows],
                forecasts=self.predictions,
                events=self.event_log(),
                cells=list(self.cells.values()),
                median_T=self.median_T,
                ranking=[
                    dict(cell_id=cid, deviation_C=delta) for cid, delta in self.ranking
                ],
            )

    def cell_history(self, cell_id):
        with self.lock:
            return list(self.history.get(cell_id, []))

    def event_log(self):
        with self.lock:
            return list(self.events)


_engine = None
_guard = threading.Lock()


def get_engine():
    global _engine
    with _guard:
        if _engine is None:
            _engine = SimulationEngine()
        return _engine
