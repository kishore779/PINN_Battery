# PINN Battery Twin

**Latest code:** [phase2-part2](https://github.com/kishore779/PINN_Battery/tree/phase2-part2). The setup, architecture, and endpoints below describe that branch.

A software-only electric two-wheeler battery pack simulation. The live twin combines a 1RC electrical model, a coupled cell thermal model and a trained discharge PINN. It estimates capacity and SOH, detects anomalies against healthy reference runs, and limits simulated charging current. No hardware is connected.

## Setup and run

From the repository root, use Python 3.11+ and Node.js 22.12+.

```bash
git clone --branch phase2-part2 https://github.com/kishore779/PINN_Battery.git
cd PINN_Battery
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python backend/run.py
```

In a second terminal run:

```bash
cd frontend
npm ci
npm run dev
```

Open [the dashboard](http://localhost:5173) or [Swagger UI](http://localhost:8000/docs). Use one API worker so the live state has one owner. The browser loads saved demo data when the engine is unavailable.

## Architecture

```mermaid
flowchart LR
    Config["Topology, profiles, seed and faults"] --> ECM["1RC circuit + thermal balance"]
    ECM --> PINN["PINN concentration, temperature and stress"]
    ECM --> Detector["Reference anomaly detector"]
    PINN --> Detector
    PINN --> Capacity["Capacity and SOH"]
    Capacity --> Charger["Charging limits"]
    Detector --> Charger
    Charger --> ECM
    ECM --> State["Typed FastAPI state"]
    Capacity --> State
    Detector --> State
    Charger --> State
    State --> UI["React BMS and 3D twin"]
    State --> Runs["Stored scenario runs"]
    Runs --> Report["PDF report"]
    Demo["Engine-generated demo capture"] --> UI
```

## Main endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET / WS | `/api/live/pack`, `/ws/pack` | Complete live pack state |
| POST | `/api/live/control` | Scenario, speed, pause and reset |
| GET | `/api/pack/cells` | Electrical, thermal and PINN cell readings |
| GET | `/api/capacity/pack`, `/api/capacity/cells` | Capacity and SOH |
| GET | `/api/capacity/cell/{id}/forecast` | LSTM, GRU and baseline forecasts after eight cycles |
| POST / GET | `/api/charging/evaluate`, `/api/charging/start`, `/api/charging/stop`, `/api/charging/status` | Simulated charging controls |
| GET | `/api/anomaly/cells`, `/api/anomaly/ranking`, `/api/anomaly/cell/{id}/residuals` | Findings and reference history |
| POST | `/api/faults/inject`, `/api/faults/clear` | Modify live fault physics |
| POST | `/api/scenarios/run` | Execute and save a seeded scenario |
| GET | `/api/scenarios/runs`, `/api/scenarios/runs/{id}` | Read saved runs |
| GET | `/api/report?run_id=…` | Download a saved-run PDF |

## Repository map

| Folder | Contents |
|---|---|
| `digital_twin/` | ECM, PINN, capacity, charging, fault and anomaly code |
| `backend/app/` | FastAPI, runtime scenarios, SQLite/PostgreSQL runs, reports |
| `frontend/` | React live views, original replay and offline captures |
| `scripts/` | Calibration, validation, report figures and demo generation |
| `results/` | Validation JSON and generated figures |
| `tests/` | Model, API, persistence and integration tests |
| `archive/` | Phase I notebooks, checkpoints and associated metadata |

Run `python -m pytest -q` for tests and `python -m scripts.run_validation` for the PyBaMM and policy comparisons. See [START](START.md), [validation](docs/PHASE2_VALIDATION.md) and the [demo walkthrough](docs/DEMO_SCRIPT.md).
Run `python -m pytest -q` for tests and `python -m scripts.run_validation` for the PyBaMM and policy comparisons. See [START](https://github.com/kishore779/PINN_Battery/blob/phase2-part2/START.md), [validation](https://github.com/kishore779/PINN_Battery/blob/phase2-part2/docs/PHASE2_VALIDATION.md) and the [demo walkthrough](https://github.com/kishore779/PINN_Battery/blob/phase2-part2/docs/DEMO_SCRIPT.md).
