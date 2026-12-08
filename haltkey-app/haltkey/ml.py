"""XGBoost risk forecast: shared feature extraction and model loading.

The same `guest_features` function builds rows for training (haltkey/train.py) and for
live predictions in the engine, so the two can never drift apart.

Features use only what a venue would really know: the bracelet signal, the venue's own
drink log, and what the guest entered at check-in. The simulated true BAC is never a
feature; training uses it only to make the label.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from . import config

if TYPE_CHECKING:  # pragma: no cover
    from .engine import Guest

MODEL_DIR = Path(__file__).resolve().parent / "ai_model"
CLASSIFIER_FILE = MODEL_DIR / "risk_classifier.json"
REGRESSOR_FILE = MODEL_DIR / "bac_regressor.json"
METRICS_FILE = MODEL_DIR / "metrics.json"

FEATURES = [
    "bracelet_pct",          # latest bracelet estimate (last reading if paused)
    "bracelet_slope_per_hr", # bracelet trend over the last 20 min
    "sensor_ok",             # 1 when the bracelet is currently sensing
    "grams_served",          # alcohol served so far (venue drink log)
    "grams_last_30",         # alcohol served in the last 30 min
    "drinks_served",
    "min_since_first_drink",
    "min_since_last_drink",
    "min_since_check_in",
    "weight_kg",
    "female",
    "limit_pct",             # venue release limit the label is measured against
]

NO_DRINK_MIN = 600.0         # stand-in for "no drink yet" in the time-since features


def guest_features(g: "Guest", t: int, limit: float) -> list[float]:
    served = [d for d in g.drinks if d.served and d.t <= t]
    grams = sum(d.grams for d in served)
    recent = sum(d.grams for d in served if d.t > t - 30)
    first = min((d.t for d in served), default=None)
    last = max((d.t for d in served), default=None)
    sensing = g.bracelet.sensor_sensed
    reading = g.bracelet.estimate if sensing else g.bracelet.last_reading
    return [
        float(reading or 0.0),
        g.slope(t) * 60,
        1.0 if sensing else 0.0,
        float(grams),
        float(recent),
        float(len(served)),
        NO_DRINK_MIN if first is None else float(t - first),
        NO_DRINK_MIN if last is None else float(t - last),
        float(t - g.check_in),
        float(g.body.weight_kg),
        1.0 if g.sex == "female" else 0.0,
        float(limit),
    ]


def rule_forecast(g: "Guest", t: int) -> float:
    """The original hand-written forecast (bracelet trend vs drink-log estimate)."""
    horizon = config.PREDICT_HORIZON_MIN
    reading = g.bracelet.estimate if g.bracelet.estimate is not None else (g.bracelet.last_reading or 0.0)
    trend = reading + max(0.0, g.slope(t)) * horizon
    served = [d for d in g.drinks if d.served]
    log_est = 0.0
    if served:
        grams = sum(d.grams for d in served)
        hours = (t + horizon - min(d.t for d in served)) / 60
        log_est = max(0.0, grams / (config.FORECAST_R * g.body.weight_kg * 10)
                      - config.ELIMINATION_PCT_PER_HOUR * hours)
    return max(trend, log_est)


def rule_risk(forecast_pct: float, limit: float) -> float:
    return 1 / (1 + math.exp(-(forecast_pct / limit - 0.9) * 10))


class RiskModel:
    """Trained XGBoost pair: P(over the limit in 30 min) and BAC in 30 min."""

    kind = "xgboost"

    def __init__(self, classifier, regressor, info: dict) -> None:
        self._clf = classifier
        self._reg = regressor
        self.info = info

    def predict(self, row: list[float]) -> tuple[float, float]:
        import numpy as np

        x = np.asarray([row], dtype=np.float32)
        risk = float(self._clf.inplace_predict(x)[0])
        bac = max(0.0, float(self._reg.inplace_predict(x)[0]))
        return bac, risk


_cache: dict[str, Optional[RiskModel]] = {}


def load_model() -> Optional[RiskModel]:
    """Load the trained model once. Returns None if xgboost or the files are missing,
    so the app falls back to the hand-written rule instead of failing."""
    if "model" in _cache:
        return _cache["model"]
    model = None
    try:
        import xgboost as xgb

        if CLASSIFIER_FILE.exists() and REGRESSOR_FILE.exists():
            clf, reg = xgb.Booster(), xgb.Booster()
            clf.load_model(str(CLASSIFIER_FILE))
            reg.load_model(str(REGRESSOR_FILE))
            info = json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else {}
            model = RiskModel(clf, reg, info)
    except Exception:  # missing xgboost/OpenMP or unreadable model: use the rule
        model = None
    _cache["model"] = model
    return model
