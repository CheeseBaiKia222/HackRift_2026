"""Sample guests so the demo opens mid-evening. All names and plates are made up."""

from __future__ import annotations

from typing import Optional

from .engine import Venue

SAMPLE_GUESTS = [
    dict(name="Marcus Tan", plate="SLK 4821 D", weight_kg=78, sex="male", access="locker", slot=7,
         check_in=0, drinks=[(5, "beer"), (25, "beer"), (45, "beer"), (65, "beer"), (85, "beer"), (105, "beer")]),
    dict(name="Priya Nair", plate="SMB 302 H", weight_kg=58, sex="female", access="digital",
         check_in=5, drinks=[(10, "wine"), (75, "wine")]),
    dict(name="Daniel Lim", plate="SKQ 7716 A", weight_kg=85, sex="male", access="gate", check_in=0,
         drinks=[(2, "shot"), (12, "shot"), (22, "shot"), (32, "shot"), (42, "shot"), (52, "shot"), (60, "cocktail")]),
    dict(name="Goh Hui Min", plate="SJA 9054 R", weight_kg=52, sex="female", access="locker", slot=12,
         check_in=20, drinks=[(30, "wine")]),
    dict(name="Jason Ong", plate="SLR 118 Z", weight_kg=70, sex="male", access="digital", check_in=10,
         drinks=[(15, "beer"), (40, "beer"), (65, "beer")], tamper=(95, "remove")),
]

# Finished three drinks in the last quarter hour, then walks to the kiosk.
LAST_ROUND_GUEST = dict(name="Arjun Menon", plate="SNB 2640 K", weight_kg=76, sex="male", access="locker", slot=3,
                        check_in=0, drinks=[(10, "beer"), (35, "beer"), (76, "cocktail"), (82, "shot"), (86, "beer")])


def build_demo_venue(seed: Optional[int] = None, prerun_minutes: int = 70) -> Venue:
    return _build(SAMPLE_GUESTS, seed, prerun_minutes)


def build_last_round_venue() -> Venue:
    """Opens at the moment a guest would pass a breath test while still climbing."""
    return _build([*SAMPLE_GUESTS, LAST_ROUND_GUEST], seed=4, prerun_minutes=92)


def _build(guests: list[dict], seed: Optional[int], prerun_minutes: int) -> Venue:
    v = Venue(seed=seed)
    for s in guests:
        g = v.check_in(s["name"], s["weight_kg"], s["sex"], s["access"],
                       plate=s["plate"], slot=s.get("slot"), at=s["check_in"])
        for t, kind in s["drinks"]:
            v.schedule_drink(g.id, t, kind)
        g.tamper_at = s.get("tamper")
    v.advance(prerun_minutes)
    return v
