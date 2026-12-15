# Pack electrical and thermal model

The pack arranges consecutive sets of P cells in parallel and joins S groups in series. Positive current discharges. Each group solves Kirchhoff’s current law and a common terminal voltage with individual cell OCV, polarization and conductance. Ideal busbars have no separate impedance.

The 1RC source is a piecewise-linear Chen2020 SPMe rest-voltage table. `python -m scripts.validate_ecm --refit` regenerates the JSON fit. The calibration uses a 1C, 25 °C, 600 s discharge trace for resistance, polarization and thermal parameters. Validation uses separate conditions. The virtual pack keeps the project’s seeded 3 Ah class variation and uses the calibrated lookup, RC and thermal constants.

SOC integrates branch current divided by available charge. Ohmic resistance varies with absolute temperature and the synthetic damage state. Polarization follows an exponential RC update. Heat sums I²R0 and the time-averaged R1 loss. A lumped thermal balance adds ambient cooling and symmetric neighbor heat exchange. Local overheating injects additional power separately.

Urban discharge repeats a 120 s profile with rest through 10 s, launch peaking at 1.6 times demand at 25 s, cruise at 0.8 times demand from 38 through 75 s and a return to zero by 95 s. S6 applies a 35% demand reduction to the series current on a warning or critical Cell 37 signal. Repeated live discharge cycles use an idealized recharge between cycles. The accelerated clock represents one simulated hour in 18 scaled seconds.

Charge requests are constrained by modelled end-of-step voltage and SOC. Positive restrictions permit charging with less current. The coupled model supplies the PINN operating point. API fields distinguish `ecm_T_C` from PINN `T_C` and `heat_W` from temperature. See [validation](PHASE2_VALIDATION.md) for measured errors and model limitations.
