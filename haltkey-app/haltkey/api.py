"""FastAPI app: runs the simulation clock and exposes the venue over HTTP."""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .models import Status
from .seed import build_demo_venue, build_story_venue, build_morning_retest_venue

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
TICK_SECONDS = 0.25


class Sim:
    """Holds the venue plus clock speed; all access goes through `lock`."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.venue = build_demo_venue()
        self.speed = 60          # simulated minutes per real minute (60x = 1 sim min per second)
        self._carry = 0.0

    def tick(self, seconds: float) -> None:
        with self.lock:
            self._carry += self.speed * seconds / 60
            whole = int(self._carry)
            if whole:
                self._carry -= whole
                self.venue.advance(whole)


sim = Sim()


@asynccontextmanager
async def lifespan(_: FastAPI):
    async def clock() -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            sim.tick(TICK_SECONDS)

    task = asyncio.create_task(clock())
    yield
    task.cancel()


app = FastAPI(title="Haltkey venue API", version="0.1.0", lifespan=lifespan)


@app.exception_handler(ValueError)
async def bad_request(_: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(KeyError)
async def not_found(_: Request, exc: KeyError):
    return JSONResponse(status_code=404, content={"detail": f"Guest {exc.args[0]} not found"})


# -- request bodies ----------------------------------------------------------
class ClockIn(BaseModel):
    speed: Literal[0, 10, 60, 300]


class SkipIn(BaseModel):
    minutes: int = Field(30, ge=1, le=600)


class SettingsIn(BaseModel):
    limit: float | None = None
    predictive: bool | None = None


class CheckInIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    weight_kg: float = Field(70, ge=40, le=160)
    sex: Literal["male", "female"] = "male"
    access: Literal["locker", "digital", "gate"] = "locker"
    plate: str | None = Field(None, max_length=20, pattern=r"^[A-Z0-9]+(?:[ -][A-Z0-9]+)*$")

    @field_validator("plate", mode="before")
    @classmethod
    def normalize_plate(cls, value):
        if isinstance(value, str):
            return " ".join(value.upper().split()) or None
        return value


class DrinkIn(BaseModel):
    kind: Literal["beer", "wine", "shot", "cocktail"]


class TamperIn(BaseModel):
    kind: Literal["remove", "break"]


class SensorSignalIn(BaseModel):
    sensed: bool = Field(strict=True)


class CameraApproachIn(BaseModel):
    guest_id: int
    person_track: int = Field(ge=0)


class AlternativeIn(BaseModel):
    choice: Literal["ride", "driver", "overnight"]


class DriverContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    phone: str = Field(min_length=5, max_length=24)
    source: Literal["here", "contact"] = "contact"


class DriverRequestIn(BaseModel):
    contact_id: int = Field(ge=1)
    channel: Literal["call", "message"]


class DriverEventIn(BaseModel):
    action: Literal["accept", "decline", "no_response", "arrive", "verify", "cancel"]


class DriverBreathIn(BaseModel):
    driver_bac: float = Field(0.0, ge=0, le=0.5, allow_inf_nan=False)


class DemoAdvanceIn(BaseModel):
    guest_id: int
    until: Literal["nudge", "locked"]
    max_minutes: int = Field(240, ge=1, le=600)


class AlertAckIn(BaseModel):
    staff_id: str = Field(max_length=40)


# -- routes -------------------------------------------------------------------
@app.get("/api/state")
def state():
    with sim.lock:
        return {**sim.venue.snapshot(), "speed": sim.speed}


@app.get("/api/report")
def report():
    with sim.lock:
        return sim.venue.report()


@app.get("/api/guests/{gid}/history")
def history(gid: int):
    with sim.lock:
        return sim.venue.history(gid)


@app.post("/api/clock")
def set_speed(body: ClockIn):
    with sim.lock:
        sim.speed = body.speed
    return {"speed": sim.speed}


@app.post("/api/clock/skip")
def skip(body: SkipIn):
    with sim.lock:
        sim.venue.advance(body.minutes)
        return {"t": sim.venue.t}


@app.post("/api/clock/morning")
def skip_to_morning():
    """Jump to 07:00 the next morning, when held cars can be collected."""
    with sim.lock:
        sim.venue.skip_to_morning()
        return {"t": sim.venue.t}


@app.post("/api/reset")
def reset():
    with sim.lock:
        sim.reset()
    return {"ok": True}


# -- scripted demo (static/demo.js) --------------------------------------------
@app.post("/api/demo/start")
def demo_start():
    """Fresh venue with the story guest; clock paused so the presenter sets the pace."""
    with sim.lock:
        sim.reset()
        sim.venue, g = build_story_venue()
        sim.speed = 0
        return {"guest_id": g.id, "t": sim.venue.t}


@app.post("/api/demo/morning-retest")
def demo_morning_retest():
    """Reset the simulation to a 07:00 pickup that will fail its fresh breath test."""
    with sim.lock:
        sim.reset()
        sim.venue, g = build_morning_retest_venue()
        sim.speed = 0
        return {"guest_id": g.id, "t": sim.venue.t}


@app.post("/api/demo/advance")
def demo_advance(body: DemoAdvanceIn):
    """Advance minute by minute until the guest is nudged or locked (or max_minutes pass)."""
    with sim.lock:
        v = sim.venue
        g = v.get(body.guest_id)
        reached = lambda: g.nudge_active if body.until == "nudge" else g.status == Status.LOCKED
        start = v.t
        while not reached() and v.t - start < body.max_minutes:
            v.advance(1)
        return {"reached": reached(), "minutes": v.t - start, "t": v.t}


@app.post("/api/settings")
def settings(body: SettingsIn):
    with sim.lock:
        if body.limit is not None:
            sim.venue.set_limit(body.limit)
        if body.predictive is not None:
            sim.venue.predictive = body.predictive
        return {"limit": sim.venue.limit, "predictive": sim.venue.predictive}


@app.post("/api/guests", status_code=201)
def check_in(body: CheckInIn):
    with sim.lock:
        v = sim.venue
        g = v.check_in(body.name, body.weight_kg, body.sex, body.access, plate=body.plate, at=v.t + 1)
        v.advance(1)
        return {"id": g.id}


@app.post("/api/guests/{gid}/drinks")
def drink(gid: int, body: DrinkIn):
    with sim.lock:
        sim.venue.serve_drink(gid, body.kind)
    return {"ok": True}


@app.post("/api/guests/{gid}/tamper")
def tamper(gid: int, body: TamperIn):
    with sim.lock:
        sim.venue.tamper(gid, body.kind)
    return {"ok": True}


@app.post("/api/guests/{gid}/bracelet/signal")
def sensor_signal(gid: int, body: SensorSignalIn):
    with sim.lock:
        sim.venue.set_sensor_signal(gid, body.sensed)
    return {"ok": True}


@app.post("/api/guests/{gid}/bracelet/wear")
def wear_bracelet(gid: int):
    with sim.lock:
        sim.venue.wear_bracelet(gid)
    return {"ok": True}


@app.post("/api/guests/{gid}/kiosk/return")
def kiosk_return(gid: int):
    with sim.lock:
        sim.venue.return_bracelet(gid)
    return {"ok": True}


@app.post("/api/guests/{gid}/kiosk/breath")
def kiosk_breath(gid: int):
    with sim.lock:
        return sim.venue.breath_test(gid)


@app.post("/api/guests/{gid}/kiosk/morning")
def kiosk_morning(gid: int):
    with sim.lock:
        return sim.venue.morning_pickup(gid)


@app.post("/api/guests/{gid}/kiosk/driver-test")
def kiosk_driver(gid: int, body: DriverBreathIn | None = None):
    with sim.lock:
        return sim.venue.driver_breath_test(gid, 0.0 if body is None else body.driver_bac)


@app.post("/api/guests/{gid}/driver/contacts", status_code=201)
def add_driver_contact(gid: int, body: DriverContactIn):
    with sim.lock:
        return sim.venue.add_driver_contact(gid, body.name, body.phone, body.source).__dict__


@app.post("/api/guests/{gid}/driver/request")
def request_driver(gid: int, body: DriverRequestIn):
    with sim.lock:
        sim.venue.request_driver(gid, body.contact_id, body.channel)
    return {"ok": True}


@app.post("/api/guests/{gid}/driver/event")
def driver_event(gid: int, body: DriverEventIn):
    with sim.lock:
        sim.venue.driver_event(gid, body.action)
    return {"ok": True}


@app.post("/api/guests/{gid}/alternative")
def alternative(gid: int, body: AlternativeIn):
    with sim.lock:
        sim.venue.choose_alternative(gid, body.choice)
    return {"ok": True}


@app.post("/api/cctv/approach")
def cctv_approach(body: CameraApproachIn):
    with sim.lock:
        return sim.venue.camera_approach(body.guest_id, body.person_track)


@app.post("/api/guests/{gid}/nudge/snooze")
def snooze_nudge(gid: int):
    with sim.lock:
        sim.venue.snooze_nudge(gid)
    return {"ok": True}


@app.post("/api/guests/{gid}/ride/cancel")
def cancel_ride(gid: int):
    with sim.lock:
        sim.venue.cancel_ride(gid)
    return {"ok": True}


@app.post("/api/alerts/{aid}/ack")
def acknowledge_alert(aid: int, body: AlertAckIn):
    with sim.lock:
        if aid not in sim.venue.alerts:
            raise HTTPException(404, "Alert not found")
        sim.venue.acknowledge_alert(aid, body.staff_id)
    return {"ok": True}


if not STATIC_DIR.is_dir():
    raise RuntimeError(f"Missing static folder: {STATIC_DIR}")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
