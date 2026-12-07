"""AI release-risk forecast.

A physics-informed neural network. The textbook Widmark formula makes a first forecast of
the next 60 minutes; a small network trained on simulated nights then corrects it using what
the venue can actually observe (bracelet history, recorded drinks, weight, sex, breath test)
and says how unsure it is. The result is a probability of being over the limit at any point
in the next hour, assuming no more drinks.

The model never sees true BAC or a guest's hidden `Traits`. Training code: `training/train.py`.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np

from . import config
from .physiology import Body

MODEL_PATH = Path(__file__).with_name("model_data") / "release_risk.json"
HORIZON_MIN = 60
HORIZONS = (0, 15, 30, 45, 60)          # minutes ahead; the final output is the 60-min peak
_MINUTES = np.arange(HORIZON_MIN + 1)
_ABSORBED = 1 - np.exp(-config.ABSORPTION_RATE_PER_HOUR * _MINUTES / 60)
_ELIMINATED = config.ELIMINATION_PCT_PER_HOUR * _MINUTES / 60


def physics_forecast(bac: float, stomach_pct: float) -> np.ndarray:
    """Average-person BAC at each horizon, then the peak, if no more drinks are taken."""
    curve = np.maximum(0.0, bac + stomach_pct * _ABSORBED - _ELIMINATED)
    return np.append(curve[list(HORIZONS)], curve.max())


class Observer:
    """Everything the venue can observe about one guest, minute by minute."""

    def __init__(self, weight_kg: float, sex: str) -> None:
        self.female = sex == "female"
        self.shadow = Body(weight_kg, config.WIDMARK_R[sex])   # textbook body, recorded drinks only
        self.shadow_bac: list[float] = []
        self.readings: list[float] = []                        # valid readings; stops at return/tamper
        self.drinks: list[tuple[int, float]] = []              # (minute, share of BAC it can add)

    def log_drink(self, grams: float) -> None:
        self.shadow.ingest(grams)
        self.drinks.append((len(self.shadow_bac), grams / self.shadow.grams_per_pct))

    def step(self, reading: Optional[float]) -> None:
        self.shadow_bac.append(self.shadow.tick(1))
        if reading is not None:
            self.readings.append(reading)

    def physics(self, breath_pct: Optional[float] = None) -> np.ndarray:
        now = self.shadow.bac if breath_pct is None else breath_pct
        return physics_forecast(now, self.shadow.stomach_g / self.shadow.grams_per_pct)

    def features(self, breath_pct: Optional[float] = None) -> np.ndarray:
        t, n = len(self.shadow_bac), len(self.readings)

        def reading(ago: int) -> float:
            end = n - ago
            return sum(self.readings[max(0, end - 5):end]) / min(5, end) if end > 0 else 0.0

        def shadow(ago: int) -> float:
            i = n - 1 - ago
            return self.shadow_bac[i] if i >= 0 else 0.0

        def served(window: int) -> float:
            return sum(p for at, p in self.drinks if t - at <= window)

        r0, has = reading(0), breath_pct is not None
        breath = breath_pct if has else 0.0
        return np.array([
            *self.physics(breath_pct),
            self.shadow.stomach_g / self.shadow.grams_per_pct,
            r0, reading(10), reading(20), reading(40), reading(60),
            shadow(20), shadow(40), shadow(60),
            served(15), served(30), served(60), served(120), served(10_000),
            min(240, t - self.drinks[-1][0]) / 240 if self.drinks else 1.0,
            min(360, t) / 360, min(240, t - n) / 240,
            self.shadow.grams_per_pct / 1000, float(self.female), float(has),
            breath, breath - self.shadow.bac if has else 0.0, breath - r0 if has else 0.0,
        ])


@dataclass
class Forecast:
    curve: list[float]          # expected BAC at HORIZONS
    spread: list[float]         # typical error (about 1 sigma) at HORIZONS
    peak: float                 # expected highest BAC in the next hour
    risk: float                 # probability of being over the limit within the hour
    clear_in_min: int           # minutes until a release is likely to pass

    def as_dict(self, t: int) -> dict:
        return {"t": t, "horizons": list(HORIZONS), "curve": [round(v, 4) for v in self.curve],
                "spread": [round(v, 4) for v in self.spread], "peak": round(self.peak, 4),
                "risk": round(self.risk, 3), "clear_in_min": self.clear_in_min}


class ReleaseRiskModel:
    def __init__(self, data: dict) -> None:
        self.lo, self.hi = np.array(data["lo"]), np.array(data["hi"])
        self.mean, self.scale = np.array(data["mean"]), np.array(data["scale"])
        self.center = self._layers(data["center"])
        self.spread = self._layers(data["spread"])
        self.calibration = data["calibration"]      # [without breath, with breath] -> (slope, offset)
        self.output_scale = data["output_scale"]

    @staticmethod
    def _layers(raw: list) -> list[tuple[np.ndarray, np.ndarray]]:
        return [(np.array(w), np.array(b)) for w, b in raw]

    @staticmethod
    def _run(layers, x: np.ndarray) -> np.ndarray:
        for w, b in layers[:-1]:
            x = np.maximum(0.0, x @ w + b)
        w, b = layers[-1]
        return x @ w + b

    def predict(self, features: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Expected BAC and typical error for each horizon plus the peak. Accepts a batch."""
        x = (np.clip(features, self.lo, self.hi) - self.mean) / self.scale
        center = features[..., :len(HORIZONS) + 1] + self._run(self.center, x) / self.output_scale
        spread = np.maximum(0.001, self._run(self.spread, x) / self.output_scale)
        return np.maximum(0.0, center), spread

    def risk(self, peak, spread, limit: float, has_breath: bool):
        a, b = self.calibration[int(has_breath)]
        return 1 / (1 + np.exp(-np.clip(a * (peak - limit) / spread + b, -40, 40)))

    def forecast(self, obs: Observer, limit: float, breath_pct: Optional[float] = None,
                 max_risk: float = config.AI_RELEASE_MAX_RISK) -> Forecast:
        center, spread = self.predict(obs.features(breath_pct))
        has = breath_pct is not None
        risk = float(self.risk(center[-1], spread[-1], limit, has))
        return Forecast(center[:-1].tolist(), spread[:-1].tolist(), float(center[-1]), risk,
                        self._clear_in(center, spread, limit, has, max_risk) if risk >= max_risk else 0)

    def _clear_in(self, center, spread, limit, has, max_risk) -> int:
        """First minute the expected BAC sits far enough under the limit to be released."""
        a, b = self.calibration[int(has)]
        z = (math.log(max_risk / (1 - max_risk)) - b) / a           # risk == max_risk at this z
        target = np.minimum(limit, limit + z * spread[:-1])
        last_over = max((i for i in range(len(HORIZONS)) if center[i] >= target[i]), default=None)
        if last_over is None:
            return HORIZONS[1]
        if last_over < len(HORIZONS) - 1:
            return HORIZONS[last_over + 1]
        return HORIZON_MIN + math.ceil((center[-2] - target[-1]) / config.ELIMINATION_PCT_PER_HOUR * 60)


@lru_cache(maxsize=1)
def load_model() -> ReleaseRiskModel:
    return ReleaseRiskModel(json.loads(MODEL_PATH.read_text(encoding="utf-8")))
