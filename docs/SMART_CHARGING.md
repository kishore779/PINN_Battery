# Charging Advisor

The advisor controls simulated current only. POST `/api/charging/evaluate` or `/api/charging/start` accepts a charger profile. For the default pack:

```json
{"nominal_voltage":360,"max_voltage":420,"rated_current":1.2,"mode":"CC-CV"}
```

Nominal voltage is 3.6 S and maximum charge voltage is 4.2 S. The compatibility check requires both ratings within 0.01 V of the simulation pack and current at or below 3 P amperes. The operating modes are CC, CC-CV and variable-current. CC stops when the requested current would exceed the ECM voltage limit. CC-CV reduces current to satisfy that limit, and variable-current also follows its scheduled request.

Six ceilings apply to each decision:

- Health uses 1C times present Ah times P, capped at 3 P amperes.
- Temperature scales between the PINN watch and critical thresholds, with zero current at or below 0 °C.
- Stress uses the largest absolute radial or tangential stress and the same watch-to-critical ramp.
- ECM taper checks pack voltage, the highest group voltage and SOC at the end of the next step.
- Existing risk and SOH penalties reduce the pack ceiling.
- The reference detector applies a further ceiling of 8% of rated pack current if a cell is Abnormal.

The controller applies the lowest permitted current and reports the controlling constraint. A positive reduction yields RESTRICTED, while a zero ceiling or incompatible charger yields REJECTED. The PINN continues to use its discharge-trained physics inputs and can extrapolate during charge. See [validation](PHASE2_VALIDATION.md) for the policy checks and simulated fault coupling.

POST `/api/charging/stop` stops charging and resumes the scenario. GET `/api/charging/status` and the WebSocket expose the last decision and recent current samples.
