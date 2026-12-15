"""Compare Phase II ageing and forecasts with independent PyBaMM SEI cycling."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import pybamm
from scipy.io import loadmat
import torch

from digital_twin.capacity import advance
from digital_twin.capacity.forecast import H, WINDOW, baselines, predict
from digital_twin.pack_model import Pack, PackConfig
from digital_twin.pinn_inference import load_model

OUTPUT = Path("results/capacity_validation.json")
CONDITIONS = [(0.6, 15), (1.0, 25), (1.5, 35)]
CYCLES = 34


def spme_cycles(rate, ambient, count):
    params = pybamm.ParameterValues("Chen2020")
    params.update(
        {
            "Ambient temperature [K]": ambient + 273.15,
            "Initial temperature [K]": ambient + 273.15,
        }
    )
    model = pybamm.lithium_ion.SPMe(
        options={
            "SEI": "solvent-diffusion limited",
            "thermal": "lumped",
            "heat of mixing": "true",
        }
    )
    protocol = (
        f"Discharge at {rate}C until 2.75 V",
        "Rest for 5 minutes",
        "Charge at 0.6C until 4.15 V",
        "Hold at 4.15 V until C/15",
        "Rest for 5 minutes",
    )
    experiment = pybamm.Experiment([protocol] * count, period="1 minute")
    sim = pybamm.Simulation(model, parameter_values=params, experiment=experiment)
    solution = sim.solve(initial_soc=0.96, calc_esoh=False)
    capacity, feature_rows = [], []
    pinn = load_model()
    nominal_Ah = float(params["Nominal cell capacity [A.h]"])
    ecm = Pack(
        PackConfig(1, 1, initial_soc=0.96), ambient, np.array([[nominal_Ah, 0.04, 1.0]])
    )
    for cycle in solution.cycles:
        if cycle is None or not cycle.steps or cycle.steps[0].t.size < 2:
            continue
        step = cycle.steps[0]
        q = step["Discharge capacity [A.h]"].entries
        capacity.append(float(q[-1] - q[0]))
        temperature, c_rate, stress = [], [], []
        for part in cycle.steps:
            if part.t.size < 2:
                continue
            ts = np.linspace(part.t[0], part.t[-1], 16)
            for j, dt in enumerate(np.diff(ts, prepend=ts[0])):
                amps = float(part["Current [A]"](ts[j]))
                ecm.step(amps, dt, ambient)
                cr = abs(amps) / nominal_Ah
                st = pinn.predict_cell_state(
                    1 - float(ecm.soc[0]), cr, float(ecm.temperature[0])
                )
                temperature.append(st["T_C"])
                c_rate.append(cr)
                stress.append(max(abs(st["sigma_r_MPa"]), abs(st["sigma_t_MPa"])))
        feature_rows.append([np.mean(temperature), np.mean(c_rate), max(stress), 0.04])
    if len(capacity) < count:
        raise RuntimeError(f"SPMe completed only {len(capacity)} of {count} cycles")
    return np.asarray(capacity), np.asarray(feature_rows)


def forecast_metrics(trajectories):
    windows, truths, initial = [], [], []
    for rows, q0 in trajectories:
        for end in range(WINDOW, len(rows) - H + 1):
            windows.append(rows[end - WINDOW : end])
            truths.append(rows[end + H - 1, 0])
            initial.append(q0)
    if not windows:
        return {"evaluated_windows": 0, "metrics": {}}
    x, truth, q0 = np.stack(windows), np.asarray(truths), np.asarray(initial)
    estimates = baselines(x) | {name: predict(x, name) for name in ("gru", "lstm")}
    result = {}
    for name, est in estimates.items():
        delta = est[:, -1] - truth
        result[name] = dict(
            mae_soh=float(np.abs(delta).mean()),
            rmse_soh=float(np.sqrt(np.mean(delta**2))),
            mape_pct=float(100 * np.mean(np.abs(delta) / np.maximum(truth, 1e-9))),
            mae_ah=float(np.abs(delta * q0).mean()),
        )
    return {"horizon_cycles": H, "evaluated_windows": len(x), "metrics": result}


def nasa_trajectories(root):
    # NASA MATLAB discharge structs and a documented tidy CSV export are both
    # optional. Recorded T/current drive the PINN when present. Resistance and
    # stress are derived proxies, since these fields are not measured per cycle.
    paths = sorted(
        {*root.rglob("B[0-9][0-9][0-9][0-9].mat"), *root.rglob("*nasa*.csv")}
    )
    trajectories, files, errors = [], [], []
    pinn = load_model()
    for path in paths:
        raw = []
        try:
            if path.suffix == ".mat":
                packed = loadmat(path, simplify_cells=True)
                cell = packed.get(path.stem) or next(
                    v for k, v in packed.items() if not k.startswith("__")
                )
                cycles = cell["cycle"]
                for step in (
                    cycles if isinstance(cycles, (list, np.ndarray)) else [cycles]
                ):
                    if step["type"] != "discharge":
                        continue
                    values = step["data"]
                    raw.append(
                        (
                            float(values["Capacity"]),
                            float(np.mean(values["Temperature_measured"])),
                            float(np.mean(np.abs(values["Current_measured"]))),
                        )
                    )
            else:
                with path.open(newline="") as stream:
                    for row in csv.DictReader(stream):
                        raw.append(
                            (
                                float(row["capacity_ah"]),
                                float(row["mean_temp_C"]),
                                float(row["mean_current_A"]),
                            )
                        )
            valid = [row for row in raw if np.isfinite(row).all() and row[0] > 0]
            if len(valid) < WINDOW + H:
                raise ValueError(f"Only {len(valid)} usable cycles")
            q0 = valid[0][0]
            rows = []
            for q, temp, amps in valid:
                rate = abs(amps) / q0
                stress = max(
                    max(abs(p["sigma_t_MPa"]), abs(p["sigma_r_MPa"]))
                    for p in (
                        pinn.predict_cell_state(t, rate, temp) for t in (0.2, 0.5, 0.8)
                    )
                )
                rows.append([q / q0, temp, rate, stress, 0.04 * (2 - q / q0)])
            trajectories.append((np.asarray(rows), q0))
            files.append(str(path))
        except (ValueError, KeyError, StopIteration, TypeError, OSError) as exc:
            errors.append({"file": str(path), "error": str(exc)})
    return trajectories, files, errors


def run(count=CYCLES):
    torch.set_num_threads(1)
    results, trajectories, errors = [], [], []
    for rate, ambient in CONDITIONS:
        ref, features = spme_cycles(rate, ambient, count)
        q0 = ref[0]
        h = 1.0
        fade = [q0]
        for temp, cr, stress, r in features[1:]:
            h = float(
                advance(
                    np.array([h]),
                    np.array([temp]),
                    np.array([cr]),
                    np.array([stress]),
                    np.array([r]),
                )[0, 0]
            )
            fade.append(h * q0)
        d = np.asarray(fade) - ref
        errors.extend(d[1:].tolist())
        soh = ref / q0
        features[:, 3] *= 2 - soh
        trajectories.append((np.column_stack((soh, features)), q0))
        results.append(
            dict(
                c_rate=rate,
                ambient_C=ambient,
                cycles=len(ref),
                capacity_mae_ah=float(np.abs(d[1:]).mean()),
                end_reference_fade_pct=float(100 * (1 - ref[-1] / q0)),
                end_estimator_fade_pct=float(100 * (1 - fade[-1] / q0)),
                reference_capacity_ah=ref.tolist(),
                estimator_capacity_ah=fade,
            )
        )
        print(
            f"{rate:g} C at {ambient:g} °C: {len(ref)} cycles, MAE {np.abs(d[1:]).mean():.6f} Ah",
            flush=True,
        )
    nasa, files, unusable = nasa_trajectories(Path("data"))
    report = dict(
        reference="Chen2020 SPMe with solvent-diffusion-limited SEI",
        pybamm_version=pybamm.__version__,
        capacity_mae_ah=float(np.mean(np.abs(errors))),
        conditions=results,
        spme_forecast=forecast_metrics(trajectories),
        nasa=dict(
            files=files,
            unusable=unusable,
            status="evaluated" if files else "No usable NASA PCoE file under data/",
            forecast=forecast_metrics(nasa),
        ),
    )
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycles", type=int, default=CYCLES)
    run(parser.parse_args().cycles)
