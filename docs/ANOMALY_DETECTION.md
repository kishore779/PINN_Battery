# Reference-based anomaly detection

Run `python -m scripts.evaluate_anomaly --refit` to generate the versioned healthy reference and held-out fault evaluation. Seeds 10–12 fit bands around S1–S4 and offset operating points. Healthy calibration seeds 20–21 select an upper score quantile. Evaluation starts at seed 100. The lookup chooses the nearest rate and ambient condition and interpolates on nominal progress. It supplies means and standard deviations for PINN temperature, voltage, SOC, heat, stress, and the two physics residuals.

The detector combines absolute standardized residuals, peer deviation and relative change. Diffusion and thermal residuals use autograd derivatives of the trained PINN and the continuous operating point. During charging, the classifier uses peer and change features. The reference was calibrated on discharge. Two consecutive high scores set Abnormal. Lower recovery thresholds prevent a single sample from immediately clearing an alert. The top contributions are exposed as reasons. An Abnormal cell adds a sixth charging ceiling.

Resistance and cooling faults change ECM coefficients. Capacity faults reduce active capacity. Overheating adds a local heat source. The seed sets variation around the requested severity. Ground truth records activation separately from detection status.

The original precomputed signal-statistics result is retained for replay when available. The live evaluation adapts its rolling mean, standard deviation, minimum and maximum score to the ECM sensor channels. It also evaluates the old median-temperature ranking. [Measured metrics and misses](PHASE2_VALIDATION.md)
