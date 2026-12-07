"""The venue simulation: guests, the custody-and-return loop, and the lock rules."""

from __future__ import annotations

import random
from typing import Optional

from . import config
from .devices import Breathalyser, TransdermalBracelet, VehicleAccess, make_access
from .forecast import Observer, load_model
from .models import STUCK, Drink, Event, HistPoint, KioskState, Status
from .physiology import Body, Traits


class Guest:
    def __init__(self, gid: int, name: str, plate: str, weight_kg: float, sex: str,
                 access: VehicleAccess, check_in: int, traits: Traits = Traits()) -> None:
        if sex not in config.WIDMARK_R:
            raise ValueError("sex must be 'male' or 'female'")
        self.id = gid
        self.name = name
        self.plate = plate
        self.sex = sex
        self.traits = traits                        # hidden from every decision rule
        self.body = Body(weight_kg, config.WIDMARK_R[sex] * traits.r_scale,
                         traits.absorption_per_hour, traits.elimination_pct_per_hour)
        self.observer = Observer(weight_kg, sex)    # what the venue can actually see
        self.bracelet = TransdermalBracelet(serial=f"HK-{gid:05d}")
        self.access = access
        self.check_in = check_in
        self.drinks: list[Drink] = []
        self.hist: list[HistPoint] = []
        self.status = Status.MONITORING
        self.why = ""
        self.kiosk = KioskState()
        self.tamper_at: Optional[tuple[int, str]] = None   # scripted tamper for demos
        self.released_at: Optional[int] = None
        self.released_to_driver = False
        self.ride_eta: Optional[int] = None
        self.collect_from: Optional[int] = None

    # -- history helpers -------------------------------------------------
    def point_at(self, t: int) -> Optional[HistPoint]:
        if not self.hist:
            return None
        i = t - self.hist[0].t
        return self.hist[i] if 0 <= i < len(self.hist) else None

    @property
    def latest(self) -> Optional[HistPoint]:
        return self.hist[-1] if self.hist else None

    def slope(self, now: int) -> float:
        """Change in the bracelet estimate per minute over the trend window."""
        a = self.point_at(now - config.PREDICT_SLOPE_WINDOW_MIN)
        b = self.point_at(now)
        if not a or not b or a.estimate is None or b.estimate is None:
            return 0.0
        return (b.estimate - a.estimate) / config.PREDICT_SLOPE_WINDOW_MIN


class Venue:
    def __init__(self, name: str = "Quayside Social", seed: Optional[int] = None) -> None:
        self.name = name
        self.t = 0
        self.limit = config.DEFAULT_LIMIT_PCT
        self.mode = "ai"            # what decides: "ai", "trend" or "reading"
        self.ai = load_model()
        self.guests: dict[int, Guest] = {}
        self.events: list[Event] = []
        self.rng = random.Random(seed)
        self.breathalyser = Breathalyser()
        self._next_id = 1
        self._next_slot = 1

    # -- setup -----------------------------------------------------------
    def check_in(self, name: str, weight_kg: float, sex: str, access_kind: str,
                 plate: Optional[str] = None, slot: Optional[int] = None,
                 at: Optional[int] = None, traits: Traits = Traits()) -> Guest:
        name = name.strip()
        if not name:
            raise ValueError("Name is required")
        plate = plate or self._random_plate()
        if access_kind == "locker":
            if slot is None:
                slot = self._next_slot
            self._next_slot = max(self._next_slot, slot + 1)
        slot = slot or 0
        g = Guest(self._next_id, name[:40], plate, weight_kg, sex,
                  make_access(access_kind, plate, slot), self.t if at is None else at, traits)
        self._next_id += 1
        g.access.lock()  # venue holds the car from check-in
        self.guests[g.id] = g
        self._log(g, f"Checked in. Bracelet {g.bracelet.serial} issued; "
                     f"{g.access.label.lower()} taken into custody.", t=g.check_in)
        return g

    def schedule_drink(self, gid: int, t: int, kind: str, recorded: bool = True,
                       grams: Optional[float] = None) -> None:
        standard, _ = self._drink(kind)
        self.get(gid).drinks.append(Drink(t=t, kind=kind, grams=grams or standard, recorded=recorded))

    def set_mode(self, mode: str) -> None:
        if mode not in config.MODES:
            raise ValueError(f"mode must be one of {config.MODES}")
        self.mode = mode

    def set_limit(self, limit: float) -> None:
        if round(limit, 3) not in config.ALLOWED_LIMITS:
            raise ValueError(f"limit must be one of {config.ALLOWED_LIMITS}")
        self.limit = round(limit, 3)

    # -- clock -----------------------------------------------------------
    def advance(self, minutes: int = 1) -> None:
        for _ in range(max(0, int(minutes))):
            self.t += 1
            for g in self.guests.values():
                self._step(g)

    def _step(self, g: Guest) -> None:
        t = self.t
        if t < g.check_in:
            return
        for d in g.drinks:
            if not d.served and d.t <= t:
                self._drink_up(g, d)
        bac = g.body.tick(1)

        if g.tamper_at and g.tamper_at[0] == t and g.bracelet.skin_contact:
            self._tamper(g, g.tamper_at[1])

        lagged = g.point_at(t - g.traits.lag_min)
        reading = g.bracelet.sample(lagged.bac * g.traits.sensor_gain if lagged else 0.0, self.rng)
        g.observer.step(reading)
        g.hist.append(HistPoint(t=t, bac=bac, reading=reading, estimate=g.bracelet.estimate))
        self._apply_rules(g)

    def _apply_rules(self, g: Guest) -> None:
        if g.kiosk.returned:
            return
        if g.status in (Status.MONITORING, Status.LOCKED) and not g.bracelet.skin_contact:
            g.status = Status.VOIDED
            g.why = "Skin contact lost — bracelet off before checkout"
            what = "clasp broken" if g.bracelet.condition == "broken" else "removed"
            self._log(g, f"Tamper alert: bracelet {what}. Session voided, car locked.", "bad")
            return
        if g.status != Status.MONITORING:
            return
        est = g.bracelet.estimate
        if est is None:
            return
        if est >= self.limit:
            self._lock(g, "Bracelet reading over limit",
                       f"Locked: bracelet reads {est:.3f}% (limit {self.limit:.3f}%).")
            return
        if self.mode == "ai":
            fc = self.ai.forecast(g.observer, self.limit)
            if fc.risk >= config.AI_LOCK_RISK:
                self._lock(g, "AI forecast: likely over the limit within the hour",
                           f"AI lock: {fc.risk:.0%} chance of being over {self.limit:.2f}% within "
                           f"60 min (expected peak {fc.peak:.3f}%).")
            return
        if self.mode == "trend" and est >= self.limit * config.PREDICT_MIN_FRACTION:
            projected = est + max(0.0, g.slope(self.t)) * config.PREDICT_HORIZON_MIN
            if projected >= self.limit:
                self._lock(g, f"Projected to pass limit within {config.PREDICT_HORIZON_MIN} min",
                           f"Trend lock: trend projects {projected:.3f}% "
                           f"within {config.PREDICT_HORIZON_MIN} min.")

    # -- guest and kiosk actions -----------------------------------------
    def serve_drink(self, gid: int, kind: str, recorded: bool = True) -> None:
        g = self.get(gid)
        if g.kiosk.returned or g.status == Status.RELEASED:
            raise ValueError("Session is closed")
        grams, label = self._drink(kind)
        d = Drink(t=self.t, kind=kind, grams=grams, recorded=recorded)
        g.drinks.append(d)
        self._drink_up(g, d)
        if recorded:
            self._log(g, f"Served: {label} ({grams} g alcohol).")

    def tamper(self, gid: int, kind: str) -> None:
        g = self.get(gid)
        if g.kiosk.returned or not g.bracelet.skin_contact:
            raise ValueError("Bracelet is not on the wrist")
        self._tamper(g, kind)
        self._apply_rules(g)

    def return_bracelet(self, gid: int) -> None:
        g = self.get(gid)
        if g.kiosk.returned:
            raise ValueError("Bracelet already returned")
        g.kiosk.damaged = not g.bracelet.skin_contact
        g.kiosk.returned = True
        g.bracelet.returned = True
        if g.kiosk.damaged:
            self._log(g, "Bracelet returned damaged — staff review required.", "bad")
        else:
            self._log(g, "Bracelet returned intact.")

    def breath_test(self, gid: int) -> dict:
        g = self.get(gid)
        if not g.kiosk.returned:
            raise ValueError("Return the bracelet before the breath test")
        if g.status in (Status.RIDE, Status.OVERNIGHT):
            if self.t < g.collect_from:
                raise ValueError("Car is held overnight: collection opens at 07:00")
        elif g.status not in (Status.MONITORING, Status.LOCKED, Status.VOIDED):
            raise ValueError(f"No breath test needed: status is {g.status.value}")
        res = self.breathalyser.measure(g.body.bac, self.rng)
        g.kiosk.breath_pct, g.kiosk.breath_ug, g.kiosk.breath_t = res.bac_pct, res.breath_ug, self.t
        witnessed = "Staff-witnessed breath " if g.status == Status.VOIDED else "Breath "
        fc = self.ai.forecast(g.observer, self.limit, res.bac_pct)
        g.kiosk.forecast = fc.as_dict(self.t)
        g.kiosk.breath_ok = res.bac_pct < self.limit
        # The AI can only add a hold. It never overrides a failed breath test.
        g.kiosk.held = g.kiosk.breath_ok and self.mode == "ai" and fc.risk >= config.AI_RELEASE_MAX_RISK
        out = {"bac_pct": res.bac_pct, "breath_ug": res.breath_ug, "held": g.kiosk.held, "forecast": g.kiosk.forecast}
        if g.kiosk.breath_ok and not g.kiosk.held:
            g.kiosk.retest_t = None
            msg = self._release(g)
            self._log(g, f"{witnessed}{res.bac_pct:.3f}% — pass. {msg}.", "ok")
            return {"passed": True, **out}
        wait = max(5, fc.clear_in_min)
        g.kiosk.retest_t = self.t + wait
        if g.status != Status.VOIDED:
            g.status = Status.LOCKED
            g.why = "Breath is under the limit now, but the AI forecast says it may not stay there" \
                if g.kiosk.held else "Kiosk breath test over limit"
        if g.kiosk.held:
            self._log(g, f"{witnessed}{res.bac_pct:.3f}% — under limit, but AI hold: {fc.risk:.0%} chance of "
                         f"being over within 60 min (expected peak {fc.peak:.3f}%).", "bad")
        else:
            self._log(g, f"{witnessed}{res.bac_pct:.3f}% — over limit. Vehicle stays locked.", "bad")
        return {"passed": False, **out, "retest_in_min": wait}

    def choose_alternative(self, gid: int, choice: str) -> None:
        g = self.get(gid)
        failed_breath = g.kiosk.breath_pct is not None and g.kiosk.breath_pct >= self.limit
        if g.status not in STUCK and not (failed_breath and g.status == Status.MONITORING):
            raise ValueError("Alternatives are offered only when the car is locked")
        if choice == "ride":
            g.status, g.ride_eta = Status.RIDE, self.t + config.RIDE_ETA_MIN
            g.collect_from = self._next_collection()
            self._log(g, "Ride booked through ride-hail partner. Car held in custody overnight.", "ok")
        elif choice == "driver":
            g.status = Status.DRIVER
            self._log(g, "Designated driver nominated; awaiting driver breath test.", "ok")
        elif choice == "overnight":
            g.status, g.collect_from = Status.OVERNIGHT, self._next_collection()
            self._log(g, "Overnight parking booked. Collect from 07:00 with sober reading.", "ok")
        else:
            raise ValueError("choice must be ride, driver or overnight")

    def driver_breath_test(self, gid: int, driver_bac: float = 0.0) -> dict:
        g = self.get(gid)
        if g.status != Status.DRIVER:
            raise ValueError("No designated driver nominated")
        res = self.breathalyser.measure(driver_bac, self.rng)
        driver_limit = min(config.DRIVER_LIMIT_PCT, self.limit)
        if res.bac_pct >= driver_limit:
            g.status, g.why = Status.LOCKED, "Designated driver did not pass the breath test"
            self._log(g, f"Driver breath {res.bac_pct:.3f}% — over the {driver_limit:.2f}% driver limit. "
                         f"Keys withheld.", "bad")
            return {"passed": False, "bac_pct": res.bac_pct}
        g.released_to_driver = True
        msg = self._release(g)
        self._log(g, f"Driver breath {res.bac_pct:.3f}% — pass. {msg} to designated driver.", "ok")
        return {"passed": True, "bac_pct": res.bac_pct}

    # -- read models for the API -----------------------------------------
    def get(self, gid: int) -> Guest:
        if gid not in self.guests:
            raise KeyError(gid)
        return self.guests[gid]

    def snapshot(self) -> dict:
        gs = list(self.guests.values())
        count = lambda *s: sum(1 for g in gs if g.status in s)  # noqa: E731
        return {
            "venue": self.name, "t": self.t, "start_minute": config.START_MINUTE_OF_DAY,
            "limit": self.limit, "mode": self.mode,
            "driver_limit": min(config.DRIVER_LIMIT_PCT, self.limit),
            "release_max_risk": config.AI_RELEASE_MAX_RISK,
            "drinks": {k: {"grams": v[0], "label": v[1]} for k, v in config.DRINKS.items()},
            "kpis": {
                "active": count(Status.MONITORING, Status.LOCKED, Status.VOIDED),
                "locked": count(Status.LOCKED), "tamper": count(Status.VOIDED),
                "safe_rides": count(Status.RIDE, Status.DRIVER, Status.OVERNIGHT),
                "released": count(Status.RELEASED),
            },
            "guests": [self._guest_json(g) for g in gs],
            "events": [e.__dict__ for e in self.events[-40:]][::-1],
        }

    def history(self, gid: int) -> dict:
        g = self.get(gid)
        return {"id": g.id, "check_in": g.check_in, "t": self.t,
                "points": [[p.t, round(p.bac, 4), None if p.reading is None else round(p.reading, 4)]
                           for p in g.hist]}

    def _guest_json(self, g: Guest) -> dict:
        last = g.latest
        return {
            "id": g.id, "name": g.name, "plate": g.plate,
            "access": g.access.kind, "access_label": g.access.label, "slot": g.access.slot,
            "status": g.status.value, "why": g.why, "check_in": g.check_in,
            "bracelet": g.bracelet.condition, "skin_contact": g.bracelet.skin_contact,
            "reading": None if not last or last.reading is None else round(last.reading, 4),
            "true_bac": None if not last else round(last.bac, 4),
            "slope": g.slope(self.t), "drinks_served": sum(d.served and d.recorded for d in g.drinks),
            "kiosk": g.kiosk.__dict__, "release_msg": g.access.release_message(),
            "released_at": g.released_at, "released_to_driver": g.released_to_driver,
            "ride_eta": g.ride_eta, "collect_from": g.collect_from,
            "retest_in_min": None if g.kiosk.retest_t is None else max(0, g.kiosk.retest_t - self.t),
            "forecast": self._live_forecast(g),
        }

    # -- internals -------------------------------------------------------
    def _live_forecast(self, g: Guest) -> Optional[dict]:
        """Forecast from the bracelet and recorded drinks, until a breath test replaces it."""
        if not g.hist or g.kiosk.forecast or g.status == Status.RELEASED:
            return None
        return self.ai.forecast(g.observer, self.limit).as_dict(self.t)

    @staticmethod
    def _drink_up(g: Guest, d: Drink) -> None:
        d.served = True
        g.body.ingest(d.grams)
        if d.recorded:
            g.observer.log_drink(config.DRINKS[d.kind][0])

    def _next_collection(self) -> int:
        """Simulated minute of the next 07:00."""
        wait = (config.COLLECT_MINUTE_OF_DAY - config.START_MINUTE_OF_DAY - self.t) % 1440
        return self.t + (wait or 1440)

    def _tamper(self, g: Guest, kind: str) -> None:
        if kind == "remove":
            g.bracelet.remove()
        elif kind == "break":
            g.bracelet.break_clasp()
        else:
            raise ValueError("tamper kind must be remove or break")

    def _lock(self, g: Guest, why: str, msg: str) -> None:
        g.status, g.why = Status.LOCKED, why
        g.access.lock()
        self._log(g, msg, "bad")

    def _release(self, g: Guest) -> str:
        g.status, g.released_at = Status.RELEASED, self.t
        return g.access.release()

    def _drink(self, kind: str) -> tuple[int, str]:
        if kind not in config.DRINKS:
            raise ValueError(f"Unknown drink: {kind}")
        return config.DRINKS[kind]

    def _log(self, g: Optional[Guest], msg: str, level: str = "", t: Optional[int] = None) -> None:
        self.events.append(Event(t=self.t if t is None else t, who=g.name if g else "", msg=msg, level=level))
        self.events.sort(key=lambda e: e.t)

    def _random_plate(self) -> str:
        r = self.rng
        return (f"S{r.choice('ABCDEFGHJKLMNPQRSTUVWXYZ')}K {r.randint(100, 9899)} "
                f"{r.choice('ABCDEHJKLMPRSTUXYZ')}")
