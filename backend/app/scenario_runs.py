"""Deterministic scenario execution, persistent results and stored-run PDFs."""

from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
import os
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from matplotlib.figure import Figure
from pydantic import BaseModel, Field, model_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import (
    JSON,
    Column,
    MetaData,
    String,
    Table as DBTable,
    create_engine,
    select,
)
from xml.sax.saxutils import escape

from digital_twin.charging import Profile
from digital_twin.anomaly import Fault
from digital_twin.pack_model import PackConfig
from digital_twin.pack_config import SERIES, PARALLEL, SEED
from digital_twin.simulation_engine import SimulationEngine

from .live import Event, Finding, State

router = APIRouter()


class ScenarioConfig(BaseModel):
    series: int = Field(SERIES, ge=1, le=400)
    parallel: int = Field(PARALLEL, ge=1, le=40)
    seed: int = Field(SEED, ge=0, le=2**32 - 1)
    ambient_C: float = Field(25, ge=-10, le=55)
    initial_soc: float = Field(0.6, ge=0, le=1)
    cooling: float = Field(1, ge=0, le=5)
    c_rate: float = Field(1, gt=0, le=3)
    discharge_profile: Literal["CC", "urban"] = "CC"
    scenario: Literal["S1", "S2", "S3", "S4", "S5", "S6"] = "S1"
    steps: int = Field(30, ge=1, le=120)
    charger: Profile | None = None
    faults: list[Fault] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def pack_size(self):
        if self.series * self.parallel > 400:
            raise ValueError("The runner supports at most 400 cells")
        if any(fault.cell_id > self.series * self.parallel for fault in self.faults):
            raise ValueError("A fault targets a cell outside the pack")
        return self

    def pack(self):
        return PackConfig(
            **self.model_dump(exclude={"charger", "scenario", "steps", "faults"})
        )


class RunSample(BaseModel):
    time_s: float
    voltage_V: float
    current_A: float
    mean_temp_C: float
    heat_W: float
    soc: float
    soh: float


class ChargeRecord(BaseModel):
    time_s: float
    decision: str
    permitted: float
    requested: float
    factor: str
    reasons: list[str]


class RunResult(BaseModel):
    final: State
    samples: list[RunSample]
    anomaly_findings: list[Finding]
    charging_decisions: list[ChargeRecord]
    events: list[Event]


class RunSummary(BaseModel):
    id: str
    created_at: str
    config: ScenarioConfig


class StoredRun(RunSummary):
    result: RunResult


def run_simulation(config):
    engine = SimulationEngine(
        background=False, config=config.pack(), scenario=config.scenario
    )
    samples, decisions, findings = [], [], {}
    for fault in config.faults:
        engine.inject_fault(fault)
    if config.charger:
        engine.assess(config.charger, "start")

    def record():
        cells = list(engine.cells.values())
        time_s = engine.sim_time * engine.simulation_scale
        samples.append(
            RunSample(
                time_s=time_s,
                voltage_V=sum(c["voltage"] for c in cells[:: config.parallel]),
                current_A=sum(c["current_A"] for c in cells[: config.parallel]),
                mean_temp_C=sum(c["ecm_T_C"] for c in cells) / len(cells),
                heat_W=sum(c["heat_W"] for c in cells),
                soc=engine.capacity["soc"],
                soh=engine.capacity["mean_soh"],
            )
        )
        for row in engine.detector.rows if engine.detector else []:
            old = findings.get(row["cell_id"])
            if row["status"] != "Healthy" and (
                not old
                or (row["status"] == "Abnormal", row["score"])
                > (old["status"] == "Abnormal", old["score"])
            ):
                findings[row["cell_id"]] = row
        if engine.charge.last:
            current = ChargeRecord(time_s=time_s, **engine.charge.last.model_dump())
            if not decisions or current.model_dump(exclude={"time_s"}) != decisions[
                -1
            ].model_dump(exclude={"time_s"}):
                decisions.append(current)

    record()
    for _ in range(config.steps):
        # A charger run terminates on rejection or when the current goes to zero.
        if config.charger and not engine.charge.active:
            break
        engine._tick()
        record()
    return RunResult(
        final=State(**engine.snapshot()),
        samples=samples,
        anomaly_findings=list(findings.values()),
        charging_decisions=decisions,
        events=engine.event_log(),
    )


class Repository:
    def __init__(self, url):
        if url.startswith(("postgres://", "postgresql://")):
            url = "postgresql+psycopg://" + url.split("://", 1)[1]
        self.engine = create_engine(url)
        meta = MetaData()
        self.runs = DBTable(
            "simulation_runs",
            meta,
            Column("id", String(36), primary_key=True),
            Column("created_at", String(40), nullable=False),
            Column("config", JSON, nullable=False),
            Column("result", JSON, nullable=False),
        )
        meta.create_all(self.engine)

    def store(self, config, result):
        run = StoredRun(
            id=str(uuid4()),
            created_at=datetime.now(timezone.utc).isoformat(),
            config=config,
            result=result,
        )
        with self.engine.begin() as connection:
            connection.execute(self.runs.insert().values(**run.model_dump(mode="json")))
        return run

    def list(self):
        c = self.runs.c
        with self.engine.connect() as connection:
            return [
                RunSummary(**row)
                for row in connection.execute(
                    select(c.id, c.created_at, c.config).order_by(
                        c.created_at.desc(), c.id
                    )
                ).mappings()
            ]

    def get(self, id):
        with self.engine.connect() as connection:
            row = (
                connection.execute(select(self.runs).where(self.runs.c.id == id))
                .mappings()
                .first()
            )
        return StoredRun(**row) if row else None


@lru_cache
def repository():
    return Repository(os.getenv("DATABASE_URL", "sqlite:///pinn_runs.sqlite3"))


@router.post("/api/scenarios/run", status_code=201)
def create_run(config: ScenarioConfig, activate: bool = False) -> StoredRun:
    run = repository().store(config, run_simulation(config))
    if activate:
        from . import live

        engine = live.get_engine()
        with engine.lock:
            engine.config = config.pack()
            engine.scenario_key = config.scenario
            engine.reset()
            for fault in config.faults:
                engine.inject_fault(fault)
            if config.charger:
                engine.assess(config.charger, "start")
            engine.set_running(True)
    return run


@router.get("/api/scenarios/runs")
def list_runs() -> list[RunSummary]:
    return repository().list()


@router.get("/api/scenarios/runs/{id}")
def get_run(id: str) -> StoredRun:
    run = repository().get(id)
    if not run:
        raise HTTPException(404, "Unknown simulation run")
    return run


def make_pdf(run):
    stream, plots = BytesIO(), BytesIO()
    result, config = run.result, run.config
    state = result.final
    styles = getSampleStyleSheet()
    figure = Figure(figsize=(7.1, 5.2), layout="constrained")
    fields = [
        ("voltage_V", "Pack voltage (V)"),
        ("current_A", "Pack current (A)"),
        ("mean_temp_C", "Mean ECM temperature (°C)"),
        ("soc", "Pack SOC (fraction)"),
    ]
    for axis, (field, label) in zip(figure.subplots(2, 2).flat, fields):
        axis.plot(
            [s.time_s for s in result.samples],
            [getattr(s, field) for s in result.samples],
            marker=".",
        )
        axis.set(title=label, xlabel="Simulated time (s)")
        axis.grid(alpha=0.3)
    figure.savefig(plots, format="png", dpi=140)
    plots.seek(0)
    story = []

    def paragraph(text, style="BodyText"):
        story.append(Paragraph(escape(text), styles[style]))

    def heading(text):
        story.append(Spacer(1, 12))
        paragraph(text, "Heading2")

    paragraph("PINN Battery Twin Simulation Report", "Title")
    paragraph(
        "Software-only simulation with no physical battery or charger.", "Heading3"
    )
    paragraph(f"Run {run.id} • {run.created_at}")
    heading("Configuration")
    paragraph(
        f"{config.series}S{config.parallel}P • {config.scenario} • {config.discharge_profile} discharge • seed {config.seed}"
    )
    paragraph(
        f"Ambient {config.ambient_C:g} °C • initial SOC {config.initial_soc:.1%} • cooling factor {config.cooling:g} • demand {config.c_rate:g} C"
    )
    if config.charger:
        p = config.charger
        paragraph(
            f"Charger {p.mode} • {p.nominal_voltage:g} V nominal • {p.max_voltage:g} V maximum • {p.rated_current:g} A"
        )
    cap = state.capacity
    for fault in config.faults:
        paragraph(
            f"Injected {fault.kind} • cell {fault.cell_id} • onset {fault.onset_s:g} s • severity {fault.severity:g} • seed {fault.seed}"
        )
    heading("Pack summary")
    table = Table(
        [
            ["SOC", "Mean SOH", "Usable / original", "Usable energy", "Cycles"],
            [
                f"{cap.soc:.2%}",
                f"{cap.mean_soh:.2%}",
                f"{cap.capacity_ah:.3f}/{cap.original_ah:.3f} Ah",
                f"{cap.energy_wh:.2f} Wh",
                str(cap.cycle_count),
            ],
        ]
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dcebf2")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(table)
    story.append(Image(plots, width=460, height=337))
    heading("Anomaly findings")
    if not result.anomaly_findings:
        paragraph("No Warning or Abnormal cells recorded.")
    for finding in sorted(result.anomaly_findings, key=lambda row: -row.score):
        paragraph(
            f"Cell {finding.cell_id} • {finding.status} • score {finding.score:.2f}. "
            + " · ".join(finding.reasons)
        )
    heading("Charging decisions")
    if not result.charging_decisions:
        paragraph("No charging decisions recorded.")
    for decision in result.charging_decisions:
        paragraph(
            f"{decision.time_s:.1f} s • {decision.decision} • {decision.permitted:.3f}/{decision.requested:.3f} A • {decision.factor}. "
            + " ".join(decision.reasons)
        )
    SimpleDocTemplate(stream, pagesize=A4).build(story)
    return stream.getvalue()


@router.get(
    "/api/report",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def report(run_id: str):
    run = get_run(run_id)
    return Response(
        make_pdf(run),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="battery-run-{run.id}.pdf"'
        },
    )
