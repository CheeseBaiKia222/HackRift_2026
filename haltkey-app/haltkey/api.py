"""FastAPI app: runs the simulation clock and exposes the venue over HTTP."""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .forecast import MODEL_PATH
from .physiology import Traits
from .seed import build_demo_venue, build_last_round_venue

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
TICK_SECONDS = 0.25


class Sim:
    """Holds the venue plus clock speed; all access goes through `lock`."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self, scenario: str = "evening") -> None:
        last_round = scenario == "last_round"
        self.venue = build_last_round_venue() if last_round else build_demo_venue()
        self.speed = 0 if last_round else 60          # simulated minutes per real minute (60x = 1 sim min per second)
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
    minutes: int = Field(30, ge=1, le=1440)


class ResetIn(BaseModel):
    scenario: Literal["evening", "last_round"] = "evening"


class SettingsIn(BaseModel):
    limit: float | None = None
    mode: Literal["ai", "trend", "reading"] | None = None


class CheckInIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    weight_kg: float = Field(70, ge=40, le=160)
    sex: Literal["male", "female"] = "male"
    access: Literal["locker", "digital", "gate"] = "locker"


class DrinkIn(BaseModel):
    kind: Literal["beer", "wine", "shot", "cocktail"]
    recorded: bool = True


class DriverIn(BaseModel):
    driver_bac: float = Field(0.0, ge=0, le=0.4)     # simulated: what the driver has in their blood


class TamperIn(BaseModel):
    kind: Literal["remove", "break"]


class AlternativeIn(BaseModel):
    choice: Literal["ride", "driver", "overnight"]


# -- routes -------------------------------------------------------------------
@app.get("/api/state")
def state():
    with sim.lock:
        return {**sim.venue.snapshot(), "speed": sim.speed}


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


@app.post("/api/reset")
def reset(body: ResetIn = ResetIn()):
    with sim.lock:
        sim.reset(body.scenario)
        return {"ok": True, "select": max(sim.venue.guests) if body.scenario == "last_round" else None}


@app.post("/api/settings")
def settings(body: SettingsIn):
    with sim.lock:
        if body.limit is not None:
            sim.venue.set_limit(body.limit)
        if body.mode is not None:
            sim.venue.set_mode(body.mode)
        return {"limit": sim.venue.limit, "mode": sim.venue.mode}


@app.get("/api/evaluation")
def evaluation():
    """Saved comparison of the old rules, the textbook formula and the AI."""
    return FileResponse(MODEL_PATH.with_name("evaluation.json"), media_type="application/json")


@app.post("/api/guests", status_code=201)
def check_in(body: CheckInIn):
    with sim.lock:
        v = sim.venue
        g = v.check_in(body.name, body.weight_kg, body.sex, body.access, at=v.t + 1,
                       traits=Traits.sample(v.rng))
        v.advance(1)
        return {"id": g.id}


@app.post("/api/guests/{gid}/drinks")
def drink(gid: int, body: DrinkIn):
    with sim.lock:
        sim.venue.serve_drink(gid, body.kind, body.recorded)
    return {"ok": True}


@app.post("/api/guests/{gid}/tamper")
def tamper(gid: int, body: TamperIn):
    with sim.lock:
        sim.venue.tamper(gid, body.kind)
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


@app.post("/api/guests/{gid}/kiosk/driver-test")
def kiosk_driver(gid: int, body: DriverIn = DriverIn()):
    with sim.lock:
        return sim.venue.driver_breath_test(gid, body.driver_bac)


@app.post("/api/guests/{gid}/alternative")
def alternative(gid: int, body: AlternativeIn):
    with sim.lock:
        sim.venue.choose_alternative(gid, body.choice)
    return {"ok": True}


if not STATIC_DIR.is_dir():
    raise RuntimeError(f"Missing static folder: {STATIC_DIR}")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
