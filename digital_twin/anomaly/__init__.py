"""Healthy-condition residuals, per-cell hysteresis, and injected fault truth."""

from collections import deque
from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

ARTIFACT = Path(__file__).with_name("healthy_v1.json")
SIGNALS = (
    "T_C",
    "voltage",
    "soc",
    "heat_W",
    "stress_MPa",
    "diffusion_residual",
    "thermal_residual",
)
LABELS = (
    "PINN temperature",
    "terminal voltage",
    "SOC",
    "heat generation",
    "PINN stress",
    "PINN diffusion residual",
    "PINN thermal residual",
)
FLOOR = np.array([0.35, 0.012, 0.012, 0.025, 0.35, 0.003, 0.04])
KINDS = ("resistance", "cooling", "capacity", "overheat")


class Fault(BaseModel):
    cell_id: int = Field(ge=1)
    kind: Literal["resistance", "cooling", "capacity", "overheat"]
    onset_s: float = Field(ge=0, le=1e8)
    severity: float = Field(gt=0, le=1)
    seed: int = Field(ge=0, le=2**32 - 1)

    def apply(self, pack):
        index = self.cell_id - 1
        strength = self.severity * np.random.default_rng(self.seed).uniform(0.9, 1.1)
        if self.kind == "resistance":
            pack.resistance_multiplier[index] *= 1 + 4 * strength
        elif self.kind == "cooling":
            pack.cooling_multiplier[index] *= max(0.02, 1 - strength)
        elif self.kind == "capacity":
            pack.capacity[index] *= max(0.2, 1 - 0.7 * strength)
        elif self.kind == "overheat":
            pack.external_heat[index] += 4 * strength


@lru_cache
def reference():
    return json.loads(ARTIFACT.read_text()) if ARTIFACT.exists() else None


def observations(engine):
    from ..pinn_core import deployment_residuals

    cells = list(engine.cells.values())
    values = np.array(
        [
            [
                c["T_C"],
                c["voltage"],
                c["soc"],
                c["heat_W"],
                max(abs(c["sigma_r_MPa"]), abs(c["sigma_t_MPa"])),
            ]
            for c in cells
        ]
    )
    physics = deployment_residuals(
        engine.model,
        values[:, 2],
        [c["eff_c_rate"] for c in cells],
        engine.pack.temperature,
        engine.ambient,
        values[:, 3],
        [engine.pack.params["thermal_capacity_J_K"], engine.pack.params["cooling_W_K"]],
    )
    return np.column_stack([values, physics])


def condition_band(artifact, ambient, rate, progress):
    conditions = artifact["conditions"]
    distances = [
        ((ambient - c["ambient_C"]) / 10) ** 2 + ((rate - c["c_rate"]) / 0.4) ** 2
        for c in conditions
    ]
    match = conditions[int(np.argmin(distances))]
    grid = artifact["progress"]
    mean = np.array(
        [np.interp(progress, grid, column) for column in np.array(match["mean"]).T]
    )
    std = np.array(
        [np.interp(progress, grid, column) for column in np.array(match["std"]).T]
    )
    return mean, std


def contributions(values, mean, std, previous, charging):
    scale = np.maximum(std, FLOOR)
    residual = (values - mean) / scale
    peers = (values - np.median(values, axis=0)) / scale
    change = (
        np.zeros_like(values) if previous is None else (values - previous) / (3 * scale)
    )
    change -= np.median(change, axis=0)
    # Calibration trajectories represent discharge. During charge use peer and
    # change features until charge-specific healthy reference data is available.
    scores = np.maximum(0.8 * np.abs(peers), 0.65 * np.abs(change))
    if not charging:
        scores = np.maximum(scores, 0.65 * np.abs(residual))
    return residual, scores


class Hysteresis:
    def __init__(self, threshold, size):
        self.threshold = threshold
        self.streak = np.zeros(size, dtype=int)
        self.level = np.zeros(size, dtype=int)

    def update(self, score):
        high = score > self.threshold
        self.streak = np.where(high, self.streak + 1, 0)
        self.level = np.where(self.streak >= 2, 2, self.level)
        self.level = np.where(
            (self.level == 2) & (score < 0.65 * self.threshold), 1, self.level
        )
        self.level = np.where(
            (self.level == 1) & (score < 0.4 * self.threshold), 0, self.level
        )
        self.level = np.where(
            (self.level == 0) & (score > 0.75 * self.threshold), 1, self.level
        )
        return self.level


class Detector:
    def __init__(self, size, artifact=None):
        self.artifact = artifact if artifact is not None else reference()
        self.state = (
            Hysteresis(self.artifact["threshold"], size) if self.artifact else None
        )
        self.previous = None
        self.rows = []
        self.history = [deque(maxlen=100) for _ in range(size)]

    def update(self, engine):
        if self.state is None:
            return
        values = observations(engine)
        if engine._refill or self.previous is None:
            previous = None
        else:
            previous = self.previous
        nominal = engine.config.c_rate or engine.scenario_rate
        mean, std = condition_band(
            self.artifact, engine.ambient, nominal, 1 - engine.reference_soc
        )
        residual, scores = contributions(
            values, mean, std, previous, engine.charge.active
        )
        self.previous = values
        maxima = scores.max(axis=1)
        levels = self.state.update(maxima)
        previous_rows = self.rows
        self.rows = []
        for i, level in enumerate(levels):
            top = np.argsort(scores[i])[-3:][::-1]
            reasons = [
                f"{LABELS[j]} contributes {scores[i, j]:.2f} standardized units"
                for j in top
                if scores[i, j] > 0
            ]
            row = dict(
                cell_id=i + 1,
                status=("Healthy", "Warning", "Abnormal")[level],
                score=float(maxima[i]),
                reasons=reasons,
            )
            self.rows.append(row)
            engine.cells[i + 1]["anomaly_status"] = row["status"]
            if level == 2 and (
                not previous_rows or previous_rows[i]["status"] != "Abnormal"
            ):
                engine._log_event(f"BMS alert · cell {i+1}", "; ".join(reasons))
            self.history[i].append(
                dict(
                    time_s=engine.sim_time * engine.simulation_scale,
                    signals={
                        key: dict(
                            value=float(values[i, j]),
                            mean=float(mean[j]),
                            std=float(std[j]),
                            residual=float(residual[i, j]),
                        )
                        for j, key in enumerate(SIGNALS)
                    },
                )
            )
