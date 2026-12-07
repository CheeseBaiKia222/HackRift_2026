"""Simulated blood-alcohol model (Widmark with first-order absorption)."""

from __future__ import annotations

import math

from . import config


class Body:
    """Tracks alcohol in the stomach and in the blood for one person.

    BAC (%) = grams of alcohol in the body / (r * weight_kg * 10).
    """

    def __init__(self, weight_kg: float, r: float) -> None:
        if not 30 <= weight_kg <= 250:
            raise ValueError("weight_kg must be between 30 and 250")
        if not 0.4 <= r <= 0.8:
            raise ValueError("Widmark r must be between 0.4 and 0.8")
        self.weight_kg = weight_kg
        self.r = r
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
        absorbed = self.stomach_g * (1 - math.exp(-config.ABSORPTION_RATE_PER_HOUR * minutes / 60))
        self.stomach_g -= absorbed
        self.body_g += absorbed
        eliminated = config.ELIMINATION_PCT_PER_HOUR * self.grams_per_pct * minutes / 60
        self.body_g = max(0.0, self.body_g - eliminated)
        return self.bac


def minutes_until_below(bac: float, limit: float) -> int:
    """Rough minutes until a BAC falls under `limit`, ignoring alcohol still being absorbed."""
    if bac < limit:
        return 0
    return math.ceil((bac - limit + 0.002) / config.ELIMINATION_PCT_PER_HOUR * 60)
