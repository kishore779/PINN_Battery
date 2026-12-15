"""Synthetic cycle ageing and ideal parallel-group aggregation."""

import numpy as np
from ..pack_config import PARALLEL, SERIES, DEGRADED_CELL_ID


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


def usable(q):
    return float(q.reshape(-1, PARALLEL).sum(1).min())


class Capacity:
    def __init__(self, params):
        self.q0, self.r, _ = params.T
        self.r = self.r.copy()
        self.r[DEGRADED_CELL_ID - 1] *= 1.5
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

    def update(self, cells, soc, current):
        sample = exposure(cells)
        self.count += 1
        self.total += sample[:, :2]
        self.peak = np.maximum(self.peak, sample[:, 2])
        q = self.q0 * self.soh
        for i, c in enumerate(cells):
            h = self.soh[i]
            r = self.r[i] * (2 - h)
            c.update(
                q0_ah=self.q0[i],
                capacity_ah=q[i],
                soh=h,
                resistance=r,
                voltage=3 + 1.2 * soc + current * r / PARALLEL,
                band="Good" if h >= 0.9 else "Watch" if h >= 0.8 else "Degraded",
            )
        return dict(
            original_ah=usable(self.q0),
            capacity_ah=usable(q),
            energy_wh=usable(q) * SERIES * 3.6,
            mean_soh=self.soh.mean(),
            std_soh=self.soh.std(),
            spread=np.ptp(self.soh),
            soc=soc,
            trend=self.trend,
        )
