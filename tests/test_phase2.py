import json
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app import live
from digital_twin.pack_config import variation, risk_level
from digital_twin.simulation_engine import SimulationEngine
from digital_twin.charging import Profile, evaluate, limits
from digital_twin.capacity.forecast import ROOT, load
from digital_twin.capacity.train import trajectories

BASE = dict(nominal_voltage=360, max_voltage=420, rated_current=2, mode="CC-CV")
CASES = [
    ("rated_current", 0.1, "ALLOWED"),
    ("rated_current", 3, "ALLOWED"),
    ("rated_current", 3.001, "REJECTED"),
    ("nominal_voltage", 420, "REJECTED"),
    ("nominal_voltage", 359, "REJECTED"),
    ("max_voltage", 360, "REJECTED"),
    ("max_voltage", 419, "REJECTED"),
    ("max_voltage", 421, "REJECTED"),
    ("max_voltage", 420, "ALLOWED"),
    ("mode", "CC", "ALLOWED"),
    ("mode", "variable-current", "ALLOWED"),
    ("mode", "pulse", "REJECTED"),
    ("soc", 0, "ALLOWED"),
    ("soc", 0.8, "ALLOWED"),
    ("soc", 0.9, "RESTRICTED"),
    ("soc", 0.998, "RESTRICTED"),
    ("soc", 0.999, "REJECTED"),
    ("T_C", -1, "REJECTED"),
    ("T_C", 0, "REJECTED"),
    ("T_C", 45, "ALLOWED"),
    ("T_C", 60, "RESTRICTED"),
    ("T_C", 71, "RESTRICTED"),
    ("T_C", 72, "REJECTED"),
    ("sigma_r_MPa", -16, "ALLOWED"),
    ("sigma_r_MPa", -22, "RESTRICTED"),
    ("sigma_r_MPa", -27, "REJECTED"),
    ("sigma_t_MPa", 20, "RESTRICTED"),
    ("sigma_t_MPa", 26, "RESTRICTED"),
    ("sigma_t_MPa", 27, "REJECTED"),
    ("soh", 0.95, "ALLOWED"),
    ("soh", 0.75, "RESTRICTED"),
    ("soh", 0.59, "REJECTED"),
    ("q0_ah", 1.9, "RESTRICTED"),
    ("resistance", 0.4, "RESTRICTED"),
]


def cell(i):
    return dict(
        cell_id=i,
        q0_ah=3,
        soh=1,
        T_C=25,
        sigma_r_MPa=0,
        sigma_t_MPa=0,
        resistance=0.04,
        risk="normal",
    )


@pytest.mark.parametrize("key,value,label", CASES)
def test_decisions(key, value, label):
    p = Profile(**(BASE | ({key: value} if key in BASE else {})))
    soc = value if key == "soc" else 0.5
    c = cell(37)
    if key in c:
        c[key] = value
    c["risk"] = risk_level(c["T_C"], c["sigma_r_MPa"], c["sigma_t_MPa"])
    cells = [cell(1), c]
    d = evaluate(p, cells, soc)
    assert d.decision == label
    ceiling = min(v for row in cells for v in limits(row, soc).values())
    assert 0 <= d.permitted <= min(ceiling, p.rated_current)
    if label != "REJECTED":
        assert d.permitted == min(ceiling, p.rated_current)
    if label == "RESTRICTED":
        assert d.limiting_cell == 37 or key == "soc"
    assert 3 + 1.2 * soc + d.permitted * c["resistance"] <= 4.2 + 1e-10


def test_contract(tmp_path):
    m = json.loads((ROOT / "manifest.json").read_text())
    m["inputs"].reverse()
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    (tmp_path / "gru.pt").write_bytes((ROOT / "gru.pt").read_bytes())
    with pytest.raises(ValueError, match="contract"):
        load("gru", tmp_path)


def test_seed():
    assert np.array_equal(variation(), variation())
    assert not np.array_equal(variation(), variation(43))


def test_api(monkeypatch):
    e = SimulationEngine(False)
    monkeypatch.setattr(live, "get_engine", lambda: e)
    with TestClient(app) as client:
        assert client.get("/api/capacity/pack").json()["soc"] == 1
        assert len(client.get("/api/capacity/cells").json()) == 100
        path = "/api/capacity/cell/37/forecast"
        assert client.get(path).status_code == 409
        assert client.get(path + "?horizon=21").status_code == 422
        assert client.post("/api/charging/start", json={}).status_code == 422
        with client.websocket_connect("/ws/pack") as ws:
            live.State.model_validate(ws.receive_json())
        for _ in range(8):
            e.t_norm = 0.999
            e._tick()
        for model in ["gru", "lstm"]:
            f = client.get(path + f"?model={model}&horizon=5").json()
            assert len(f["predictions"]) == 5
        e.t_norm = 0.55
        e._tick()
        for route in ["evaluate", "start"]:
            response = client.post("/api/charging/" + route, json=BASE)
            assert response.json()["permitted"] > 0
        before = e.capacity["soc"]
        for _ in range(80):
            if not e.charge.active:
                break
            e._tick()
            assert e.charge.applied <= min(e.charge.last.limits.values())
            assert max(c["voltage"] for c in e.cells.values()) <= 4.200001
        assert e.capacity["soc"] > before
        assert client.get("/api/charging/status").json()["history"]
        assert not client.post("/api/charging/stop").json()["active"]
        assert (
            client.post("/api/live/control", json={"reset": True}).json()["cycle_count"]
            == 0
        )


if __name__ == "__main__":
    data, q = trajectories()
    n = np.arange(1, 201)
    reference = 1 - 0.2 * np.sqrt(n / 200)
    print(
        "Capacity MAE Ah", np.abs((data[85:, :, 0] - reference) * q[85:, None]).mean()
    )
    for k, v, label in CASES:
        print(f"| {k} | {v} | {label} |")


def test_s6_and_reset():
    e = SimulationEngine(False)
    first = e.snapshot()["cells"]
    e.set_scenario("S6")
    e._last_risk[37] = "warning"
    e._tick()
    assert e.intervention_active
    assert e.cells[37]["current_A"] == pytest.approx(3 * 1.5 * 0.65)
    assert e.cells[1]["current_A"] == pytest.approx(e.cells[37]["current_A"])
    e.set_scenario("S1")
    e.reset()
    assert first == e.snapshot()["cells"]


def test_parallel_groups(monkeypatch):
    from digital_twin import capacity

    monkeypatch.setattr(capacity, "PARALLEL", 2)
    assert capacity.usable(np.array([2.0, 3.0, 1.0, 2.0])) == 3


def test_cc_cutoff():
    p = Profile(**(BASE | {"mode": "CC"}))
    assert evaluate(p, [cell(1)], 0.8).decision == "REJECTED"
