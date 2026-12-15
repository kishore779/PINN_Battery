# Capacity and SOH

This is a synthetic ageing experiment. PACK_SEED defaults to 42. The engine
draws initial Ah, resistance and cooling uniformly in [2.94,3.06],
[0.036,0.044] ohm and [0.9,1.1]. Cell 37 (last cell in smaller packs)
gets a 1.5× ageing resistance proxy. The Phase I damage index increases ECM resistance during repeated discharge. A discharge wrap completes one cycle. Charging
samples contribute to exposure but do not increment the cycle counter.

At each wrap, take mean PINN temperature T in °C, mean effective rate C and
peak absolute radial or tangential stress M in MPa. For previous SOH h and
starting resistance R, subtract

    0.00035 exp(clip((T−25)/30,−3,3)) (0.5+0.5C) (1+M/50) (R/0.04) (2−h)

SOH has a 1% numerical floor. Coefficients and bands are modelling assumptions.
Good begins at 90%, Watch at 80%, Degraded below 80%. Capacity is Q0 times h.
Imbalance uses population standard deviation and range. Sum consecutive groups
of P capacities and take the minimum across S. Full usable Wh uses 3.6 S volts.
The ECM supplies Coulomb-counted SOC and terminal voltage. Read the [pack model](PACK_MODEL.md) for current sharing and thermal assumptions.

## Reproduction

From root, run `python -m digital_twin.capacity.train` to replace both weights
and manifest, then restart the server. No B1/B3 files are read. Seed 73
generates 100 independent synthetic cells, with six PINN samples per
20-cycle exposure block and ten blocks. Split by cell before windowing
(70 training, 15 validation, 15 test). Validation MAE selects each checkpoint.

The float32 batch shape is [cells, 8 cycles oldest first, 5 features].
Order is SOH fraction, mean temperature °C, mean C-rate, peak stress MPa,
resistance proxy in ohms. Standardize with training-window statistics in
[manifest.json](../digital_twin/capacity/manifest.json). Each 24-unit
recurrent network emits cumulative loss ×1000 for offsets 1 through 20.
Inference subtracts predicted loss from last SOH and clips to [0,last SOH].
Each weights bundle carries a matching manifest checked before inference.

GET /api/capacity/pack and /api/capacity/cells return live estimates.
GET /api/capacity/cell/37/forecast?horizon=10&model=gru returns up to
120 history points, ten future estimates and both baselines. HTTP 409 means
warm-up. WebSocket forecast arrays use cell ID minus one and offset minus one.

## Independent reference

The [validation runner](PHASE2_VALIDATION.md) compares capacity trajectories and the saved forecasters with separate Chen2020 SPMe cycling with SEI growth. Place optional NASA PCoE files under `data/`. The loader accepts original `B####.mat` discharge structs or a tidy CSV with `nasa` in its filename and columns `capacity_ah`, `mean_temp_C`, `mean_current_A`. Files need at least 28 usable cycles. PINN stress and resistance are derived proxies for NASA inputs.
