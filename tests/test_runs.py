from fastapi.testclient import TestClient
from backend.app import scenario_runs
from backend.app.main import app


def test_deterministic_stored_runs_and_pdf(tmp_path, monkeypatch):
    store = scenario_runs.Repository("sqlite:///" + str(tmp_path / "runs.sqlite3"))
    monkeypatch.setattr(scenario_runs, "repository", lambda: store)
    client = TestClient(app)
    config = dict(
        series=3,
        parallel=2,
        seed=119,
        ambient_C=26,
        initial_soc=0.45,
        cooling=0.8,
        steps=7,
        charger=dict(
            mode="CC-CV", nominal_voltage=10.8, max_voltage=12.6, rated_current=1.5
        ),
    )
    first = client.post("/api/scenarios/run", json=config)
    assert first.status_code == 201
    a = first.json()
    b = client.post("/api/scenarios/run", json=config).json()
    assert a["result"] == b["result"]
    assert a["id"] != b["id"]
    assert len(a["result"]["final"]["cells"]) == 6
    assert a["result"]["charging_decisions"]
    assert len(a["result"]["samples"]) == 8
    assert client.get("/api/scenarios/runs/" + a["id"]).json() == a
    assert len(client.get("/api/scenarios/runs").json()) == 2
    assert client.get("/api/scenarios/runs/missing").status_code == 404
    assert (
        client.post(
            "/api/scenarios/run", json={"series": 400, "parallel": 2}
        ).status_code
        == 422
    )
    pdf = client.get("/api/report", params={"run_id": a["id"]})
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
