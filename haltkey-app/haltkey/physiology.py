"""Simulated blood-alcohol model (Widmark with first-order absorption)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from . import config


@dataclass(frozen=True)
class Traits:
    """How one person (and their bracelet) differs from the textbook average.

    The simulator uses these to make guests realistic. They are hidden from every
    decision rule and from the AI, exactly as they would be at a real venue.
    """

    r_scale: float = 1.0
    absorption_per_hour: float = config.ABSORPTION_RATE_PER_HOUR
    elimination_pct_per_hour: float = config.ELIMINATION_PCT_PER_HOUR
    lag_min: int = config.SENSOR_LAG_MIN
    sensor_gain: float = 1.0

    @classmethod
    def sample(cls, rng: random.Random) -> "Traits":
        def clipped(mean: float, sd: float, lo: float, hi: float) -> float:
            return min(hi, max(lo, rng.gauss(mean, sd)))
        return cls(
            r_scale=clipped(1.0, 0.06, 0.85, 1.15),
            absorption_per_hour=math.exp(clipped(math.log(3.5), 0.35, math.log(1.5), math.log(8))),
            elimination_pct_per_hour=clipped(0.016, 0.003, 0.010, 0.025),
            lag_min=round(clipped(45, 12, 25, 80)),
            sensor_gain=clipped(1.0, 0.08, 0.8, 1.2),
        )


class Body:
    """Tracks alcohol in the stomach and in the blood for one person.

    BAC (%) = grams of alcohol in the body / (r * weight_kg * 10).
    """

    def __init__(self, weight_kg: float, r: float,
                 absorption_per_hour: float = config.ABSORPTION_RATE_PER_HOUR,
                 elimination_pct_per_hour: float = config.ELIMINATION_PCT_PER_HOUR) -> None:
        if not 30 <= weight_kg <= 250:
            raise ValueError("weight_kg must be between 30 and 250")
        if not 0.4 <= r <= 0.8:
            raise ValueError("Widmark r must be between 0.4 and 0.8")
        self.weight_kg = weight_kg
        self.r = r
        self.absorption_per_hour = absorption_per_hour
        self.elimination_pct_per_hour = elimination_pct_per_hour
        self.stomach_g = 0.0
        self.body_g = 0.0

    @property
    def grams_per_pct(self) -> float:
        """Grams of alcohol that raise BAC by 1 percentage point."""
        return self.r * self.weight_kg * 10

    @property
    def bac(self) -> float:
        return self.body_g / self.grams_per_pct

    def ingest(self, grams: float) -> None:
        self.stomach_g += grams

    def tick(self, minutes: float = 1.0) -> float:
        """Advance the body by `minutes` and return the new BAC."""
        absorbed = self.stomach_g * (1 - math.exp(-self.absorption_per_hour * minutes / 60))
        self.stomach_g -= absorbed
        self.body_g += absorbed
        eliminated = self.elimination_pct_per_hour * self.grams_per_pct * minutes / 60
        self.body_g = max(0.0, self.body_g - eliminated)
        return self.bac
