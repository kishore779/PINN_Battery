# Start the Battery Twin

Use Python 3.11+ and Node.js 22.12+.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python backend/run.py
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. The API runs on port 8000. Its endpoint schemas are at [Swagger UI](http://localhost:8000/docs). For another server, set the frontend `VITE_API_URL` and configure the backend CORS origins as needed.

1. Open **Scenario Analysis → Scenario Control**. Select **Run and save** to store a deterministic trace and apply those settings to a live session. Pause, resume and reset control the live session.
2. Use **Predictive Health**, **3D Battery Twin**, **Charging Advisor** and **Anomaly Detection** to inspect the simulation. The connected engine supplies current readings. **DEMO DATA** identifies the offline capture.
3. Select a saved run and choose **Download Report**. The PDF reads that run from the database. Live changes after saving do not edit the stored trace.

The default database is `pinn_runs.sqlite3`. Set `DATABASE_URL` to a reachable `postgresql://user:password@host/database` URL to use PostgreSQL. `PACK_S`, `PACK_P` and `PACK_SEED` set startup defaults. Scenario Control can change them at runtime. The default pack starts full and discharges when running. Forecasts need eight completed cycles.

```bash
python -m pytest -q
python -m scripts.run_validation
cd frontend
npm run build
npm run lint
```

See the [architecture, endpoint table and folder map](README.md), or follow the [seeded demonstration](docs/DEMO_SCRIPT.md).
