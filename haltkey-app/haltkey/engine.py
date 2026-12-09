"""The venue simulation: guests, the custody-and-return loop, and the lock rules."""

from __future__ import annotations

import random
import re
import math
from typing import Optional

from . import config
from . import ml
from .devices import Breathalyser, TransdermalBracelet, VehicleAccess, make_access
from .models import Alert, Drink, Event, HistPoint, KioskState, Status, DriverContact, DriverRequest
from .physiology import Body, minutes_until_below


def clock_label(t: int) -> str:
    """Venue clock time (HH:MM) for simulated minute t."""
    m = (config.START_MINUTE_OF_DAY + t) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


class Guest:
    def __init__(self, gid: int, name: str, plate: str, weight_kg: float, sex: str,
                 access: VehicleAccess, check_in: int) -> None:
        if sex not in config.WIDMARK_R:
            raise ValueError("sex must be 'male' or 'female'")
        self.id = gid
        self.name = name
        self.plate = plate
        self.sex = sex
        self.body = Body(weight_kg, config.WIDMARK_R[sex])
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
        self.driver_contacts = [
            DriverContact(1, "Alex Chen", "0000 0101", "here"),
            DriverContact(2, "Jamie Lee", "0000 0102", "contact"),
            DriverContact(3, "Sam Wong", "0000 0103", "contact"),
        ]
        self.driver_request: Optional[DriverRequest] = None
        self.collected_from: Optional[str] = None       # "ride" or "overnight": car collected next morning
        self.ride_eta: Optional[int] = None
        self.ride_previous_status: Optional[Status] = None
        self.last_reading_at: Optional[int] = None
        self.parking_bay: Optional[str] = None
        self.risk = 0.0                                  # forecast chance of being over the limit
        self.forecast_pct = 0.0                          # forecast BAC at the horizon
        self.nudge_active = False
        self.nudge_snooze_until: Optional[int] = None
        self.nudges_sent = 0
        self.nudge_ride = False                          # ride booked from a nudge
        # For the end-of-night report.
        self.first_nudge_at: Optional[int] = None
        self.locked_at: Optional[int] = None             # first time the car was locked or voided
        self.lock_kind: Optional[str] = None             # "predicted", "reading", "breath" or "tamper"
        self.failed_breaths = 0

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
        if not a or not b or any(p.estimate is None for p in self.hist[-(config.PREDICT_SLOPE_WINDOW_MIN + 1):]):
            return 0.0
        return (b.estimate - a.estimate) / config.PREDICT_SLOPE_WINDOW_MIN


class Venue:
    def __init__(self, name: str = "Quayside Social", seed: Optional[int] = None,
                 use_model: bool = True) -> None:
        self.name = name
        self.model = ml.load_model() if use_model else None
        self.t = 0
        self.limit = config.DEFAULT_LIMIT_PCT
        self.predictive = True
        self.guests: dict[int, Guest] = {}
        self.events: list[Event] = []
        self.alerts: dict[int, Alert] = {}
        self.rng = random.Random(seed)
        self.breathalyser = Breathalyser()
        self._next_id = 1
        self._next_slot = 1

    # -- setup -----------------------------------------------------------
    def check_in(self, name: str, weight_kg: float, sex: str, access_kind: str,
                 plate: Optional[str] = None, slot: Optional[int] = None,
                 at: Optional[int] = None) -> Guest:
        name = name.strip()
        if not name:
            raise ValueError("Name is required")
        occupied = {g.parking_bay for g in self.guests.values() if g.parking_bay}
        parking_bay = next((bay for bay in config.PARKING_BAYS if bay not in occupied), None)
        if parking_bay is None:
            raise ValueError("Car park is full")
        plate = plate or self._random_plate()
        if access_kind == "locker":
            if slot is None:
                slot = self._next_slot
            self._next_slot = max(self._next_slot, slot + 1)
        slot = slot or 0
        g = Guest(self._next_id, name[:40], plate, weight_kg, sex,
                  make_access(access_kind, plate, slot), self.t if at is None else at)
        self._next_id += 1
        g.parking_bay = parking_bay
        g.access.lock()  # venue holds the car from check-in
        self.guests[g.id] = g
        self._log(g, f"Checked in. Bracelet {g.bracelet.serial} issued; "
                     f"{g.access.label.lower()} taken into custody.", t=g.check_in)
        return g

    def schedule_drink(self, gid: int, t: int, kind: str) -> None:
        grams, _ = self._drink(kind)
        self.get(gid).drinks.append(Drink(t=t, kind=kind, grams=grams))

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
                d.served = True
                g.body.ingest(d.grams)
        bac = g.body.tick(1)

        if g.tamper_at and g.tamper_at[0] == t and g.bracelet.skin_contact:
            self._tamper(g, g.tamper_at[1])

        lagged = g.point_at(t - config.SENSOR_LAG_MIN)
        reading = g.bracelet.sample(lagged.bac if lagged else 0.0, self.rng)
        if reading is not None:
            g.last_reading_at = t
        g.hist.append(HistPoint(t=t, bac=bac, reading=reading, estimate=g.bracelet.estimate))
        self._apply_rules(g)
        self._update_nudge(g)

    def _apply_rules(self, g: Guest) -> None:
        if g.kiosk.returned:
            return
        if g.status in (Status.MONITORING, Status.LOCKED) and not g.bracelet.clasp_intact:
            g.status = Status.VOIDED
            g.why = "Bracelet clasp broken — staff review required"
            self._mark_locked(g, "tamper")
            what = "clasp broken" if g.bracelet.condition == "broken" else "removed"
            self._log(g, f"Tamper alert: bracelet {what}. Session voided, car locked.", "bad")
            self._alert(g, "tamper", "security", f"Bracelet broken: {g.name}",
                        f"{g.plate} is locked. Find the guest and run a witnessed breath test.")
            return
        if g.status != Status.MONITORING or not g.bracelet.sensor_sensed:
            return
        est = g.bracelet.estimate
        if est is None:
            return
        if est >= self.limit:
            self._lock(g, "Bracelet reading over limit",
                       f"Locked: bracelet reads {est:.3f}% (limit {self.limit:.3f}%).")
            return
        if self.predictive and est >= self.limit * config.PREDICT_MIN_FRACTION:
            projected = est + max(0.0, g.slope(self.t)) * config.PREDICT_HORIZON_MIN
            if projected >= self.limit:
                self._lock(g, f"Projected to pass limit within {config.PREDICT_HORIZON_MIN} min",
                           f"Predictive lock: trend projects {projected:.3f}% "
                           f"within {config.PREDICT_HORIZON_MIN} min.", kind="predicted")

    # -- early-warning nudge ----------------------------------------------
    def forecast(self, g: Guest) -> tuple[float, float]:
        """Forecast BAC 30 min ahead and the chance it is over the limit.

        Uses the trained XGBoost model (haltkey/ai_model) when it is available, and the
        original hand-written rule otherwise, so the demo never breaks.
        """
        if self.model is not None:
            return self.model.predict(ml.guest_features(g, self.t, self.limit))
        forecast = ml.rule_forecast(g, self.t)
        return forecast, ml.rule_risk(forecast, self.limit)

    def _update_nudge(self, g: Guest) -> None:
        g.forecast_pct, g.risk = self.forecast(g)
        eligible = g.status == Status.MONITORING and not g.kiosk.returned
        snoozed = g.nudge_snooze_until is not None and self.t < g.nudge_snooze_until
        active = eligible and not snoozed and g.risk >= config.NUDGE_RISK
        if active and not g.nudge_active:
            g.nudges_sent += 1
            if g.first_nudge_at is None:
                g.first_nudge_at = self.t
            self._log(g, f"AI nudge sent: {g.risk:.0%} risk of passing the limit within "
                         f"{config.PREDICT_HORIZON_MIN} min. Ride home offered.")
        g.nudge_active = active

    def snooze_nudge(self, gid: int) -> None:
        g = self.get(gid)
        if not g.nudge_active:
            raise ValueError("No active nudge to snooze")
        g.nudge_active = False
        g.nudge_snooze_until = self.t + config.NUDGE_SNOOZE_MIN
        self._log(g, f"Nudge snoozed for {config.NUDGE_SNOOZE_MIN} min.")

    # -- guest and kiosk actions -----------------------------------------
    def serve_drink(self, gid: int, kind: str) -> None:
        g = self.get(gid)
        if g.kiosk.returned or g.status == Status.RELEASED:
            raise ValueError("Session is closed")
        grams, label = self._drink(kind)
        g.drinks.append(Drink(t=self.t, kind=kind, grams=grams))
        self._log(g, f"Served: {label} ({grams} g alcohol).")

    def tamper(self, gid: int, kind: str) -> None:
        g = self.get(gid)
        if g.kiosk.returned or g.status not in (Status.MONITORING, Status.LOCKED) or not g.bracelet.skin_contact:
            raise ValueError("Bracelet must be on the wrist in an active session")
        self._tamper(g, kind)
        self._apply_rules(g)

    def wear_bracelet(self, gid: int) -> None:
        g = self.get(gid)
        if g.kiosk.returned or g.status not in (Status.MONITORING, Status.LOCKED):
            raise ValueError("Bracelet can only be worn again in an active session")
        g.bracelet.wear()
        self._resume_reading(g)
        self._log(g, "Bracelet worn again. Readings require skin contact and a sweat signal; checkout breath test still required.")

    def set_sensor_signal(self, gid: int, sensed: bool) -> None:
        g = self.get(gid)
        if g.kiosk.returned or g.status not in (Status.MONITORING, Status.LOCKED):
            raise ValueError("Sensor signal can only be changed in an active session")
        g.bracelet.sweat_detected = sensed
        self._resume_reading(g)
        self._log(g, "Simulated sweat signal " + ("detected." if sensed else "lost. Readings paused; last reading retained."))

    def _resume_reading(self, g: Guest) -> None:
        lagged = g.point_at(self.t - config.SENSOR_LAG_MIN)
        # Both simulated inputs must be valid; missing measurements stay missing.
        reading = g.bracelet.sample(lagged.bac if lagged else 0.0, self.rng)
        if reading is not None:
            g.last_reading_at = self.t
            if g.latest and g.latest.t == self.t and g.latest.reading is None:
                g.latest.reading, g.latest.estimate = reading, g.bracelet.estimate
        self._apply_rules(g)

    def return_bracelet(self, gid: int) -> None:
        g = self.get(gid)
        if g.kiosk.returned:
            raise ValueError("Bracelet already returned")
        g.kiosk.damaged = not g.bracelet.clasp_intact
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
        if g.status not in (Status.MONITORING, Status.LOCKED, Status.VOIDED):
            raise ValueError(f"No breath test needed: status is {g.status.value}")
        res = self.breathalyser.measure(g.body.bac, self.rng)
        g.kiosk.breath_pct, g.kiosk.breath_ug, g.kiosk.breath_t = res.bac_pct, res.breath_ug, self.t
        witnessed = "Staff-witnessed breath " if g.status == Status.VOIDED else "Breath "
        if res.bac_pct < self.limit:
            msg = self._release(g)
            self._log(g, f"{witnessed}{res.bac_pct:.3f}% — pass. {msg}.", "ok")
            return {"passed": True, "bac_pct": res.bac_pct, "breath_ug": res.breath_ug}
        if g.status == Status.MONITORING:
            g.status, g.why = Status.LOCKED, "Kiosk breath test over limit"
            self._mark_locked(g, "breath")
        g.failed_breaths += 1
        self._alert_bar(g)
        self._alert(g, "breath", "security", f"Failed breath test: {g.name}",
                    f"Breath {res.bac_pct:.3f}% (limit {self.limit:.3f}%). "
                    f"Keep {g.plate} locked and help them get home.")
        self._log(g, f"{witnessed}{res.bac_pct:.3f}% — over limit. Vehicle stays locked.", "bad")
        return {"passed": False, "bac_pct": res.bac_pct, "breath_ug": res.breath_ug,
                "retest_in_min": minutes_until_below(res.bac_pct, self.limit)}

    def choose_alternative(self, gid: int, choice: str) -> None:
        g = self.get(gid)
        if choice not in ("ride", "driver", "overnight"):
            raise ValueError("choice must be ride, driver or overnight")
        if g.status in (Status.RIDE, Status.DRIVER, Status.OVERNIGHT):
            if g.status.value == choice:
                raise ValueError("This travel option is already selected")
            if g.status == Status.RIDE:
                self.cancel_ride(gid)
            else:
                g.status = Status.VOIDED if not g.bracelet.clasp_intact else Status.LOCKED
        from_nudge = g.nudge_active and g.status == Status.MONITORING
        if g.status not in (Status.MONITORING, Status.LOCKED, Status.VOIDED):
            raise ValueError("Travel options are available only before vehicle release")
        g.nudge_active = False
        g.driver_request = None
        if choice == "ride":
            g.ride_previous_status = g.status
            g.status, g.ride_eta = Status.RIDE, self.t + config.RIDE_ETA_MIN
            g.nudge_ride = from_nudge
            self._log(g, ("Ride booked from AI nudge, before reaching the limit. " if from_nudge else
                          "Ride booked through ride-hail partner. ") + "Car held in custody overnight.", "ok")
        elif choice == "driver":
            g.status = Status.DRIVER
            self._log(g, "Designated driver selected. Choose a trusted contact and send a simulated request.", "ok")
        elif choice == "overnight":
            g.status = Status.OVERNIGHT
            self._log(g, f"Overnight parking booked. Collect from {clock_label(config.PICKUP_FROM_MIN)} "
                         "with a sober breath test.", "ok")
        else:
            raise ValueError("choice must be ride, driver or overnight")

    def cancel_ride(self, gid: int) -> None:
        g = self.get(gid)
        if g.status != Status.RIDE:
            raise ValueError("No booked ride to cancel")
        g.status = g.ride_previous_status or Status.LOCKED
        g.ride_previous_status = None
        g.ride_eta = None
        g.access.lock()
        self._apply_rules(g)
        self._log(g, "Simulated ride cancelled. Choose another way home; vehicle remains in custody.")

    def add_driver_contact(self, gid: int, name: str, phone: str, source: str = "contact") -> DriverContact:
        g = self.get(gid)
        name, phone = name.strip(), phone.strip()
        if g.status == Status.RELEASED:
            raise ValueError("Session is closed")
        if not name or len(name) > 40:
            raise ValueError("Driver name must contain 1–40 characters")
        if not re.fullmatch(r"\+?[0-9 ()-]{5,24}", phone) or sum(c.isdigit() for c in phone) < 5:
            raise ValueError("Enter a demo phone number with 5–24 characters")
        if source not in ("here", "contact"):
            raise ValueError("Choose a friend here or a saved contact")
        contact = DriverContact(max((c.id for c in g.driver_contacts), default=0) + 1, name, phone, source)
        g.driver_contacts.append(contact)
        return contact

    def request_driver(self, gid: int, contact_id: int, channel: str) -> None:
        g = self.get(gid)
        if g.status != Status.DRIVER:
            raise ValueError("Select the designated-driver option first")
        contact = next((c for c in g.driver_contacts if c.id == contact_id), None)
        if contact is None:
            raise ValueError("Choose one of this patron's contacts")
        if channel not in ("call", "message"):
            raise ValueError("Choose call or message")
        if g.driver_request and g.driver_request.state in ("waiting", "accepted", "arrived"):
            raise ValueError("Cancel the current request before choosing another driver")
        g.driver_request = DriverRequest(contact_id, channel, self.t)
        self._log(g, f"Simulated {channel} to {contact.name}; awaiting response. No real communication sent.")

    def driver_event(self, gid: int, action: str) -> None:
        g = self.get(gid)
        request = g.driver_request
        if g.status != Status.DRIVER or request is None:
            raise ValueError("No active designated-driver request")
        transitions = {
            "accept": ("waiting", "accepted"), "decline": ("waiting", "declined"),
            "no_response": ("waiting", "no_response"), "arrive": ("accepted", "arrived"),
        }
        if action == "cancel":
            if request.state not in ("waiting", "accepted", "arrived"):
                raise ValueError("No pending driver request to cancel")
            request.state = "cancelled"
            request.identity_verified = False
        elif action == "verify":
            if request.state != "arrived" or request.identity_verified:
                raise ValueError("Driver must arrive before staff confirm identity and patron consent")
            request.identity_verified = True
        elif action in transitions:
            before, after = transitions[action]
            if request.state != before:
                raise ValueError(f"Cannot {action} a request that is {request.state}")
            request.state = after
        else:
            raise ValueError("Unknown driver action")
        self._log(g, f"Designated-driver demo: {action.replace('_', ' ')}. Vehicle remains in custody.")

    def driver_breath_test(self, gid: int, driver_bac: float = 0.0) -> dict:
        g = self.get(gid)
        request = g.driver_request
        if g.status != Status.DRIVER or request is None or request.state != "arrived":
            raise ValueError("The nominated driver must accept the request and arrive first")
        if not request.identity_verified:
            raise ValueError("Staff must confirm driver identity and patron consent first")
        if not g.kiosk.returned:
            raise ValueError("Return the patron's bracelet before driver handover")
        if not math.isfinite(driver_bac) or not 0 <= driver_bac <= 0.5:
            raise ValueError("Driver BAC must be between 0 and 0.5")
        res = self.breathalyser.measure(driver_bac, self.rng)
        request.breath_pct = res.bac_pct
        if res.bac_pct >= self.limit:
            self._log(g, f"Driver breath {res.bac_pct:.3f}% — over limit. Keys withheld.", "bad")
            self._alert(g, "driver", "security", f"Driver failed breath test: {g.name}",
                        f"Do not hand over {g.plate}. Offer another driver, a ride home or overnight parking.")
            return {"passed": False, "bac_pct": res.bac_pct}
        request.state = "completed"
        g.released_to_driver = True
        msg = self._release(g)
        contact = next(c for c in g.driver_contacts if c.id == request.contact_id)
        self._log(g, f"Driver breath {res.bac_pct:.3f}% — pass. {msg} to nominated driver {contact.name}.", "ok")
        return {"passed": True, "bac_pct": res.bac_pct}

    # -- next-morning collection -----------------------------------------
    def skip_to_morning(self) -> None:
        """Advance the clock to 07:00, when held cars can be collected."""
        if self.t >= config.PICKUP_FROM_MIN:
            raise ValueError(f"It is already past {clock_label(config.PICKUP_FROM_MIN)}")
        self.advance(config.PICKUP_FROM_MIN - self.t)

    def morning_pickup(self, gid: int) -> dict:
        """Sober breath test for a guest collecting a car held after a ride home or overnight parking."""
        g = self.get(gid)
        if g.status not in (Status.RIDE, Status.OVERNIGHT):
            raise ValueError("Morning collection is only for cars held after a ride home or overnight parking")
        if self.t < config.PICKUP_FROM_MIN:
            raise ValueError(f"Collection opens at {clock_label(config.PICKUP_FROM_MIN)}")
        if not g.kiosk.returned:
            raise ValueError("Return the bracelet before the breath test")
        res = self.breathalyser.measure(g.body.bac, self.rng)
        g.kiosk.breath_pct, g.kiosk.breath_ug, g.kiosk.breath_t = res.bac_pct, res.breath_ug, self.t
        if res.bac_pct < self.limit:
            g.collected_from = g.status.value
            msg = self._release(g)
            self._log(g, f"Morning breath {res.bac_pct:.3f}% — pass. {msg}; car collected.", "ok")
            return {"passed": True, "bac_pct": res.bac_pct, "breath_ug": res.breath_ug}
        g.failed_breaths += 1
        self._alert(g, "breath", "security", f"Failed morning breath test: {g.name}",
                    f"Breath {res.bac_pct:.3f}% (limit {self.limit:.3f}%). Keep {g.plate} held; "
                    "they can retest later.")
        self._log(g, f"Morning breath {res.bac_pct:.3f}% — over limit. Car stays held.", "bad")
        return {"passed": False, "bac_pct": res.bac_pct, "breath_ug": res.breath_ug,
                "retest_in_min": minutes_until_below(res.bac_pct, self.limit)}

    # -- car park camera (YOLO11) ----------------------------------------
    HELD = (Status.LOCKED, Status.VOIDED, Status.RIDE, Status.DRIVER, Status.OVERNIGHT)

    def camera_approach(self, gid: int, person_track: int) -> dict:
        """The car park camera saw someone at this guest's car (see haltkey/vision.py).

        Alerts security only when the car is being held, so the owner may be trying to
        drive after the system said no. Otherwise it is logged and nothing more.
        """
        g = self.get(gid)
        where = f"{g.plate}" + (f" (bay {g.parking_bay})" if g.parking_bay else "")
        if g.status == Status.RELEASED:
            raise ValueError("Car has already been released")
        if g.status in self.HELD:
            reason = g.why or g.status.value
            self._log(g, f"Car park camera: person #{person_track} at held car {where}.", "bad")
            self._alert(g, "camera", "security", f"Person at locked car: {g.name}",
                        f"Car park camera (YOLO11) sees someone at {where}. The car is held ({reason}). "
                        "Check it isn't the owner trying to drive, and offer the ride home.")
            return {"alert": True, "status": g.status.value}
        self._log(g, f"Car park camera: person #{person_track} at {where}. Car still in custody until checkout; no alert.")
        return {"alert": False, "status": g.status.value}

    # -- staff alerts ----------------------------------------------------
    def acknowledge_alert(self, aid: int, staff_id: str) -> None:
        a = self.alerts[aid]
        staff = next((s for s in config.STAFF if s["id"] == staff_id), None)
        if staff is None:
            raise ValueError("Unknown staff member")
        if staff["team"] not in ("all", a.team):
            raise ValueError(f"This alert is for the {a.team} team")
        if a.closed_at is not None:
            raise ValueError("Alert is already closed")
        if a.ack_by:
            raise ValueError(f"{a.ack_by} is already responding")
        a.ack_by, a.ack_at = staff["name"], self.t
        self._log(self.get(a.guest_id), f"{a.ack_by} is responding to the {a.team} alert.", "ok")

    def _alert(self, g: Guest, kind: str, team: str, title: str, msg: str) -> None:
        # A repeat of an alert nobody has claimed yet updates it instead of piling up.
        for a in self.alerts.values():
            if (a.guest_id, a.kind, a.team) == (g.id, kind, team) and not a.ack_by and a.closed_at is None:
                a.t, a.msg = self.t, msg
                return
        aid = len(self.alerts) + 1
        self.alerts[aid] = Alert(aid, self.t, g.id, kind, team, title, msg)

    def _alert_bar(self, g: Guest) -> None:
        """Tell the bar once per guest, whichever check locks or holds the car first."""
        if any(a.guest_id == g.id and a.team == "bar" for a in self.alerts.values()):
            return
        # The limit is about driving, so this is a heads-up, not an order to stop serving.
        self._alert(g, "checkin", "bar", f"Check in with {g.name}",
                    "Their car is locked, so they won't be driving. Fine to keep serving if they seem OK. "
                    "Offer water and ask how they're getting home.")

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
            "pickup_from": config.PICKUP_FROM_MIN,
            "limit": self.limit, "predictive": self.predictive,
            "forecast_model": self._model_info(),
            "drinks": {k: {"grams": v[0], "label": v[1]} for k, v in config.DRINKS.items()},
            "kpis": {
                "active": count(Status.MONITORING, Status.LOCKED, Status.VOIDED),
                "locked": count(Status.LOCKED), "tamper": count(Status.VOIDED),
                "safe_rides": count(Status.RIDE, Status.DRIVER, Status.OVERNIGHT),
                "released": count(Status.RELEASED),
                "nudges": sum(g.nudges_sent for g in gs),
                "early_rides": sum(1 for g in gs if g.nudge_ride and g.status == Status.RIDE),
            },
            "guests": [self._guest_json(g) for g in gs],
            "events": [e.__dict__ for e in self.events[-40:]][::-1],
            "alerts": [a.__dict__ for a in sorted(self.alerts.values(), key=lambda a: (a.t, a.id), reverse=True)],
            "staff": config.STAFF,
        }

    # -- end-of-night report ---------------------------------------------
    def _outcome(self, g: Guest) -> tuple[str, str]:
        """(kind, label) for how this guest's night ended, or is ending."""
        if g.status == Status.RELEASED and g.collected_from == "ride":
            return ("ride", "Ride home" + (" (booked from AI nudge)" if g.nudge_ride else "")
                    + "; car collected next morning")
        if g.status == Status.RELEASED and g.collected_from == "overnight":
            return ("overnight", "Car parked overnight; collected next morning")
        if g.status == Status.RELEASED:
            return ("driver", "Designated driver took the car") if g.released_to_driver else \
                ("sober", "Drove home after passing the breath test")
        return {
            Status.RIDE: ("ride", "Ride home" + (" (booked from AI nudge)" if g.nudge_ride else "")),
            Status.DRIVER: ("driver", "Waiting for designated driver"),
            Status.OVERNIGHT: ("overnight", "Car parked overnight"),
            Status.LOCKED: ("venue", "Still at venue, car locked"),
            Status.VOIDED: ("venue", "Still at venue, staff review"),
        }.get(g.status, ("venue", "Still at venue"))

    def report(self) -> dict:
        """End-of-night summary for the venue: what Haltkey did and how every guest got home."""
        gs = list(self.guests.values())
        alerts = list(self.alerts.values())
        answered = sorted(a.ack_at - a.t for a in alerts if a.ack_at is not None)
        leads = [g.locked_at - g.first_nudge_at for g in gs
                 if g.first_nudge_at is not None and g.locked_at is not None and g.locked_at >= g.first_nudge_at]
        outcomes = {g.id: self._outcome(g) for g in gs}
        journeys = {k: 0 for k in ("sober", "ride", "driver", "overnight", "venue")}
        for kind, _ in outcomes.values():
            journeys[kind] += 1
        released_over = sum(1 for g in gs if g.status == Status.RELEASED and not g.released_to_driver
                            and (g.kiosk.breath_pct is None or g.kiosk.breath_pct >= self.limit))

        def peak(g: Guest) -> Optional[float]:
            vals = [p.estimate for p in g.hist if p.estimate is not None]
            return round(max(vals), 4) if vals else None

        return {
            "venue": self.name, "t": self.t, "start_minute": config.START_MINUTE_OF_DAY, "limit": self.limit,
            "forecast_model": self._model_info(),
            "headline": {
                "guests": len(gs),
                "kept_off_road": sum(1 for g in gs if g.locked_at is not None or g.nudge_ride),
                "released_over_limit": released_over,
                "home_safe": journeys["sober"] + journeys["ride"] + journeys["overnight"]
                + sum(1 for g in gs if g.status == Status.RELEASED and g.released_to_driver),
                "still_here": journeys["venue"] + sum(1 for g in gs if g.status == Status.DRIVER),
            },
            "ai": {
                "nudges": sum(g.nudges_sent for g in gs),
                "guests_nudged": sum(1 for g in gs if g.first_nudge_at is not None),
                "nudge_rides": sum(1 for g in gs if g.nudge_ride),
                "avg_nudge_lead_min": round(sum(leads) / len(leads)) if leads else None,
                "predicted_locks": sum(1 for g in gs if g.lock_kind == "predicted"),
                "reading_locks": sum(1 for g in gs if g.lock_kind == "reading"),
            },
            "safety": {
                "locks": sum(1 for g in gs if g.locked_at is not None),
                "tamper": sum(1 for g in gs if g.lock_kind == "tamper"),
                "failed_breaths": sum(g.failed_breaths for g in gs),
                "camera_alerts": sum(1 for a in alerts if a.kind == "camera"),
                "alerts": len(alerts), "alerts_answered": len(answered),
                "median_response_min": answered[len(answered) // 2] if answered else None,
            },
            "journeys": journeys,
            "bracelets": {
                "returned_intact": sum(1 for g in gs if g.kiosk.returned and not g.kiosk.damaged),
                "damaged": sum(1 for g in gs if g.kiosk.damaged or g.bracelet.condition == "broken"),
                "still_worn": sum(1 for g in gs if not g.kiosk.returned),
            },
            "guests": [{
                "id": g.id, "name": g.name, "plate": g.plate,
                "drinks": sum(d.served for d in g.drinks), "peak_reading": peak(g),
                "nudged_at": g.first_nudge_at, "locked_at": g.locked_at, "lock_kind": g.lock_kind,
                "breath_pct": None if g.kiosk.breath_pct is None else round(g.kiosk.breath_pct, 4),
                "failed_breaths": g.failed_breaths,
                "outcome": outcomes[g.id][0], "outcome_label": outcomes[g.id][1],
            } for g in gs],
        }

    def history(self, gid: int) -> dict:
        g = self.get(gid)
        return {"id": g.id, "check_in": g.check_in, "t": self.t,
                "points": [[p.t, round(p.bac, 4), None if p.reading is None else round(p.reading, 4)]
                           for p in g.hist]}

    def _guest_json(self, g: Guest) -> dict:
        last = g.latest
        return {
            "id": g.id, "name": g.name, "plate": g.plate, "parking_bay": g.parking_bay,
            "access": g.access.kind, "access_label": g.access.label, "slot": g.access.slot,
            "status": g.status.value, "why": g.why, "check_in": g.check_in,
            "bracelet": g.bracelet.condition, "skin_contact": g.bracelet.skin_contact,
            "reading": None if g.bracelet.last_reading is None else round(g.bracelet.last_reading, 4),
            "reading_at": g.last_reading_at,
            "reading_paused": not g.bracelet.sensor_sensed and not g.kiosk.returned,
            "sensor_sensed": g.bracelet.sensor_sensed,
            "sweat_detected": g.bracelet.sweat_detected,
            "true_bac": None if not last else round(last.bac, 4),
            "slope": g.slope(self.t), "drinks_served": sum(d.served for d in g.drinks),
            "kiosk": g.kiosk.__dict__, "release_msg": g.access.release_message(),
            "released_at": g.released_at, "released_to_driver": g.released_to_driver,
            "collected_from": g.collected_from,
            "ride_eta": g.ride_eta,
            "driver_contacts": [c.__dict__.copy() for c in g.driver_contacts],
            "driver_request": None if g.driver_request is None else g.driver_request.__dict__.copy(),
            "risk": round(g.risk, 3), "forecast_pct": round(g.forecast_pct, 4),
            "nudge": g.nudge_active, "nudge_snooze_until": g.nudge_snooze_until,
            "nudge_ride": g.nudge_ride, "forecast_horizon_min": config.PREDICT_HORIZON_MIN,
            "retest_in_min": None if g.kiosk.breath_pct is None
            else minutes_until_below(g.kiosk.breath_pct, self.limit),
        }

    # -- internals -------------------------------------------------------
    def _model_info(self) -> dict:
        if self.model is None:
            return {"kind": "rule"}
        info = self.model.info
        return {"kind": "xgboost", "training_nights": info.get("training_nights"),
                "auc": info.get("xgboost", {}).get("auc")}

    def _tamper(self, g: Guest, kind: str) -> None:
        if kind == "remove":
            g.bracelet.remove()
            self._log(g, "Bracelet removed for a break. Readings paused; last reading retained. Vehicle stays in custody.")
        elif kind == "break":
            g.bracelet.break_clasp()
        else:
            raise ValueError("tamper kind must be remove or break")

    def _mark_locked(self, g: Guest, kind: str) -> None:
        if g.locked_at is None:
            g.locked_at, g.lock_kind = self.t, kind

    def _lock(self, g: Guest, why: str, msg: str, kind: str = "reading") -> None:
        g.status, g.why = Status.LOCKED, why
        self._mark_locked(g, kind)
        g.access.lock()
        self._log(g, msg, "bad")
        self._alert(g, "lock", "security", f"Car locked: {g.name}",
                    f"{why}. Hold {g.plate} and help them plan a way home.")
        self._alert_bar(g)

    def _release(self, g: Guest) -> str:
        g.status, g.released_at = Status.RELEASED, self.t
        for a in self.alerts.values():
            if a.guest_id == g.id and a.closed_at is None:
                a.closed_at = self.t
        g.parking_bay = None  # Demo: vehicle release includes departure from its bay.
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
