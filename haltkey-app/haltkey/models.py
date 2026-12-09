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
    grams: float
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
class Alert:
    id: int
    t: int
    guest_id: int
    kind: str                   # "lock", "tamper", "breath", "driver" or "checkin"
    team: str                   # "security" or "bar"
    title: str
    msg: str
    ack_by: Optional[str] = None    # staff member who is responding
    ack_at: Optional[int] = None
    closed_at: Optional[int] = None  # set when the car is released


@dataclass
class KioskState:
    returned: bool = False
    damaged: bool = False
    breath_pct: Optional[float] = None
    breath_ug: Optional[int] = None
    breath_t: Optional[int] = None


@dataclass
class DriverContact:
    id: int
    name: str
    phone: str
    source: str                  # "here" or "contact"; fictional demo contacts


@dataclass
class DriverRequest:
    contact_id: int
    channel: str                 # simulated "call" or "message"
    requested_at: int
    state: str = "waiting"       # waiting, accepted, declined, no_response, arrived, cancelled, completed
    identity_verified: bool = False
    breath_pct: Optional[float] = None
