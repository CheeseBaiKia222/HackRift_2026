"""Train the release-risk model on simulated nights.

    pip install -r requirements-train.txt
    python -m training.train
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPRegressor

from haltkey import config
from haltkey.devices import Breathalyser, TransdermalBracelet
from haltkey.forecast import HORIZON_MIN, HORIZONS, MODEL_PATH, Observer, ReleaseRiskModel
from haltkey.physiology import Body

from .population import random_person

OUTPUT_SCALE = 100.0        # train on BAC x 100 so targets are near 1
N_OUT = len(HORIZONS) + 1


def night(rng: random.Random, samples: int = 6):
    """Simulate one person and yield (features, true future BAC) at random moments."""
    p = random_person(rng)
    tr = p.traits
    body = Body(p.weight_kg, config.WIDMARK_R[p.sex] * tr.r_scale, tr.absorption_per_hour, tr.elimination_pct_per_hour)
    obs, band, kiosk = Observer(p.weight_kg, p.sex), TransdermalBracelet("train"), Breathalyser()
    last = p.pours[-1].t if p.pours else 60
    tail = 720 if rng.random() < 0.15 else 120          # some people come back the next morning
    times = {rng.randint(3, last + tail) for _ in range(samples)}
    off_at = rng.randint(3, last + tail) if rng.random() < 0.35 else 10_000
    bac = []
    for t in range(max(times) + 1):
        for d in p.pours:
            if d.t == t:
                body.ingest(d.grams)
                if d.recorded:
                    obs.log_drink(config.DRINKS[d.kind][0])
        bac.append(body.tick(1))
        lagged = bac[t - tr.lag_min] if t >= tr.lag_min else 0.0
        obs.step(band.sample(lagged * tr.sensor_gain, rng) if t < off_at else None)
        if t in times:
            future = copy.copy(body)
            curve = [body.bac] + [future.tick(1) for _ in range(HORIZON_MIN)]
            truth = [curve[h] for h in HORIZONS] + [max(curve)]
            yield obs.features(), truth
            yield obs.features(kiosk.measure(body.bac, rng).bac_pct), truth


def dataset(seed: int, nights: int):
    rng = random.Random(seed)
    rows = [row for _ in range(nights) for row in night(rng)]
    return np.array([r[0] for r in rows]), np.array([r[1] for r in rows])


def fit(x, y, seed):
    net = MLPRegressor(hidden_layer_sizes=(64, 32), alpha=1e-4, batch_size=512, learning_rate_init=2e-3, max_iter=40,
                       early_stopping=True, n_iter_no_change=6, random_state=seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        return net.fit(x, y)


def export(net) -> list:
    return [[np.round(w, 5).tolist(), np.round(b, 5).tolist()] for w, b in zip(net.coefs_, net.intercepts_)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nights", type=int, default=16000)
    n = ap.parse_args().nights
    # Separate people for each stage, so the uncertainty is learned from honest errors.
    (xa, ya), (xb, yb), (xc, yc) = dataset(1, n), dataset(2, n // 2), dataset(3, n // 2)
    lo, hi, mean, scale = xa.min(0), xa.max(0), xa.mean(0), xa.std(0) + 1e-9
    norm = lambda x: (np.clip(x, lo, hi) - mean) / scale  # noqa: E731

    center = fit(norm(xa), (ya - xa[:, :N_OUT]) * OUTPUT_SCALE, 1)
    err = np.abs((yb - xb[:, :N_OUT]) * OUTPUT_SCALE - center.predict(norm(xb)))
    spread = fit(norm(xb), err * 1.2533, 2)             # mean |error| -> sigma for a normal curve
    data = {"lo": lo.tolist(), "hi": hi.tolist(), "mean": mean.tolist(), "scale": scale.tolist(),
            "center": export(center), "spread": export(spread), "output_scale": OUTPUT_SCALE,
            "calibration": [[1.7, 0.0], [1.7, 0.0]], "trained_on_nights": n}

    model = ReleaseRiskModel(data)
    c, s = model.predict(xc)
    has = xc[:, -4] > 0.5
    for flag in (0, 1):
        m = has == bool(flag)
        z = np.concatenate([(c[m, -1] - L) / s[m, -1] for L in config.ALLOWED_LIMITS])
        over = np.concatenate([yc[m, -1] >= L for L in config.ALLOWED_LIMITS])
        near = np.abs(z) < 6
        lr = LogisticRegression(C=1e6).fit(z[near, None], over[near])
        data["calibration"][flag] = [float(lr.coef_[0, 0]), float(lr.intercept_[0])]
        print(f"breath={flag}: peak error formula {np.abs(xc[m, N_OUT - 1] - yc[m, -1]).mean():.4f}"
              f" -> AI {np.abs(c[m, -1] - yc[m, -1]).mean():.4f} | calibration {data['calibration'][flag]}")
        model = ReleaseRiskModel(data)
        r = model.risk(c[m, -1], s[m, -1], 0.08, bool(flag))
        for a, b in ((0, .02), (.02, .1), (.1, .3), (.3, .7), (.7, .95), (.95, 1.01)):
            k = (r >= a) & (r < b)
            print(f"   said {a:.2f}-{b:.2f}: n={k.sum():6d} mean said {r[k].mean():.3f} happened {(yc[m, -1][k] >= .08).mean():.3f}")
    MODEL_PATH.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"Saved {MODEL_PATH} ({MODEL_PATH.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
