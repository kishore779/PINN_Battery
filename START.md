# PINN Digital Twin — Quick Start

## 1. Backend (FastAPI)
```bash
# From repository root, Python 3.11+
pip install -r backend/requirements.txt
python backend/run.py          # starts on http://localhost:8000
# API docs: http://localhost:8000/docs
```

## 2. Frontend (React + Vite)
```bash
cd frontend
npm install                    # first time only
npm run dev                    # starts on http://localhost:5173
```

Open **http://localhost:5173** in your browser.

## Demo mode (no backend needed)
The frontend falls back to static demo files in `frontend/public/demo/`
when the FastAPI server is not running. Health shows replay SOH. Forecasts and charging need FastAPI.

## Pages
| Path | Page |
|---|---|
| / | Overview — pack summary, risk counts, fault cells |
| /pack | Battery Pack — 10×10 cell grid |
| /cell | Cell Inspection — time-series charts |
| /health | Predictive Health — Live virtual BMS and cycle forecasts |
| /multiphysics | Multiphysics Insights — PC-MP-PINN concentration/stress |
| /anomaly | Anomaly Detection — signal-statistics detector |
| /intervention | BMS Intervention — S6 charge-rate sweep |
| /scenarios | Scenario Analysis — S1–S6 matrix |
| /models | Model Information — catalog + known limitations |
| /charging | Software-only charging advisor |
| /twin3d | Replay risk view and selectable live SOH layer |

## Phase II

Use one FastAPI worker. Live pages connect to localhost port 8000. The first
live request starts S1. The original replay scenario picker controls replay
pages only. To accelerate live cycles or switch scenarios use Swagger at
http://localhost:8000/docs or run

```bash
curl -X POST http://localhost:8000/api/live/control -H 'Content-Type: application/json' -d '{"scenario":"S6","running":true,"speed":8,"reset":true}'
```

Forecasts need eight complete discharge cycles. For charging, allow some
discharge first. The pack starts full. Stop returns to scenario discharge.
Set PACK_S, PACK_P and PACK_SEED before startup to change the live topology
and variation. Replay files remain fixed. Flask and FastAPI use separate
processes, so running Flask is optional.

From repository root run `python -m pytest tests -q` and
`python -m tests.test_phase2` for the capacity comparison. Training
instructions and validation are in [Capacity](docs/CAPACITY_SOH.md),
[Charging](docs/SMART_CHARGING.md) and [Results](docs/PHASE2_VALIDATION.md).
