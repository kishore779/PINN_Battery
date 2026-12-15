"""Run from repository root with python -m digital_twin.capacity.train."""

import json
import numpy as np
import torch
from . import advance, aggregate
from .forecast import ROOT, WINDOW, H, CONTRACT, Network, predict, baselines
from ..pack_config import variation
from ..pinn_inference import load_model


def trajectories():
    rng = np.random.default_rng(73)
    model = load_model()
    params = variation(73, 100)
    rates = rng.uniform(0.6, 1.9, 100)
    ambient = rng.uniform(12, 33, 100)
    r = params[:, 1] * rng.uniform(0.95, 1.55, 100)
    h = np.ones(100)
    rows = []
    for block in range(10):
        samples = []
        for t in np.linspace(0, 1, 6):
            batch = []
            for i, rate in enumerate(rates):
                cr = rate * (1 + 0.15 * (1 - h[i]))
                st = model.predict_cell_state(
                    t,
                    cr,
                    ambient[i]
                    + 4 * (r[i] / 0.04 / params[i, 2] - 1) * cr**2
                    + block * 0.35,
                )
                batch.append(
                    [st["T_C"], cr, max(abs(st["sigma_r_MPa"]), abs(st["sigma_t_MPa"]))]
                )
            samples.append(batch)
        for _ in range(20):
            row = advance(h, *aggregate(samples), r)
            rows.append(row)
            h = row[:, 0]
    return np.stack(rows, axis=1), params[:, 0]


def windows(data):
    a = np.stack(
        [data[:, i : i + WINDOW + H] for i in range(data.shape[1] - WINDOW - H + 1)], 1
    ).reshape(-1, WINDOW + H, 5)
    return a[:, :WINDOW], a[:, WINDOW:, 0]


def train():
    torch.manual_seed(73)
    torch.set_num_threads(1)
    data, q = trajectories()
    x, y = windows(data[:70])
    vx, vy = windows(data[70:85])
    test, truth = windows(data[85:])
    mean, std = x.mean((0, 1)), x.std((0, 1))
    manifest = CONTRACT | dict(
        mean=mean.tolist(),
        std=std.tolist(),
        seed=73,
        split="zero-based cells 0:70 train, 70:85 validation, 85:100 test",
    )
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))

    def tensor(a):
        return torch.tensor(a, dtype=torch.float32)

    inputs = tensor((x - mean) / std)
    target = tensor((x[:, -1, 0, None] - y) * 1000)
    predictions = baselines(test)
    for name in ("gru", "lstm"):
        net = Network(name)
        opt = torch.optim.Adam(net.parameters(), lr=0.01)
        best = np.inf
        for epoch in range(35):
            for ids in torch.randperm(len(x)).split(256):
                loss = (net(inputs[ids]) - target[ids]).square().mean()
                opt.zero_grad()
                loss.backward()
                opt.step()
            with torch.no_grad():
                score = np.abs(
                    vx[:, -1, 0, None]
                    - net(tensor((vx - mean) / std)).numpy() / 1000
                    - vy
                ).mean()
                if score < best:
                    best = score
                    torch.save(
                        dict(model=name, manifest=manifest, weights=net.state_dict()),
                        ROOT / f"{name}.pt",
                    )
        predictions[name] = predict(test, name)
    for name, p in predictions.items():
        d = p[:, -1] - truth[:, -1]
        print(
            name,
            np.abs(d).mean(),
            np.sqrt((d * d).mean()),
            np.abs(d / truth[:, -1]).mean() * 100,
            np.abs(d.reshape(15, -1) * q[85:, None]).mean(),
        )


if __name__ == "__main__":
    train()
