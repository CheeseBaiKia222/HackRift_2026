"""Sample guests so the demo opens mid-evening. All names and plates are made up."""

from __future__ import annotations

from typing import Optional

from . import config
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


def build_demo_venue(seed: Optional[int] = None, prerun_minutes: int = 70) -> Venue:
    v = Venue(seed=seed)
    for s in SAMPLE_GUESTS:
        g = v.check_in(s["name"], s["weight_kg"], s["sex"], s["access"],
                       plate=s["plate"], slot=s.get("slot"), at=s["check_in"])
        for t, kind in s["drinks"]:
            v.schedule_drink(g.id, t, kind)
        g.tamper_at = s.get("tamper")
    v.advance(prerun_minutes)
    return v


# Scripted guest for the on-stage demo (static/demo.js). Made-up name and plate.
STORY_GUEST = dict(name="Ryan Koh", plate="SGX 2026 K", weight_kg=75, sex="male", access="locker")


def build_story_venue(seed: Optional[int] = None):
    """Demo venue plus one fresh guest for the scripted story. Returns (venue, guest)."""
    v = build_demo_venue(seed=seed)
    for g in v.guests.values():
        g.tamper_at = None          # keep background guests from raising alerts mid-story
    g = v.check_in(STORY_GUEST["name"], STORY_GUEST["weight_kg"], STORY_GUEST["sex"],
                   STORY_GUEST["access"], plate=STORY_GUEST["plate"], at=v.t + 1)
    v.advance(1)
    return v, g


def build_morning_retest_venue():
    """A repeatable late-drinking scenario: collection is open, but the guest is not sober."""
    v = Venue(seed=7)
    g = v.check_in("Morning demo guest", 75, "male", "locker", plate="SMD 700 A")
    for minute in (560, 570, 580, 590):
        v.schedule_drink(g.id, minute, "cocktail")
    v.advance(600)  # 06:00: fail checkout and arrange overnight parking.
    v.return_bracelet(g.id)
    v.breath_test(g.id)
    v.choose_alternative(g.id, "overnight")
    v.advance(config.PICKUP_FROM_MIN - v.t)
    return v, g
