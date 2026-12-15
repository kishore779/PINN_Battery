# Seeded demo walkthrough

1. Start FastAPI and Vite using [the setup guide](../START.md). **Predictive Health** shows the live connection, pack SOC, SOH, capacity, temperatures, and ECM voltages.
2. In **Scenario Control**, set 4S1P, seed 42, S1, 25 °C, initial SOC 0.60, cooling 1, CC discharge, 1C and 30 saved steps. Leave the charger off. Run and save. Select **Download Report** to read the saved run summary.
3. In **Fault Injection Studio**, select cell 3, increased resistance, severity 1, seed 65, and zero onset delay. Inspect the **Anomaly** and **Heat generation** layers in the 3D twin. **Anomaly Detection** shows measured departures from the healthy band.
4. For a steady and repeatable charge comparison, use the saved-run API below. The injected fault takes effect at 70 simulated seconds. Review the detector status and the applied ceiling in the returned fields. Run the same configuration without the `faults` array to compare.
5. For a repeatable detector and charging comparison independent of browser timing, run `python -m pytest -q tests/test_anomaly.py` and inspect `results/charging_validation.json`.
6. Stop FastAPI and reload **Predictive Health**, **Anomaly Detection** or the 3D model. The interface shows **DEMO DATA** and disables live controls.

```bash
curl --fail-with-body http://localhost:8000/api/scenarios/run \
  -H 'Content-Type: application/json' \
  -d '{
    "series":4,"parallel":1,"seed":42,"ambient_C":25,
    "initial_soc":0.6,"cooling":1,"scenario":"S1","steps":14,
    "charger":{"nominal_voltage":14.4,"max_voltage":16.8,"rated_current":0.8,"mode":"CC-CV"},
    "faults":[{"cell_id":3,"kind":"resistance","onset_s":70,"severity":1.0,"seed":65}]
  }'
```
