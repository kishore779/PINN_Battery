"""Synthetic cycle ageing and ideal parallel-group aggregation."""

import numpy as np
from ..pack_config import PARALLEL, SERIES


def advance(previous, temp, rate, stress, resistance):
    damage = (
        0.00035
        * np.exp(np.clip((temp - 25) / 30, -3, 3))
        * (0.5 + 0.5 * rate)
        * (1 + stress / 50)
        * resistance
        / 0.04
    )
    soh = np.maximum(0.01, previous - damage * (2 - previous))
    return np.column_stack([soh, temp, rate, stress, resistance * (2 - soh)])


def exposure(cells):
    return np.array(
        [
            [
                c["T_C"],
                c["eff_c_rate"],
                max(abs(c["sigma_r_MPa"]), abs(c["sigma_t_MPa"])),
            ]
            for c in cells
        ]
    )


def aggregate(samples):
    x = np.array(samples)
    return x[:, :, 0].mean(0), x[:, :, 1].mean(0), x[:, :, 2].max(0)


def usable(q, parallel=None):
    return float(q.reshape(-1, parallel or PARALLEL).sum(1).min())


class Capacity:
    def __init__(self, params, series=SERIES, parallel=PARALLEL, degraded=True):
        self.series = series
        self.parallel = parallel
        self.q0, self.r, _ = params.T
        self.r = self.r.copy()
        if degraded:
            self.r[min(37, len(params)) - 1] *= 1.5
        self.soh = np.ones(len(params))
        self.count = 0
        self.total = np.zeros((len(params), 2))
        self.peak = np.zeros(len(params))
        self.rows = []
        self.trend = []

    def finish(self, cycle):
        row = advance(self.soh, *(self.total / self.count).T, self.peak, self.r)
        self.count = 0
        self.total.fill(0)
        self.peak.fill(0)
        self.soh = row[:, 0]
        self.rows = (self.rows + [row])[-120:]
        self.trend = (self.trend + [dict(cycle=cycle, soh=self.soh.mean())])[-120:]

    def update(self, cells, soc):
        sample = exposure(cells)
        self.count += 1
        self.total += sample[:, :2]
        self.peak = np.maximum(self.peak, sample[:, 2])
        q = self.q0 * self.soh
        for i, c in enumerate(cells):
            h = self.soh[i]
            h = min(1.0, c["capacity_ah"] / self.q0[i]) if "capacity_ah" in c else h
            c.update(
                q0_ah=self.q0[i],
                capacity_ah=c.get("capacity_ah", q[i]),
                soh=h,
                band="Good" if h >= 0.9 else "Watch" if h >= 0.8 else "Degraded",
            )
        q = np.array([c["capacity_ah"] for c in cells])
        soh = q / self.q0
        return dict(
            original_ah=usable(self.q0, self.parallel),
            capacity_ah=usable(q, self.parallel),
            energy_wh=usable(q, self.parallel) * self.series * 3.6,
            mean_soh=soh.mean(),
            std_soh=soh.std(),
            spread=np.ptp(soh),
            soc=soc,
            trend=self.trend,
        )
