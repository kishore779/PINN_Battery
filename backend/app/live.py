import asyncio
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


class Rank(BaseModel):
    cell_id: int
    deviation_C: float


class State(BaseModel):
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
