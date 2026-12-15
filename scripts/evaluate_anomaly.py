"""Calibrate on healthy seeds, then compare three detectors on separate runs."""

from collections import defaultdict, deque
import json
from pathlib import Path

import numpy as np
import torch

from digital_twin.anomaly import (
    ARTIFACT,
    KINDS,
    SIGNALS,
    Detector,
    Fault,
    condition_band,
    contributions,
    observations,
)
from digital_twin.pack_config import SCENARIOS
from digital_twin.pack_model import PackConfig
from digital_twin.simulation_engine import SimulationEngine

GRID = np.linspace(0, 1, 26)
CONDITIONS = [
    (s, SCENARIOS[s]["c_rate"] + d, SCENARIOS[s]["T_amb_C"] + a)
    for s in ("S1", "S2", "S3", "S4")
    for d, a in [(0, 0), (0.15, 3)]
]
NAMES = (
    "Reference residuals",
    "Median temperature baseline",
    "Signal-statistics baseline",
)
TARGET = 0.01
STEPS = 45


def engine_for(seed, condition, detector=None):
    scenario, rate, ambient = condition
    engine = SimulationEngine(
        False,
        PackConfig(3, 3, seed, ambient, c_rate=rate),
        scenario,
        healthy=True,
        detect=False,
    )
    engine.detector = detector
    return engine


def trajectories(seed, condition):
    engine = engine_for(seed, condition)
    progress, values = [0.0], [observations(engine)]
    for _ in range(110):
        engine._tick()
        progress.append(1 - engine.reference_soc)
        values.append(observations(engine))
        if engine._refill:
            break
    return np.array(progress), np.array(values)


def signal_statistics(window):
    """Phase I notebook 07 score on an expanding 10-sample live window.

    Voltage, current, ECM and PINN temperatures and SOC replace the notebook
    channels. Requested rate and ambient are global and contribute zero.
    """
    x = np.asarray(window)
    matrix = np.concatenate((x.mean(0), x.std(0), x.min(0), x.max(0)), axis=1)
    deviation = abs(matrix - np.median(matrix, axis=0))
    mad = 1.4826 * np.median(deviation, axis=0)
    scale = np.where(mad > 1e-12, mad, matrix.std(0))
    z = np.divide(
        deviation, scale, where=scale > 1e-12, out=np.zeros_like(scale + deviation)
    )
    return np.sort(z, axis=1)[:, -5:].mean(1)


def legacy_inputs(engine):
    return [
        [c[k] for k in ("voltage", "current_A", "ecm_T_C", "T_C", "soc")]
        for c in engine.cells.values()
    ]


def benchmarks(engine, window):
    temp = np.array([c["T_C"] for c in engine.cells.values()])
    window.append(legacy_inputs(engine))
    return temp - np.median(temp), signal_statistics(window)


def fit_reference():
    artifact = dict(
        version=1,
        training_seeds=[10, 11, 12],
        calibration_seeds=[20, 21],
        target_false_alarm=TARGET,
        signals=SIGNALS,
        progress=GRID.tolist(),
        conditions=[],
    )
    for plan in CONDITIONS:
        scenario, rate, ambient = plan
        runs = []
        for seed in artifact["training_seeds"]:
            progress, values = trajectories(seed, plan)
            flat = values.reshape(len(progress), -1)
            runs.append(
                np.array(
                    [np.interp(GRID, progress, column) for column in flat.T]
                ).T.reshape(len(GRID), 9, -1)
            )
        stacked = np.concatenate(runs, axis=1)
        artifact["conditions"].append(
            dict(
                scenario=scenario,
                c_rate=rate,
                ambient_C=ambient,
                mean=stacked.mean(1).tolist(),
                std=stacked.std(1).tolist(),
            )
        )
    calibration = [[], [], []]
    for plan in CONDITIONS:
        for seed in artifact["calibration_seeds"]:
            engine = engine_for(seed, plan)
            previous = None
            window = deque(maxlen=10)
            for _ in range(STEPS):
                engine._tick()
                if engine._refill:
                    break
                values = observations(engine)
                mean, std = condition_band(
                    artifact, plan[2], plan[1], 1 - engine.reference_soc
                )
                _, scored = contributions(values, mean, std, previous, False)
                previous = values
                for buffer, arr in zip(
                    calibration, (scored.max(1), *benchmarks(engine, window))
                ):
                    buffer.extend(arr.tolist())
    # Fit a pointwise upper quantile on disjoint healthy seeds. Two high
    # samples are required for Abnormal, so its calibrated rate can be lower.
    # Actual false-alarm rates on held-out samples are reported below.
    thresholds = [
        float(np.quantile(values, 1 - TARGET, method="higher"))
        for values in calibration
    ]
    artifact["threshold"] = thresholds[0]
    artifact["baseline_thresholds"] = dict(zip(NAMES[1:], thresholds[1:]))
    ARTIFACT.write_text(json.dumps(artifact, separators=(",", ":")) + "\n")
    return artifact


def evaluate(artifact):
    scores = {name: defaultdict(int) for name in NAMES}
    delays = {name: [] for name in NAMES}
    cases = []
    for case, (plan, kind, severity) in enumerate(
        (plan, kind, severity)
        for plan in CONDITIONS[:7:2]
        for kind in (*KINDS, None)
        for severity in (0.35, 0.85)
        if kind is not None or severity == 0.35
    ):
        seed = 100 + case
        detector = Detector(9, artifact)
        engine = engine_for(seed, plan, detector)
        target = 2 + seed % 7
        onset = 280
        if kind:
            engine.inject_fault(
                Fault(
                    cell_id=target,
                    kind=kind,
                    onset_s=onset,
                    severity=severity,
                    seed=seed,
                )
            )
        window = deque(maxlen=10)
        first = {}
        last_rank = {}
        for _ in range(STEPS):
            engine._tick()
            if engine._refill:
                break
            active = bool(engine.active_faults)
            truth = np.arange(1, 10) == (target if active else -1)
            temp, signal = benchmarks(engine, window)
            reference = np.array([r["score"] for r in detector.rows])
            alarms = np.array([r["status"] == "Abnormal" for r in detector.rows])
            for name, raw, flags in zip(
                NAMES,
                [reference, temp, signal],
                [
                    alarms,
                    temp > artifact["baseline_thresholds"][NAMES[1]],
                    signal > artifact["baseline_thresholds"][NAMES[2]],
                ],
            ):
                counts = scores[name]
                for label, mask in [
                    ("tp", truth & flags),
                    ("fp", ~truth & flags),
                    ("fn", truth & ~flags),
                    ("tn", ~truth & ~flags),
                ]:
                    counts[label] += int(mask.sum())
                if active:
                    rank = list(np.argsort(-raw, kind="stable") + 1).index(target) + 1
                    last_rank[name] = rank
                    if flags[target - 1] and name not in first:
                        first[name] = engine.sim_time * engine.simulation_scale - onset
                        delays[name].append(first[name])
        if kind:
            for name in NAMES:
                scores[name]["fault_runs"] += 1
                scores[name]["missed_runs"] += int(name not in first)
                scores[name]["top1_count"] += int(last_rank.get(name) == 1)
                scores[name]["top3_count"] += int(last_rank.get(name, 10) <= 3)
        cases.append(
            dict(
                seed=seed,
                scenario=plan[0],
                fault=kind,
                severity=severity if kind else None,
                target=target if kind else None,
                detection_s={k: first.get(k) for k in NAMES},
                final_rank=last_rank,
            )
        )
    result = {}
    for name, counts in scores.items():
        tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
        total = counts["fault_runs"]
        result[name] = dict(
            counts,
            precision=tp / max(1, tp + fp),
            recall=tp / max(1, tp + fn),
            f1=2 * tp / max(1, 2 * tp + fp + fn),
            false_alarm_rate=fp / max(1, fp + tn),
            mean_detection_s=float(np.mean(delays[name])) if delays[name] else None,
            top1=counts["top1_count"] / total,
            top3=counts["top3_count"] / total,
        )
    return dict(
        threshold=artifact["threshold"],
        target_false_alarm_rate=TARGET,
        baselines=artifact["baseline_thresholds"],
        metrics=result,
        cases=cases,
    )


def run(refit=False):
    torch.set_num_threads(1)
    artifact = (
        fit_reference()
        if refit or not ARTIFACT.exists()
        else json.loads(ARTIFACT.read_text())
    )
    result = evaluate(artifact)
    encoded = json.dumps(result, indent=2) + "\n"
    for path in ("results/anomaly_eval.json", "frontend/public/demo/anomaly_eval.json"):
        Path(path).write_text(encoded)
    print(json.dumps(result["metrics"], indent=2))
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--refit", action="store_true")
    run(parser.parse_args().refit)
