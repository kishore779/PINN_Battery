"""Illustrative simulation policy only. All currents are pack amperes."""

from typing import Literal
from pydantic import BaseModel, PositiveFloat, ConfigDict
from ..pack_config import SERIES, PARALLEL, RISK_THRESHOLDS as T


class Profile(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    nominal_voltage: PositiveFloat
    max_voltage: PositiveFloat
    rated_current: PositiveFloat
    mode: str


class Decision(BaseModel):
    decision: Literal["REJECTED", "RESTRICTED", "ALLOWED"]
    reasons: list[str]
    requested: float
    permitted: float
    limiting_cell: int
    factor: str
    limits: dict[str, float]


class Sample(BaseModel):
    time: float
    requested: float
    permitted: float
    applied: float


class Status(BaseModel):
    history: list[Sample] = []
    active: bool = False
    applied: float = 0
    last: Decision | None = None
    nominal_voltage: float = 3.6 * SERIES
    max_voltage: float = 4.2 * SERIES
    max_current: float = 3 * PARALLEL


def limits(c, soc, s6=False, step_hours=0, capacity_ah=1):
    h = c["soh"]
    stress = max(abs(c["sigma_r_MPa"]), abs(c["sigma_t_MPa"]))

    def scale(value, start, end):
        return min(1, max(0, (end - value) / (end - start)))

    risk = {"normal": 1, "watch": 0.85, "warning": 0.5, "critical": 0}[c["risk"]]
    cap = 3 * PARALLEL
    return dict(
        health=min(cap, c["q0_ah"] * h * PARALLEL),
        temperature=(
            cap * scale(c["T_C"], T["T_watch_C"], T["T_critical_C"])
            if c["T_C"] > 0
            else 0
        ),
        stress=cap * scale(stress, T["sigma_watch_MPa"], T["sigma_critical_MPa"]),
        taper=min(
            cap * scale(soc, 0.8, 0.999),
            max(0, 1.2 * (1 - soc))
            * PARALLEL
            / (c["resistance"] + 1.2 * step_hours * PARALLEL / capacity_ah),
        ),
        anomaly=cap
        * min(risk, scale(1 - h, 0.1, 0.4), 0.65 if s6 and risk <= 0.5 else 1),
    )


def evaluate(p, cells, soc, s6=False, step_hours=0, capacity_ah=1):
    spec = Status()
    reasons = []
    if abs(p.nominal_voltage - spec.nominal_voltage) > 0.01:
        reasons.append(f"Expected nominal {spec.nominal_voltage:g} V.")
    if abs(p.max_voltage - spec.max_voltage) > 0.01:
        reasons.append(
            f"Maximum charge voltage must match {spec.max_voltage:g} V. Nominal voltage is a separate rating."
        )
    if p.rated_current > spec.max_current:
        reasons.append(f"Rated current exceeds {spec.max_current:g} A pack rating.")
    if p.mode not in ("CC", "CC-CV", "variable-current"):
        reasons.append("Unsupported charging mode.")
    if p.mode == "CC" and soc >= 0.8:
        reasons.append("CC-only charger cannot enter CV taper.")
    rows = [(c["cell_id"], limits(c, soc, s6, step_hours, capacity_ah)) for c in cells]
    minima = {k: min(v[k] for _, v in rows) for k in rows[0][1]}
    limit, cid, factor = min((v, i, k) for i, row in rows for k, v in row.items())
    permitted = 0 if reasons or limit <= 0 else min(limit, p.rated_current)
    label = (
        "REJECTED"
        if not permitted
        else "RESTRICTED" if permitted < p.rated_current else "ALLOWED"
    )
    reasons.append(f"Cell {cid} sets the {factor} ceiling at {limit:.3f} A.")
    return Decision(
        decision=label,
        reasons=reasons,
        requested=p.rated_current,
        permitted=permitted,
        limiting_cell=cid,
        factor=factor,
        limits=minima,
    )
