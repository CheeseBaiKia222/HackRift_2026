"""Next-morning pickup: cars held after a ride home or overnight parking can be collected
from 07:00 with a sober breath test."""
import pytest
from fastapi.testclient import TestClient

from haltkey import config
from haltkey.api import app, sim
from haltkey.engine import Venue, clock_label
from haltkey.models import Status


def held_guest(choice: str, return_bracelet: bool = True):
    """A guest who failed the kiosk breath test and chose a ride home or overnight parking."""
    v = Venue(seed=3, use_model=False)
    g = v.check_in("Test Guest", 75, "male", "locker", plate="SXX 1 A", at=0)
    for t in range(5, 85, 10):                        # 8 shots: about 0.12% by 22:00
        v.schedule_drink(g.id, t, "shot")
    v.advance(120)
    v.return_bracelet(g.id)
    assert not v.breath_test(g.id)["passed"]
    v.choose_alternative(g.id, choice)
    if not return_bracelet:
        g.kiosk.returned = g.bracelet.returned = False
    return v, g


def test_pickup_time_is_seven_am():
    assert clock_label(config.PICKUP_FROM_MIN) == "07:00"


@pytest.mark.parametrize("choice", ["ride", "overnight"])
def test_sober_morning_test_releases_held_car(choice):
    v, g = held_guest(choice)
    v.skip_to_morning()
    assert v.t == config.PICKUP_FROM_MIN
    r = v.morning_pickup(g.id)
    assert r["passed"] and r["bac_pct"] < v.limit
    assert g.status == Status.RELEASED and g.collected_from == choice
    assert g.parking_bay is None
    assert all(a.closed_at is not None for a in v.alerts.values() if a.guest_id == g.id)
    row = next(x for x in v.report()["guests"] if x["id"] == g.id)
    assert row["outcome"] == choice and "collected next morning" in row["outcome_label"]
    assert v.report()["headline"]["released_over_limit"] == 0


def test_collection_closed_before_seven():
    v, g = held_guest("overnight")
    with pytest.raises(ValueError, match="opens at 07:00"):
        v.morning_pickup(g.id)
    assert g.status == Status.OVERNIGHT


def test_bracelet_must_be_returned_first():
    v, g = held_guest("ride", return_bracelet=False)
    v.skip_to_morning()
    with pytest.raises(ValueError, match="Return the bracelet"):
        v.morning_pickup(g.id)
    v.return_bracelet(g.id)
    assert v.morning_pickup(g.id)["passed"]


def test_failed_morning_test_keeps_car_held():
    v, g = held_guest("overnight")
    v.skip_to_morning()
    g.body.body_g = 0.12 * g.body.grams_per_pct      # still drinking at home: 0.12% at 07:00
    r = v.morning_pickup(g.id)
    assert not r["passed"] and r["retest_in_min"] > 0
    assert g.status == Status.OVERNIGHT and g.collected_from is None
    assert any(a.guest_id == g.id and a.kind == "breath" and a.closed_at is None for a in v.alerts.values())


def test_only_held_cars_use_morning_pickup():
    v = Venue(seed=1, use_model=False)
    g = v.check_in("Sober Guest", 70, "female", "digital", plate="SXX 2 B", at=0)
    v.skip_to_morning()
    with pytest.raises(ValueError, match="only for cars held"):
        v.morning_pickup(g.id)


def test_skip_to_morning_only_once():
    v = Venue(seed=1, use_model=False)
    v.skip_to_morning()
    with pytest.raises(ValueError, match="already past"):
        v.skip_to_morning()


def test_morning_pickup_over_http():
    with TestClient(app) as c:
        gid = c.post("/api/demo/start").json()["guest_id"]
        G = f"/api/guests/{gid}"
        for kind in ("shot", "shot", "shot", "cocktail", "cocktail"):
            c.post(G + "/drinks", json={"kind": kind})
        assert c.post("/api/demo/advance", json={"guest_id": gid, "until": "locked"}).json()["reached"]
        c.post(G + "/kiosk/return")
        c.post(G + "/alternative", json={"choice": "ride"})
        assert c.post(G + "/kiosk/morning").status_code == 400          # before 07:00
        assert c.post("/api/clock/morning").json()["t"] == config.PICKUP_FROM_MIN
        assert c.post("/api/clock/morning").status_code == 400          # already morning
        assert c.post(G + "/kiosk/morning").json()["passed"]
        s = c.get("/api/state").json()
        g = next(x for x in s["guests"] if x["id"] == gid)
        assert s["pickup_from"] == config.PICKUP_FROM_MIN
        assert g["status"] == "released" and g["collected_from"] == "ride"
    sim.reset()


@pytest.mark.parametrize("choice", ["ride", "overnight"])
def test_previous_passing_result_does_not_release_an_intoxicated_collector(choice):
    v, g = held_guest(choice)
    bay = g.parking_bay
    v.skip_to_morning()
    g.kiosk.breath_pct, g.kiosk.breath_t = 0.0, 120  # A previous result, not this pickup.
    g.body.body_g = 0.12 * g.body.grams_per_pct
    result = v.morning_pickup(g.id)
    assert not result["passed"] and g.kiosk.breath_t == config.PICKUP_FROM_MIN
    assert g.status.value == choice and g.access.locked and g.parking_bay == bay
    v.advance(360)
    assert v.morning_pickup(g.id)["passed"]
    assert not g.access.locked and g.parking_bay is None
    assert g.collected_from == choice
    assert all(a.closed_at is not None for a in v.alerts.values())
    assert v.report()["guests"][0]["outcome"] == choice


def test_failed_pickup_demo_can_be_replayed_and_completed_over_http():
    try:
        with TestClient(app) as c:
            for _ in range(2):
                result = c.post("/api/demo/morning-retest")
                assert result.status_code == 200
                gid = result.json()["guest_id"]
                state = c.get("/api/state").json()
                assert state["speed"] == 0 and state["t"] == config.PICKUP_FROM_MIN
                assert len(state["guests"]) == 1
                guest = state["guests"][0]
                bay = guest["parking_bay"]
                assert guest["kiosk"]["returned"]
                assert guest["kiosk"]["breath_t"] < config.PICKUP_FROM_MIN
                pickup = f"/api/guests/{gid}/kiosk/morning"
                failure = c.post(pickup).json()
                assert not failure["passed"]
                guest = c.get("/api/state").json()["guests"][0]
                assert guest["parking_bay"] == bay and guest["status"] == "overnight"
                minutes = min(600, max(30, failure["retest_in_min"] + 30))
                assert c.post("/api/clock/skip", json={"minutes":minutes}).status_code == 200
                assert c.post(pickup).json()["passed"]
                guest = c.get("/api/state").json()["guests"][0]
                assert guest["parking_bay"] is None and guest["collected_from"] == "overnight"
    finally:
        sim.reset()
