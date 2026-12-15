# Integration

The live process owns one engine. Its lock synchronizes control, fault injection and snapshots. The browser receives one typed WebSocket stream and reuses it across pages. Older replay endpoints continue to load their demo assets independently.

A tick applies scheduled faults, resolves current and voltage limits, advances the ECM, evaluates the PINN, updates capacity and scores anomalies. The next charging tick applies the detector ceiling. Abrupt fault activation is evaluated at the tick boundary. Reports come from deterministic bounded scenario runs and their stored data.

POST `/api/scenarios/run` takes runtime topology, seed, ambient, cooling, initial SOC, discharge profile, optional charger, optional faults and a step count. Add `?activate=true` to configure the live engine after the bounded run is saved. SQLite and PostgreSQL use the same SQLAlchemy schema. The scenario runner saves the final per-cell state, sampled pack trace, events, anomaly findings and charging decisions. Its record ID and creation time are separate from the deterministic simulation result.

SQLite is the default. Use one FastAPI worker for a shared live simulation. For remote frontend use, configure `VITE_API_URL` and CORS. The project has no physical interfaces.
