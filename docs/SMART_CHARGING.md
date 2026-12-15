# Charging advisor

Software simulation only. These illustrative thresholds have no hardware
validation. The PINN models discharge, with training inputs 0.5–2C and
10–35 °C ambient. Charging uses the current magnitude and reversed discharge
progress. Taper, damage or cooling can take inputs outside those ranges.
The PINN configuration reports held-out relative L2 of 0.587. Do not use
these decisions to operate a charger.

POST /api/charging/evaluate or /api/charging/start accepts this example
for the default simulation.

```json
{"nominal_voltage":360,"max_voltage":420,"rated_current":1.2,"mode":"CC-CV"}
```

Nominal voltage is the energy rating basis (3.6 S). Maximum charge voltage
is a distinct ceiling (4.2 S). The simulated matching tolerance is 0.01 V.
Above 3 P amperes, mismatched ratings and unsupported modes are rejected.
CC stops at 80% SOC. CC-CV and variable-current follow the same taper.
Evaluation logs a preview without changing the active controller.
POST /api/charging/stop resumes scenario discharge. GET /api/charging/status
and /ws/pack include the controller decision and last 100 charging samples.

Each tick uses the previous state. Compute the following ceilings per cell
in pack amperes, then take the global minimum and cap by the request.

* Health uses 1C times present Ah times P, capped at 3 P.
* Temperature scales 3 P linearly from watch to critical, with zero at or below 0 °C.
* Stress uses the larger absolute stress with the same watch-to-critical ramp.
* Taper falls from 3 P at 80% SOC to zero at 99.9%. A second bound solves
  3 + 1.2 (SOC + I Δt / Qpack) + I R / P ≤ 4.2 for I. Δt is simulated
  hours, with 18 scaled seconds representing one hour.
* Anomaly scales 3 P by the smaller of the risk multiplier (1, 0.85, 0.5, 0)
  and a linear ramp from full at 90% health to zero at 60%. S6's 65% ceiling
  on warnings is already covered by the stricter risk multiplier during charge.
  The original S6 discharge intervention remains separate.

A zero ceiling rejects and ends charging. A positive reduction restricts.
The decision reports the physical limiting cell even for an incompatible
profile. Reasons identify the compatibility failure separately. State and
events are in memory. There is no persistence or multi-worker synchronization.
