from pathlib import Path
from functools import lru_cache
import json
import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).parent
WINDOW, H = 8, 20
CONTRACT = dict(
    inputs=["soh", "mean_temp_C", "mean_c_rate", "peak_stress_MPa", "resistance_ohm"],
    window=WINDOW,
    horizon=H,
    target="cumulative SOH loss x1000, cycles 1..20",
)


class Network(nn.Module):
    def __init__(self, name):
        super().__init__()
        self.rnn = {"gru": nn.GRU, "lstm": nn.LSTM}[name](5, 24, batch_first=True)
        self.out = nn.Linear(24, H)

    def forward(self, x):
        return self.out(self.rnn(x)[0][:, -1])


@lru_cache
def load(name, root=ROOT):
    m = json.loads((root / "manifest.json").read_text())
    bundle = torch.load(root / f"{name}.pt", map_location="cpu", weights_only=True)
    if (
        m != bundle["manifest"]
        or any(m.get(k) != v for k, v in CONTRACT.items())
        or bundle["model"] != name
    ):
        raise ValueError("Forecast input contract mismatch")
    stats = np.array([m["mean"], m["std"]])
    if stats.shape != (2, 5) or not np.isfinite(stats).all() or min(stats[1]) <= 0:
        raise ValueError("Invalid normalization")
    net = Network(name)
    net.load_state_dict(bundle["weights"])
    return net.eval(), stats


@torch.no_grad()
def predict(x, name):
    net, (mean, std) = load(name)
    return np.clip(
        x[:, -1, 0, None]
        - net(torch.tensor((x - mean) / std, dtype=torch.float32)).numpy() / 1000,
        0,
        x[:, -1, 0, None],
    )


def baselines(x):
    last = x[:, -1, 0, None]
    return dict(
        persistence=last * np.ones(H),
        linear=last + (last - x[:, 0, 0, None]) * np.arange(1, H + 1) / (WINDOW - 1),
    )


def forecasts(rows):
    if len(rows) < WINDOW:
        return {}
    x = np.stack(rows[-WINDOW:], axis=1)
    return {
        k: v.tolist()
        for k, v in (baselines(x) | {n: predict(x, n) for n in ("gru", "lstm")}).items()
    }
