from digital_twin.charging import Profile, Decision, Status
from digital_twin.anomaly import Fault
import asyncio
import json
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from digital_twin.simulation_engine import get_engine

router = APIRouter()


class Event(BaseModel):
    t: str
    sim_time: float
    title: str
    detail: str


class Cell(BaseModel):
    cell_id: int
    row: int
    col: int
    degradation: float
    c_surface_pct: float
    T_C: float
    sigma_r_MPa: float
    sigma_t_MPa: float
    risk: str
    eff_c_rate: float
    voltage: float
    current_A: float
    soc: float
    ecm_T_C: float
    heat_W: float
    anomaly_status: Literal["Healthy", "Warning", "Abnormal"] = "Healthy"
    q0_ah: float
    capacity_ah: float
    soh: float
    resistance: float
    band: Literal["Good", "Watch", "Degraded"]


class Point(BaseModel):
    cycle: int
    soh: float


class Summary(BaseModel):
    cycle_count: int
    original_ah: float
    capacity_ah: float
    energy_wh: float
    mean_soh: float
    std_soh: float
    spread: float
    soc: float
    watch_C: float
    trend: list[Point]


class Rank(BaseModel):
    cell_id: int
    deviation_C: float


class Finding(BaseModel):
    cell_id: int
    status: Literal["Healthy", "Warning", "Abnormal"]
    score: float
    reasons: list[str]


class FaultTruth(Fault):
    active: bool


class Signal(BaseModel):
    value: float
    mean: float
    std: float
    residual: float


class ResidualSample(BaseModel):
    time_s: float
    signals: dict[str, Signal]


class State(BaseModel):
    anomaly: list[Finding]
    faults: list[FaultTruth]
    charging: Status
    capacity: Summary
    cell_history_soh: list[list[float]]
    forecasts: dict[str, list[list[float]]]
    series: int
    parallel: int
    events: list[Event]
    cells: list[Cell]
    ranking: list[Rank]
    scenario: str
    scenario_name: str
    scenario_description: str
    intervention_active: bool
    sim_time: float
    simulation_seconds: float
    seed: int
    ambient_C: float
    cooling: float
    cycle_count: int
    t_norm: float
    running: bool
    speed: float
    median_T: float
    degraded_cell_id: int


class Control(BaseModel):
    scenario: Literal["S1", "S2", "S3", "S4", "S5", "S6"] | None = None
    speed: float | None = Field(None, ge=0.25, le=8)
    running: bool | None = None
    reset: bool = False


@router.get("/api/live/pack")
def snapshot() -> State:
    return State(**get_engine().snapshot())


@router.post("/api/live/control")
def control(body: Control) -> State:
    e = get_engine()
    with e.lock:
        if body.scenario:
            e.set_scenario(body.scenario)
        if body.running is not None:
            e.set_running(body.running)
        if body.speed:
            e.set_speed(body.speed)
        if body.reset:
            e.reset()
        return snapshot()


@router.websocket("/ws/pack")
async def stream(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            state = await asyncio.to_thread(snapshot)
            await ws.send_text(state.model_dump_json())
            await asyncio.sleep(0.7)
    except WebSocketDisconnect:
        pass


from fastapi import HTTPException, Query
from digital_twin.capacity.forecast import H, WINDOW


@router.get("/api/capacity/pack")
def capacity() -> Summary:
    return snapshot().capacity


@router.get("/api/capacity/cells")
@router.get("/api/pack/cells")
def cells() -> list[Cell]:
    return snapshot().cells


class Forecast(BaseModel):
    cell_id: int
    model: str
    horizon: int
    history: list[Point]
    predictions: list[float]
    linear: list[float]
    persistence: list[float]


@router.get("/api/capacity/cell/{id}/forecast")
def forecast(
    id: int, model: Literal["gru", "lstm"] = "gru", horizon: int = Query(H, ge=1, le=H)
) -> Forecast:
    e = get_engine()
    with e.lock:
        if id not in e.cells:
            raise HTTPException(404, "Unknown cell")
        if not e.predictions:
            raise HTTPException(409, f"Need {WINDOW} complete cycles")

        def values(name):
            return e.predictions[name][id - 1][:horizon]

        return Forecast(
            cell_id=id,
            model=model,
            horizon=horizon,
            predictions=values(model),
            linear=values("linear"),
            persistence=values("persistence"),
            history=[
                Point(cycle=t["cycle"], soh=row[id - 1, 0])
                for t, row in zip(e.age.trend, e.age.rows)
            ],
        )


@router.post("/api/charging/evaluate")
def check(profile: Profile) -> Decision:
    return get_engine().assess(profile, "evaluate")


@router.post("/api/charging/start")
def start(profile: Profile) -> Decision:
    return get_engine().assess(profile, "start")


@router.post("/api/charging/stop")
def stop() -> Status:
    return get_engine().stop_charge()


@router.get("/api/charging/status")
def status() -> Status:
    return snapshot().charging


@router.get("/api/anomaly/cells")
def anomaly_cells() -> list[Finding]:
    return snapshot().anomaly


@router.get("/api/anomaly/ranking")
def anomaly_ranking() -> list[Finding]:
    return sorted(anomaly_cells(), key=lambda row: -row.score)


@router.get("/api/anomaly/cell/{id}/residuals")
def anomaly_history(id: int) -> list[ResidualSample]:
    engine = get_engine()
    with engine.lock:
        if id not in engine.cells:
            raise HTTPException(404, "Unknown cell")
        return list(engine.detector.history[id - 1]) if engine.detector else []


@router.post("/api/faults/inject")
def inject_fault(fault: Fault) -> list[FaultTruth]:
    engine = get_engine()
    with engine.lock:
        try:
            engine.inject_fault(fault)
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        return engine.fault_truth()


class ClearFaults(BaseModel):
    cell_id: int | None = Field(None, ge=1)


@router.post("/api/faults/clear")
def clear_faults(body: ClearFaults | None = None) -> list[FaultTruth]:
    engine = get_engine()
    with engine.lock:
        if body and body.cell_id and body.cell_id not in engine.cells:
            raise HTTPException(404, "Unknown cell")
        engine.clear_faults(body.cell_id if body else None)
        return engine.fault_truth()
