"""Run reproducible validation, write JSON, then render its tables and figures."""

import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import torch

from digital_twin.anomaly import Fault
from digital_twin.charging import Profile, evaluate, limits
from digital_twin.pack_config import risk_level
from digital_twin.pack_model import PackConfig
from digital_twin.pinn_inference import load_model
from digital_twin.simulation_engine import SimulationEngine
from scripts import evaluate_anomaly, validate_capacity_pybamm, validate_ecm
from tests.test_phase2 import BASE, CASES, cell

RESULTS = Path("results")
DOCS = Path("docs")


def save(name, data):
    (RESULTS / (name + ".json")).write_text(json.dumps(data, indent=2) + "\n")


def load(name):
    return json.loads((RESULTS / (name + ".json")).read_text())


def benchmark_pinn():
    model = load_model()
    sample_count = 121
    duration = 720
    raw_times = np.linspace(0, duration, sample_count)
    # The PINN has no whole-cell voltage output. The benchmark compares runtime
    # for temperature traces of the same length, not equivalent model capability.
    model.predict(1.0, raw_times / 3600, 1.0, 25.0)
    pinn_trials, spme_trials, temperature_rmse = [], [], []
    for _ in range(5):
        start = time.perf_counter()
        predicted = model.predict(1.0, raw_times / 3600, 1.0, 25.0)["T_C"]
        pinn_trials.append(time.perf_counter() - start)
        _, _, temp, elapsed = validate_ecm.simulate(1.0, 25.0, 0.85, duration)
        spme_trials.append(elapsed)
        temperature_rmse.append(float(np.sqrt(np.mean((predicted - temp) ** 2))))
    save(
        "pinn_speed",
        dict(
            samples=sample_count,
            duration_s=duration,
            repeats=len(pinn_trials),
            comparison="Warmed temperature inference vs full SPMe build/solve; different model outputs",
            pinn_seconds=pinn_trials,
            spme_seconds=spme_trials,
            pinn_median_s=statistics.median(pinn_trials),
            spme_median_s=statistics.median(spme_trials),
            speedup=statistics.median(spme_trials) / statistics.median(pinn_trials),
            temperature_rmse_C=statistics.mean(temperature_rmse),
        ),
    )


def validate_charging():
    rows = []
    for key, value, expected in CASES:
        profile = Profile(**(BASE | ({key: value} if key in BASE else {})))
        candidate = cell(37)
        if key in candidate:
            candidate[key] = value
        candidate["risk"] = risk_level(
            candidate["T_C"], candidate["sigma_r_MPa"], candidate["sigma_t_MPa"]
        )
        cells = [cell(1), candidate]
        soc = value if key == "soc" else 0.5
        decision = evaluate(profile, cells, soc)
        ceiling = min(
            profile.rated_current, *(v for c in cells for v in limits(c, soc).values())
        )
        rows.append(
            dict(
                field=key,
                value=value,
                expected=expected,
                observed=decision.decision,
                permitted_A=decision.permitted,
                ceiling_A=ceiling,
                violation=decision.permitted > ceiling + 1e-12,
            )
        )
    fault_cases = []
    for label, seed, severity in [
        ("strong resistance fault", 65, 1.0),
        ("mild resistance fault", 65, 0.2),
        ("healthy control", 65, 0.0),
    ]:
        e = SimulationEngine(False, PackConfig(4, 1, initial_soc=0.6), healthy=True)
        profile = Profile(
            nominal_voltage=14.4, max_voltage=16.8, rated_current=0.8, mode="CC-CV"
        )
        before = e.assess(profile, "evaluate")
        if severity:
            e.inject_fault(
                Fault(
                    cell_id=3,
                    kind="resistance",
                    onset_s=70,
                    severity=severity,
                    seed=seed,
                )
            )
        for _ in range(7):
            e._tick()
        after = e.assess(profile, "evaluate")
        fault_cases.append(
            dict(
                case=label,
                seed=seed,
                severity=severity,
                status=e.cells[3]["anomaly_status"],
                before=before.model_dump(),
                after=after.model_dump(),
                violation=after.permitted
                > min(after.requested, *after.limits.values()) + 1e-12,
            )
        )
    save(
        "charging_validation",
        dict(
            source="Expected labels come from our own simulation policy. These are consistency checks.",
            correct=sum(r["observed"] == r["expected"] for r in rows),
            labelled_cases=len(rows),
            violations=sum(r["violation"] for r in rows + fault_cases),
            cases=rows,
            fault_coupling=fault_cases,
        ),
    )


def charts(capacity, anomaly):
    figure_dir = RESULTS / "figures"
    figure_dir.mkdir(exist_ok=True)
    fig, axes = plt.subplots(
        1,
        len(capacity["conditions"]),
        figsize=(11, 3.6),
        sharey=True,
        layout="constrained",
    )
    for ax, c in zip(axes, capacity["conditions"]):
        ref = np.asarray(c["reference_capacity_ah"])
        est = np.asarray(c["estimator_capacity_ah"])
        cycles = np.arange(1, len(ref) + 1)
        ax.plot(cycles, 100 * (1 - ref / ref[0]), label="SPMe SEI", lw=2)
        ax.plot(cycles, 100 * (1 - est / ref[0]), label="Twin estimator", lw=2)
        ax.set(title=f"{c['c_rate']:g}C • {c['ambient_C']:g} °C", xlabel="Cycle")
        ax.grid(alpha=0.25)
    axes[0].set_ylabel("Capacity loss relative to cycle 1 (%)")
    axes[-1].legend()
    fig.savefig(figure_dir / "capacity_fade.png", dpi=180)
    plt.close(fig)
    metrics = anomaly["metrics"]
    fig, ax = plt.subplots(figsize=(8, 3.6), layout="constrained")
    x = np.arange(len(metrics))
    for i, k in enumerate(("precision", "recall", "f1", "false_alarm_rate")):
        ax.bar(
            x + (i - 1.5) * 0.18,
            [v[k] for v in metrics.values()],
            0.18,
            label=k.replace("_", " ").capitalize(),
        )
    ax.set_xticks(x, list(metrics), fontsize=9)
    ax.set_ylim(0, 1)
    ax.legend(ncol=2)
    ax.grid(axis="y", alpha=0.25)
    fig.savefig(figure_dir / "anomaly_benchmarks.png", dpi=180)
    plt.close(fig)


def table(headers, rows):
    return "\n".join(
        [
            "| " + " | ".join(headers) + " |",
            "|" + "|".join(["---"] * len(headers)) + "|",
            *["| " + " | ".join(str(v) for v in row) + " |" for row in rows],
        ]
    )


def render():
    ecm = load("ecm_validation")
    anomaly = load("anomaly_eval")
    capacity = load("capacity_validation")
    timing = load("pinn_speed")
    charging = load("charging_validation")
    pytest = load("pytest")
    charts(capacity, anomaly)
    ecm_table = table(
        [
            "C-rate",
            "Ambient °C",
            "Initial SOC",
            "Voltage RMSE V",
            "Temperature RMSE °C",
        ],
        [
            (
                c["c_rate"],
                c["ambient_C"],
                c["initial_soc"],
                f'{c["voltage_rmse_V"]:.5f}',
                f'{c["temperature_rmse_C"]:.4f}',
            )
            for c in ecm["conditions"]
        ],
    )
    cap_table = table(
        [
            "C-rate",
            "Ambient °C",
            "Cycles",
            "Capacity MAE Ah",
            "SPMe final fade",
            "Twin final fade",
        ],
        [
            (
                c["c_rate"],
                c["ambient_C"],
                c["cycles"],
                f'{c["capacity_mae_ah"]:.6f}',
                f'{c["end_reference_fade_pct"]:.3f}%',
                f'{c["end_estimator_fade_pct"]:.3f}%',
            )
            for c in capacity["conditions"]
        ],
    )
    models = capacity["spme_forecast"]

    def forecast_table(report):
        return table(
            ["Model", "SOH MAE", "SOH RMSE", "MAPE %", "Capacity MAE Ah"],
            [
                (
                    key,
                    *[
                        f"{values[k]:.6f}"
                        for k in ("mae_soh", "rmse_soh", "mape_pct", "mae_ah")
                    ],
                )
                for key, values in report["metrics"].items()
            ],
        )

    anomaly_table = table(
        [
            "Detector",
            "Precision",
            "Recall",
            "F1",
            "False alarm rate",
            "Mean delay s",
            "Top 1",
            "Top 3",
            "Missed runs",
        ],
        [
            (
                n,
                *[
                    f"{m[k]:.2%}"
                    for k in ("precision", "recall", "f1", "false_alarm_rate")
                ],
                (
                    "—"
                    if m["mean_detection_s"] is None
                    else f'{m["mean_detection_s"]:.1f}'
                ),
                f'{m["top1"]:.2%}',
                f'{m["top3"]:.2%}',
                m["missed_runs"],
            )
            for n, m in anomaly["metrics"].items()
        ],
    )
    cases = table(
        ["Field", "Value", "Expected", "Observed", "Permitted A"],
        [
            (
                r["field"],
                r["value"],
                r["expected"],
                r["observed"],
                f'{r["permitted_A"]:.3f}',
            )
            for r in charging["cases"]
        ],
    )
    coupling = table(
        [
            "Case",
            "Fault cell status",
            "Before",
            "After",
            "Permitted A",
            "Limiting factor",
        ],
        [
            (
                r["case"],
                r["status"],
                r["before"]["decision"],
                r["after"]["decision"],
                f'{r["after"]["permitted"]:.3f}',
                r["after"]["factor"],
            )
            for r in charging["fault_coupling"]
        ],
    )
    capacity_winner = min(
        models["metrics"], key=lambda k: models["metrics"][k]["mae_soh"]
    )
    nasa = capacity["nasa"]
    nasa_table = (
        ("\n" + forecast_table(nasa["forecast"])) if nasa["forecast"]["metrics"] else ""
    )
    body = f"""## Pack electrical and thermal response

The fitted Chen2020 rest-voltage table and 1RC parameters were checked on three held-out SPMe conditions.

{ecm_table}

## PINN timing

Median PINN temperature inference was {timing['pinn_median_s']*1000:.3f} ms versus {timing['spme_median_s']*1000:.2f} ms for SPMe construction and solve over {timing['samples']} output points. The ratio was {timing['speedup']:.1f}×. These are different model workloads. Temperature RMSE for the benchmark condition was {timing['temperature_rmse_C']:.3f} °C.

## Independent capacity and forecasting check

The reference is Chen2020 SPMe with solvent-diffusion-limited SEI. Capacity is the discharged Ah in each cycle. The estimator starts at the measured first-cycle capacity for each condition. Capacity MAE across later cycles is **{capacity['capacity_mae_ah']:.6f} Ah**.

{cap_table}

The two recurrent models retain their original synthetic training data and are evaluated against {models['evaluated_windows']} windows from separate SPMe trajectories at +{models['horizon_cycles']} cycles. **{capacity_winner.capitalize()} has the lowest SOH MAE on this benchmark.**

{forecast_table(models)}

NASA PCoE status — {nasa['status']}. Files used: {', '.join(nasa['files']) or 'none'}.{nasa_table}

![Capacity fade from the result JSON](../results/figures/capacity_fade.png)

## Anomaly detection

The pointwise threshold was fitted on healthy seeds to target {anomaly['target_false_alarm_rate']:.1%} false alarms before hysteresis. The table reports held-out cell-and-time samples. Delay includes detected episodes and top-k is measured at the final observation of each fault run.

{anomaly_table}

![Detector comparison generated from the results](../results/figures/anomaly_benchmarks.png)
"""
    charges = f"""## Charging checks

Expected labels come from our own simulated policy and serve as policy consistency checks. {charging['correct']}/{charging['labelled_cases']} labels matched with {charging['violations']} current ceiling violations across the labelled table and fault-coupling runs.

{coupling}

### Labelled policy cases

{cases}
"""
    limitations = """## Limitations

SPMe is a simulation reference. Thermal parameters fitted on a 5 Ah Chen2020 cell are reused in the seeded virtual pack, which uses approximately 3 Ah cells. The deployed PINN was trained on discharge and can extrapolate during charging and fault conditions. Healthy reference bands cover a finite CC-discharge grid, with peer and rate-of-change features used in charge. Weak capacity and cooling mechanisms can be missed. Real pack, charger, and physical-safety validation remain open.
"""
    (DOCS / "PHASE2_VALIDATION.md").write_text(
        "# Phase II validation\n\nGenerated by `python -m scripts.run_validation` from `results/*.json`.\n\n"
        + body
        + "\n"
        + charges
        + "\n"
        + limitations
        + "\n## Verification\n\n```text\n"
        + pytest["summary"]
        + "\n```\n"
    )
    paper_intro = """# Phase II paper results draft

A configurable 1RC pack model supplies Coulomb-counted SOC, cell voltage and a lumped thermal state. The previously trained PINN observes effective C-rate and ECM cell temperature. The detector combines standardized healthy-model residuals, peer variation, rate of change and diffusion and thermal residuals. Per-cell current ceilings gate the simulated charger. Repeatable scenario outcomes and PDF summaries are stored through the same backend.

"""
    (DOCS / "PAPER_RESULTS_DRAFT.md").write_text(
        paper_intro + body + "\n" + charges.split("### Labelled")[0] + limitations
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Render documentation using existing results",
    )
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    if not args.render_only:
        torch.set_num_threads(1)
        validate_ecm.run()
        benchmark_pinn()
        evaluate_anomaly.run()
        validate_capacity_pybamm.run()
        validate_charging()
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"], text=True, capture_output=True
        )
        print(completed.stdout, end="")
        print(completed.stderr, end="", file=sys.stderr)
        save(
            "pytest",
            dict(
                exit_code=completed.returncode,
                summary=completed.stdout.strip().splitlines()[-1],
                output=completed.stdout,
            ),
        )
        completed.check_returncode()
    render()


if __name__ == "__main__":
    main()
