import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import live
from backend.app.main import app
from digital_twin.anomaly import Fault, Hysteresis
from digital_twin.charging import Profile, evaluate
from digital_twin.pack_model import PackConfig
from digital_twin.simulation_engine import SimulationEngine


def test_hysteresis():
    monitor = Hysteresis(4, 1)
    assert [
        int(monitor.update(np.array([score]))[0]) for score in (0, 5, 5, 3, 2, 0)
    ] == [0, 1, 2, 2, 1, 0]


def test_fault_ground_truth_and_current_coupling(monkeypatch):
    engine = SimulationEngine(False, PackConfig(4, 1, initial_soc=0.6), healthy=True)
    monkeypatch.setattr(live, "get_engine", lambda: engine)
    client = TestClient(app)
    live_profile = dict(
        nominal_voltage=14.4, max_voltage=16.8, rated_current=0.8, mode="CC-CV"
    )
    assert (
        client.post("/api/charging/evaluate", json=live_profile).json()["decision"]
        == "ALLOWED"
    )
    fault = Fault(cell_id=3, kind="resistance", onset_s=70, severity=1, seed=65)
    assert (
        client.post("/api/faults/inject", json=fault.model_dump()).json()[0]["active"]
        is False
    )
    engine._tick()
    assert not engine.active_faults
    for _ in range(6):
        engine._tick()
    assert engine.fault_truth()[0]["active"]
    assert engine.cells[3]["resistance"] > engine.cells[1]["resistance"] * 2
    assert engine.cells[3]["anomaly_status"] == "Abnormal"
    changed = client.post("/api/charging/evaluate", json=live_profile).json()
    assert changed["decision"] == "RESTRICTED"
    assert changed["factor"] == "detector"
    assert changed["limiting_cell"] == 3
    assert changed["permitted"] < live_profile["rated_current"]

    profile = Profile(
        nominal_voltage=14.4, max_voltage=16.8, rated_current=0.8, mode="CC-CV"
    )
    # Keep the ECM and the original five policy limits fixed to isolate the
    # change caused by the measured detector state.
    rows = [
        c
        | {
            "T_C": 25,
            "risk": "normal",
            "sigma_r_MPa": 0,
            "sigma_t_MPa": 0,
            "voltage_limit_A": 3.0,
        }
        for c in engine.cells.values()
    ]
    coupled = evaluate(profile, rows, 0.5, spec=engine.charge)
    independent = evaluate(
        profile,
        [r | {"anomaly_status": "Healthy"} for r in rows],
        0.5,
        spec=engine.charge,
    )
    assert coupled.permitted < independent.permitted
    assert coupled.factor == "detector"
    assert coupled.permitted == pytest.approx(coupled.limits["detector"])
    assert client.get("/api/anomaly/ranking").json()[0]["cell_id"] == 3
    assert client.get("/api/anomaly/cell/3/residuals").json()
    assert client.post("/api/faults/clear").json() == []
