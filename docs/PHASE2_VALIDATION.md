# Phase II validation

## Capacity

The independent reference shape uses the square-root time dependence discussed
in [PyBaMM's diffusion-limited SEI example](https://docs.pybamm.org/en/v26.3.1/source/examples/notebooks/creating_models/6-a-simple-SEI-model.html).
For equal cycle durations assume Qref = Q0 (1 − 0.2 √(cycle/200)).
The 20% loss at 200 cycles is an illustrative scale chosen for this comparison.
Across 15 held-out cells and 200 cycles the estimator MAE was **0.249099 Ah**.
This measures divergence from a simplified curve. Real capacity accuracy
remains unknown. Run `python -m tests.test_phase2` to reproduce.

## Forecasts at cycle +20

Run `python -m digital_twin.capacity.train`. Each test cell contributes
173 overlapping windows (2,595 total). Targets are synthetic ageing outputs.
SOH errors use fractions. Capacity error multiplies each error by its cell Q0.

| Predictor | MAE | RMSE | MAPE (%) | Capacity MAE (Ah) |
|---|---:|---:|---:|---:|
| Persistence | 0.0330834 | 0.0410237 | 5.23667 | 0.099142 |
| Linear endpoint slope | 0.0013382 | 0.0022043 | 0.24773 | 0.004003 |
| GRU | 0.0007193 | 0.0037706 | 0.26998 | 0.002140 |
| LSTM | 0.0007610 | 0.0037845 | 0.27648 | 0.002265 |

GRU had lowest MAE. Linear extrapolation had lowest RMSE and MAPE.
Live scenario shifts and charge sessions are outside this test distribution.

## Charging

Run `python -m pytest tests -q` with default topology. **34/34** manually
labelled policy cases agreed (100%). Zero permitted-current violations
against all five per-cell bounds, the request and the independent terminal
voltage equation. The integration test also checks voltage and applied current
during a live PINN charging session. These are software consistency checks.
The labels are based on the simulation specification, without experimental
charger data or safety certification.

Each row changes one field. Defaults are a 100S1P rating, nominal 360 V,
maximum 420 V, 2 A, CC-CV, SOC 0.5. Cells 1 and 37 represent a normal group
and a candidate outlier. Both begin at 25 °C, zero stress, 3 Ah, SOH 1 and
0.04 ohm. Cell-specific changes affect 37. Risk is recomputed for each row.

| Changed field | Value | Expected and observed |
|---|---|---|
| rated_current | 0.1 | ALLOWED |
| rated_current | 3 | ALLOWED |
| rated_current | 3.001 | REJECTED |
| nominal_voltage | 420 | REJECTED |
| nominal_voltage | 359 | REJECTED |
| max_voltage | 360 | REJECTED |
| max_voltage | 419 | REJECTED |
| max_voltage | 421 | REJECTED |
| max_voltage | 420 | ALLOWED |
| mode | CC | ALLOWED |
| mode | variable-current | ALLOWED |
| mode | pulse | REJECTED |
| soc | 0 | ALLOWED |
| soc | 0.8 | ALLOWED |
| soc | 0.9 | RESTRICTED |
| soc | 0.998 | RESTRICTED |
| soc | 0.999 | REJECTED |
| T_C | -1 | REJECTED |
| T_C | 0 | REJECTED |
| T_C | 45 | ALLOWED |
| T_C | 60 | RESTRICTED |
| T_C | 71 | RESTRICTED |
| T_C | 72 | REJECTED |
| sigma_r_MPa | -16 | ALLOWED |
| sigma_r_MPa | -22 | RESTRICTED |
| sigma_r_MPa | -27 | REJECTED |
| sigma_t_MPa | 20 | RESTRICTED |
| sigma_t_MPa | 26 | RESTRICTED |
| sigma_t_MPa | 27 | REJECTED |
| soh | 0.95 | ALLOWED |
| soh | 0.75 | RESTRICTED |
| soh | 0.59 | REJECTED |
| q0_ah | 1.9 | RESTRICTED |
| resistance | 0.4 | RESTRICTED |
