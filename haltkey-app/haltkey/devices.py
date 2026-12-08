"""Mock hardware drivers.

Each class stands in for a real device. Swap one for a real driver by keeping the same
methods: the engine only talks to these interfaces.
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from . import config


class TransdermalBracelet:
    """Tamper-evident wearable that reads alcohol vapour through the skin."""

    def __init__(self, serial: str) -> None:
        self.serial = serial
        self.on_wrist = True
        self.clasp_intact = True
        self.returned = False
        self.sweat_detected = True  # Mock sensor input, independent of skin contact.
        self._estimate = 0.0
        self.last_reading: Optional[float] = None

    @property
    def skin_contact(self) -> bool:
        return self.on_wrist and self.clasp_intact

    @property
    def sensor_sensed(self) -> bool:
        return self.skin_contact and self.sweat_detected and not self.returned

    @property
    def condition(self) -> str:
        if not self.clasp_intact:
            return "broken"
        return "on" if self.on_wrist else "removed"

    @property
    def estimate(self) -> Optional[float]:
        """Smoothed, noise-free signal used for lock decisions."""
        return self._estimate if self.sensor_sensed else None

    def remove(self) -> None:
        self.on_wrist = False

    def wear(self) -> None:
        if self.returned or not self.clasp_intact:
            raise ValueError("A returned or broken bracelet cannot be worn again")
        if self.on_wrist:
            raise ValueError("Bracelet is already on the wrist")
        self.on_wrist = True

    def break_clasp(self) -> None:
        self.clasp_intact = False

    def sample(self, lagged_bac: float, rng: random.Random) -> Optional[float]:
        """Take one reading. `lagged_bac` is the true BAC from SENSOR_LAG_MIN ago."""
        if not self.sensor_sensed:
            return None
        self._estimate += (lagged_bac - self._estimate) / config.SENSOR_SMOOTHING_MIN
        noise = rng.uniform(-config.SENSOR_NOISE_PCT / 2, config.SENSOR_NOISE_PCT / 2)
        self.last_reading = max(0.0, self._estimate + noise)
        return self.last_reading


@dataclass
class BreathResult:
    bac_pct: float
    breath_ug: int


class Breathalyser:
    """Kiosk breath tester: measures current (not lagged) alcohol."""

    def measure(self, true_bac: float, rng: random.Random) -> BreathResult:
        noise = rng.uniform(-config.BREATH_NOISE_PCT / 2, config.BREATH_NOISE_PCT / 2)
        bac = max(0.0, true_bac + noise)
        return BreathResult(bac_pct=round(bac, 4), breath_ug=round(bac * config.UG_BREATH_PER_PCT_BAC))


class VehicleAccess(ABC):
    """Something the venue holds that stops the car being driven away."""

    kind: str = ""
    label: str = ""

    def __init__(self, plate: str) -> None:
        self.plate = plate
        self.locked = False

    def lock(self) -> None:
        self.locked = True

    def release(self) -> str:
        self.locked = False
        return self.release_message()

    @abstractmethod
    def release_message(self) -> str: ...

    @property
    def slot(self) -> Optional[str]:
        return None


class KeyLocker(VehicleAccess):
    kind, label = "locker", "Key locker"

    def __init__(self, plate: str, slot: int) -> None:
        super().__init__(plate)
        self._slot = f"{slot:02d}"

    @property
    def slot(self) -> Optional[str]:
        return self._slot

    def release_message(self) -> str:
        return f"Key locker slot {self._slot} opened"


class DigitalKey(VehicleAccess):
    kind, label = "digital", "Digital key"

    def release_message(self) -> str:
        return f"Digital key re-enabled for {self.plate}"


class ExitBarrier(VehicleAccess):
    kind, label = "gate", "Exit barrier"

    def release_message(self) -> str:
        return f"Exit barrier released for {self.plate}"


def make_access(kind: str, plate: str, slot: int) -> VehicleAccess:
    if kind == "locker":
        return KeyLocker(plate, slot)
    if kind == "digital":
        return DigitalKey(plate)
    if kind == "gate":
        return ExitBarrier(plate)
    raise ValueError(f"Unknown access kind: {kind}")
