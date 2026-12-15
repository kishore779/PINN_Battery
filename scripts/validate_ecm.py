"""Fit the rest-voltage table and run three held-out SPMe comparisons."""

import json
from pathlib import Path
import time

import numpy as np
import pybamm
from scipy.optimize import least_squares

from digital_twin.pack_model import ARTIFACT, Pack, PackConfig

RESULT = Path("results/ecm_validation.json")


def simulate(rate, ambient, initial_soc, duration, model_options=None):
    params = pybamm.ParameterValues("Chen2020")
    params.update(
        {
            "Current function [A]": rate * params["Nominal cell capacity [A.h]"],
            "Ambient temperature [K]": ambient + 273.15,
            "Initial temperature [K]": ambient + 273.15,
        }
    )
    model = pybamm.lithium_ion.SPMe(options=model_options or {"thermal": "lumped"})
    simulation = pybamm.Simulation(model, parameter_values=params)
    start = time.perf_counter()
    solution = simulation.solve([0, duration], initial_soc=initial_soc)
    elapsed = time.perf_counter() - start
    times = np.linspace(0, solution.t[-1], 121)
    voltage = solution["Terminal voltage [V]"](times)
    temperature = solution["Volume-averaged cell temperature [K]"](times) - 273.15
    return times, voltage, temperature, elapsed


def response(params, r0, rate, ambient, initial_soc, times):
    pack = Pack(
        PackConfig(1, 1, initial_soc=initial_soc),
        ambient,
        np.array([[5.0, r0, 1.0]]),
        params,
    )
    voltage, temperature = [], []
    for dt in np.diff(times, prepend=0):
        voltage.append(float(pack.step(rate * 5, dt, ambient)[0]))
        temperature.append(float(pack.temperature[0]))
    return np.array(voltage), np.array(temperature)


def fit():
    soc = np.linspace(0.001, 0.999, 41)
    voltage = [float(simulate(0, 25, float(z), 1)[1][-1]) for z in soc]
    # Use the open-circuit equilibrium at the close interior endpoints for the
    # 0 and 1 lookup values, avoiding SPMe cutoff events at exact endpoints.
    params = {
        "parameter_set": "Chen2020",
        "model": "PyBaMM SPMe",
        "pybamm_version": pybamm.__version__,
        "ocv": {
            "soc": [0, *soc.tolist(), 1],
            "voltage_V": [voltage[0], *voltage, voltage[-1]],
        },
    }
    times, target_v, target_t, _ = simulate(1, 25, 0.80, 600)

    def calibrated(values):
        return params | dict(
            zip(
                ["r0_ohm", "r1_ohm", "c1_F", "thermal_capacity_J_K", "cooling_W_K"],
                values.tolist(),
            )
        )

    def residual(values):
        candidate = calibrated(values)
        v, t = response(candidate, candidate["r0_ohm"], 1, 25, 0.80, times)
        return np.r_[(v - target_v) / 0.03, (t - target_t) / 2]

    fit_result = least_squares(
        residual,
        [0.03, 0.02, 3500, 70, 0.15],
        bounds=([0.001, 0.001, 100, 20, 0.001], [0.15, 0.15, 30000, 180, 1.5]),
    )
    return calibrated(fit_result.x)


def run(refit=False):
    params = (
        fit() if refit or not ARTIFACT.exists() else json.loads(ARTIFACT.read_text())
    )
    ARTIFACT.write_text(json.dumps(params, indent=2) + "\n")
    results = []
    for rate, ambient, initial_soc in [
        (0.5, 15, 0.75),
        (1.5, 35, 0.90),
        (-0.5, 25, 0.30),
    ]:
        times, ref_v, ref_t, elapsed = simulate(rate, ambient, initial_soc, 720)
        v, t = response(params, params["r0_ohm"], rate, ambient, initial_soc, times)
        results.append(
            dict(
                c_rate=rate,
                ambient_C=ambient,
                initial_soc=initial_soc,
                duration_s=float(times[-1]),
                samples=len(times),
                spme_elapsed_s=elapsed,
                voltage_rmse_V=float(np.sqrt(np.mean((v - ref_v) ** 2))),
                temperature_rmse_C=float(np.sqrt(np.mean((t - ref_t) ** 2))),
            )
        )
    report = {
        "reference": "Chen2020 lumped SPMe",
        "pybamm_version": pybamm.__version__,
        "conditions": results,
    }
    RESULT.parent.mkdir(exist_ok=True)
    RESULT.write_text(json.dumps(report, indent=2) + "\n")
    print(RESULT.read_text())
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--refit", action="store_true")
    run(parser.parse_args().refit)
