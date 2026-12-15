import numpy as np
import pytest
from digital_twin.pack_model import Pack, PackConfig, ocv
from backend.app import live
from backend.app.main import app
from fastapi.testclient import TestClient
from digital_twin.simulation_engine import SimulationEngine


def test_charge_and_thermal_energy():
    pack = Pack(PackConfig(1, 1, initial_soc=0.5, cooling=0), 25)
    for current in (2, -1):
        before_soc = pack.soc.copy()
        before_temperature = pack.temperature.copy()
        pack.step(current, 60, 25)
        assert (before_soc - pack.soc) * pack.capacity == pytest.approx(current / 60)
        assert (pack.temperature - before_temperature) * pack.params[
            "thermal_capacity_J_K"
        ] == pytest.approx(pack.heat * 60)
    assert ocv(0) <= pack.voltage[0] <= ocv(1)
    pack.step(100, 3600, 25)
    assert pack.soc[0] == 0


def test_parallel_current_split():
    pack = Pack(
        PackConfig(2, 2, initial_soc=0.5),
        25,
        np.array([[3, 0.02, 1], [3, 0.04, 1]] * 2),
    )
    current, bus = pack.split(3)
    assert current == pytest.approx([2, 1, 2, 1])
    assert bus[0] == pytest.approx(bus[1])
    pack.step(3, 10, 25)
    assert pack.voltage[0] == pack.voltage[1]
    assert pack.soc[0] < pack.soc[1]


def test_ecm_endpoint(monkeypatch):
    engine = SimulationEngine(False, PackConfig(2, 2, initial_soc=0.5))
    engine._tick()
    monkeypatch.setattr(live, "get_engine", lambda: engine)
    cells = TestClient(app).get("/api/pack/cells").json()
    assert len(cells) == 4
    assert sum(c["current_A"] for c in cells[:2]) == pytest.approx(6)
    assert all(c["heat_W"] > 0 for c in cells)
    assert all(c["ecm_T_C"] >= 25 for c in cells)
