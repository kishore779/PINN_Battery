"""1RC circuit and lumped cell temperatures. Positive current discharges."""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from ..pack_config import SERIES, PARALLEL, SEED, variation

ARTIFACT = Path(__file__).with_name("chen2020.json")
CELL_MAX_V = 4.2
CELL_NOMINAL_V = 3.6


@lru_cache
def parameters():
    return json.loads(ARTIFACT.read_text())


def ocv(soc, params=None):
    table = (params or parameters())["ocv"]
    return np.interp(soc, table["soc"], table["voltage_V"])


@dataclass(frozen=True)
class PackConfig:
    series: int = SERIES
    parallel: int = PARALLEL
    seed: int = SEED
    ambient_C: float | None = None
    initial_soc: float = 1.0
    cooling: float = 1.0
    discharge_profile: str = "CC"
    c_rate: float | None = None

    @property
    def size(self):
        return self.series * self.parallel

    @property
    def columns(self):
        return int(np.ceil(np.sqrt(self.size)))


def urban_multiplier(seconds):
    # 120-second repeat with stop, launch, cruise, coast and stop.
    return float(
        np.interp(
            seconds % 120, [0, 10, 25, 38, 75, 95, 120], [0, 0, 1.6, 0.8, 0.8, 0, 0]
        )
    )


def variable_multiplier(seconds):
    # Illustrative scheduled charger request, before current and voltage limits.
    return float(np.interp(seconds % 600, [0, 120, 420, 600], [0.6, 1, 1, 0.6]))


class Pack:
    def __init__(self, config, ambient_C, cells=None, params=None):
        self.config = config
        self.params = params or parameters()
        self.cells = variation(config.seed, config.size) if cells is None else cells
        self.capacity, self.r0_reference, self.cooling = self.cells.T.copy()
        self.soc = np.full(config.size, config.initial_soc, dtype=float)
        self.temperature = np.full(config.size, ambient_C, dtype=float)
        self.polarization = np.zeros(config.size)
        self.current = np.zeros(config.size)
        self.heat = np.zeros(config.size)
        self.voltage = ocv(self.soc, self.params)
        self.resistance_multiplier = np.ones(config.size)
        self.cooling_multiplier = np.ones(config.size)
        self.external_heat = np.zeros(config.size)
        edges = [
            (i, j)
            for i in range(config.size)
            for j in ([i + 1] if (i + 1) % config.columns else [])
            + [i + config.columns]
            if j < config.size
        ]
        self.left, self.right = np.asarray(edges, dtype=int).reshape(-1, 2).T

    @property
    def r0(self):
        return (
            self.r0_reference
            * self.resistance_multiplier
            * np.exp(
                np.clip(1400 * (1 / (273.15 + self.temperature) - 1 / 298.15), -2, 2)
            )
        )

    def split(self, current, emf=None, resistance=None):
        """Solve equal terminal voltage and KCL in each parallel group."""
        if emf is None:
            emf = ocv(self.soc, self.params) - self.polarization
        shape = (self.config.series, self.config.parallel)
        conductance = 1 / (self.r0 if resistance is None else resistance).reshape(shape)
        source = emf.reshape(shape)
        bus = ((source * conductance).sum(axis=1) - current) / conductance.sum(axis=1)
        return ((source - bus[:, None]) * conductance).ravel(), bus

    def electrical_step(self, current, dt, resistance):
        branch, _ = self.split(current, resistance=resistance)
        r1 = self.params["r1_ohm"]
        tau = r1 * self.params["c1_F"]
        decay = np.exp(-dt / tau)
        equilibrium = branch * r1
        delta = self.polarization - equilibrium
        soc = np.clip(self.soc - branch * dt / (3600 * self.capacity), 0, 1)
        polarization = equilibrium + delta * decay
        # Mean power in R1 over the step, using the exact RC solution.
        avg_exp = -np.expm1(-dt / tau) * tau / dt if dt else 1
        avg_exp2 = -np.expm1(-2 * dt / tau) * tau / (2 * dt) if dt else 1
        heat = branch**2 * resistance + np.maximum(
            0,
            (equilibrium**2 + 2 * equilibrium * delta * avg_exp + delta**2 * avg_exp2)
            / r1,
        )
        _, bus = self.split(current, ocv(soc, self.params) - polarization, resistance)
        return branch, soc, polarization, heat, bus

    def charge_ceiling(self, requested, dt, max_pack_voltage):
        """Find maximum charging current under cell and pack bus limits."""
        resistance = self.r0

        def fits(current):
            branch, _, _, _, end = self.electrical_step(-current, dt, resistance)
            _, start = self.split(-current, resistance=resistance)
            return (
                np.maximum(start, end).max() <= CELL_MAX_V
                and max(start.sum(), end.sum()) <= max_pack_voltage
                and np.all(self.soc - branch * dt / (3600 * self.capacity) <= 1 + 1e-10)
            )

        if fits(requested):
            return requested
        low, high = 0.0, requested
        for _ in range(25):
            middle = (low + high) / 2
            if fits(middle):
                low = middle
            else:
                high = middle
        return low

    def step(self, current, dt, ambient_C):
        resistance = self.r0
        branch, soc, polarization, heat, bus = self.electrical_step(
            current, dt, resistance
        )
        self.current, self.soc, self.polarization, self.heat = (
            branch,
            soc,
            polarization,
            heat,
        )
        self.voltage = np.repeat(bus, self.config.parallel)
        # Pair conduction conserves thermal energy. Loss to ambient is integrated
        # analytically per substep with the pair flux held constant.
        mass = self.params["thermal_capacity_J_K"]
        cooling = (
            self.params["cooling_W_K"]
            * self.cooling
            * self.config.cooling
            * self.cooling_multiplier
        )
        substeps = max(1, int(np.ceil(dt / 5)))
        duration = dt / substeps
        for _ in range(substeps):
            flow = 0.12 * (self.temperature[self.right] - self.temperature[self.left])
            power = self.heat + self.external_heat
            np.add.at(power, self.left, flow)
            np.add.at(power, self.right, -flow)
            z = cooling * duration / mass
            response = np.divide(-np.expm1(-z), z, out=np.ones_like(z), where=z != 0)
            self.temperature += (
                response
                * duration
                / mass
                * (power - cooling * (self.temperature - ambient_C))
            )
        return self.voltage
