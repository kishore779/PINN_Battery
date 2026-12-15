"""Generate the offline live-page capture using the same engine as FastAPI."""

import json
from pathlib import Path
import torch

from backend.app.live import State
from digital_twin.anomaly import Fault
from digital_twin.charging import Profile
from digital_twin.pack_model import PackConfig
from digital_twin.simulation_engine import SimulationEngine


def run():
    torch.set_num_threads(1)
    engine = SimulationEngine(False, PackConfig(100, 1, seed=617, initial_soc=0.65))
    engine.inject_fault(
        Fault(cell_id=37, kind="resistance", onset_s=210, severity=0.7, seed=19)
    )
    for _ in range(12):
        engine._tick()
    profile = Profile(
        nominal_voltage=360, max_voltage=420, rated_current=1.4, mode="CC-CV"
    )
    engine.assess(profile, "start")
    for _ in range(8):
        if not engine.charge.active:
            break
        engine._tick()
    base = Path("frontend/public/demo")
    state = State(**engine.snapshot())
    (base / "demo_live_pack.json").write_text(state.model_dump_json() + "\n")
    (base / "demo_residuals.json").write_text(
        json.dumps({"cell_id": 37, "samples": list(engine.detector.history[36])}) + "\n"
    )
    print(
        f"Saved offline capture of {len(state.cells)} cells at {state.simulation_seconds:.1f} simulated seconds."
    )
    print(
        f"Detector: {len([r for r in state.anomaly if r.status == 'Abnormal'])} Abnormal cells; charging: {state.charging.last.decision}."
    )


if __name__ == "__main__":
    run()
