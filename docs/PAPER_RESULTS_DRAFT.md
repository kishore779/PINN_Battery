# Phase II paper results draft

A configurable 1RC pack model supplies Coulomb-counted SOC, cell voltage and a lumped thermal state. The previously trained PINN observes effective C-rate and ECM cell temperature. The detector combines standardized healthy-model residuals, peer variation, rate of change and diffusion and thermal residuals. Per-cell current ceilings gate the simulated charger. Repeatable scenario outcomes and PDF summaries are stored through the same backend.

## Pack electrical and thermal response

The fitted Chen2020 rest-voltage table and 1RC parameters were checked on three held-out SPMe conditions.

| C-rate | Ambient °C | Initial SOC | Voltage RMSE V | Temperature RMSE °C |
|---|---|---|---|---|
| 0.5 | 15 | 0.75 | 0.01167 | 0.2377 |
| 1.5 | 35 | 0.9 | 0.01875 | 0.5331 |
| -0.5 | 25 | 0.3 | 0.00848 | 0.1737 |

## PINN timing

Median PINN temperature inference was 0.917 ms versus 336.83 ms for SPMe construction and solve over 121 output points. The ratio was 367.5×. These are different model workloads. Temperature RMSE for the benchmark condition was 2.561 °C.

## Independent capacity and forecasting check

The reference is Chen2020 SPMe with solvent-diffusion-limited SEI. Capacity is the discharged Ah in each cycle. The estimator starts at the measured first-cycle capacity for each condition. Capacity MAE across later cycles is **0.040883 Ah**.

| C-rate | Ambient °C | Cycles | Capacity MAE Ah | SPMe final fade | Twin final fade |
|---|---|---|---|---|---|
| 0.6 | 15 | 34 | 0.055674 | 1.730% | 1.007% |
| 1.0 | 25 | 34 | 0.022131 | 1.233% | 1.733% |
| 1.5 | 35 | 34 | 0.044844 | 0.966% | 3.264% |

The two recurrent models retain their original synthetic training data and are evaluated against 21 windows from separate SPMe trajectories at +20 cycles. **Persistence has the lowest SOH MAE on this benchmark.**

| Model | SOH MAE | SOH RMSE | MAPE % | Capacity MAE Ah |
|---|---|---|---|---|
| persistence | 0.000488 | 0.000490 | 0.049455 | 0.002295 |
| linear | 0.005075 | 0.013680 | 0.514562 | 0.023918 |
| gru | 0.013227 | 0.014880 | 1.338109 | 0.061803 |
| lstm | 0.013781 | 0.015381 | 1.394298 | 0.064408 |

NASA PCoE status — No usable NASA PCoE file under data/. Files used: none.

![Capacity fade from the result JSON](../results/figures/capacity_fade.png)

## Anomaly detection

The pointwise threshold was fitted on healthy seeds to target 1.0% false alarms before hysteresis. The table reports held-out cell-and-time samples. Delay includes detected episodes and top-k is measured at the final observation of each fault run.

| Detector | Precision | Recall | F1 | False alarm rate | Mean delay s | Top 1 | Top 3 | Missed runs |
|---|---|---|---|---|---|---|---|---|
| Reference residuals | 47.14% | 46.27% | 46.70% | 5.01% | 763.3 | 75.00% | 96.88% | 11 |
| Median temperature baseline | 31.41% | 51.61% | 39.05% | 10.89% | 820.0 | 53.12% | 71.88% | 4 |
| Signal-statistics baseline | 36.67% | 47.65% | 41.44% | 7.95% | 227.5 | 71.88% | 90.62% | 8 |

![Detector comparison generated from the results](../results/figures/anomaly_benchmarks.png)

## Charging checks

Expected labels come from our own simulated policy and serve as policy consistency checks. 34/34 labels matched with 0 current ceiling violations across the labelled table and fault-coupling runs.

| Case | Fault cell status | Before | After | Permitted A | Limiting factor |
|---|---|---|---|---|---|
| strong resistance fault | Abnormal | ALLOWED | RESTRICTED | 0.240 | detector |
| mild resistance fault | Warning | ALLOWED | ALLOWED | 0.800 | stress |
| healthy control | Warning | ALLOWED | ALLOWED | 0.800 | stress |

## Limitations

SPMe is a simulation reference. Thermal parameters fitted on a 5 Ah Chen2020 cell are reused in the seeded virtual pack, which uses approximately 3 Ah cells. The deployed PINN was trained on discharge and can extrapolate during charging and fault conditions. Healthy reference bands cover a finite CC-discharge grid, with peer and rate-of-change features used in charge. Weak capacity and cooling mechanisms can be missed. Real pack, charger, and physical-safety validation remain open.
