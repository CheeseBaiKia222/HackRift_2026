"""Plain data types shared by the engine and the API."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class Status(str, Enum):
    MONITORING = "monitoring"   # bracelet on, car available at checkout
    LOCKED = "locked"           # over (or projected over) the limit
    VOIDED = "voided"           # bracelet tampered with before checkout
    RELEASED = "released"       # car handed back
    RIDE = "ride"               # ride home booked, car held overnight
    DRIVER = "driver"           # designated driver nominated
    OVERNIGHT = "overnight"     # car parked overnight


STUCK = {Status.LOCKED, Status.VOIDED}


@dataclass
class Drink:
    t: int
    kind: str
    grams: float                # what the guest really drinks
    recorded: bool = True       # False = bought by a friend, so the venue never logged it
    served: bool = False


@dataclass
class HistPoint:
    t: int
    bac: float                  # ground truth, simulation only
    reading: Optional[float]    # what the bracelet reported (None = no contact)
    estimate: Optional[float]   # smoothed signal used for decisions


@dataclass
class Event:
    t: int
    who: str
    msg: str
    level: str = ""             # "", "ok" or "bad"


@dataclass
class KioskState:
    returned: bool = False
    damaged: bool = False
    breath_pct: Optional[float] = None
    breath_ug: Optional[int] = None
    breath_t: Optional[int] = None
    breath_ok: Optional[bool] = None    # breath alone was under the limit
    held: bool = False                  # breath was fine but the AI forecast held the car
    forecast: Optional[dict] = None     # AI forecast made at the breath test
    retest_t: Optional[int] = None      # when a retest is likely to pass
