import pytest

from haltkey import config
from haltkey.engine import Venue
from haltkey.models import Status
from haltkey.physiology import Body, minutes_until_below
from haltkey.seed import build_demo_venue


def drinker(v: Venue, drinks, weight=75, sex="male", access="locker"):
    g = v.check_in("Test Guest", weight, sex, access, plate="SXX 1 A", at=0)
    for t, kind in drinks:
        v.schedule_drink(g.id, t, kind)
    return g


# -- physiology ---------------------------------------------------------------
def test_body_absorbs_then_eliminates():
    b = Body(70, 0.68)
    b.ingest(20)
    peak = max(b.tick() for _ in range(90))
    assert 0.025 < peak < 0.042          # 20 g / (0.68*70*10) = 0.042 before elimination
    for _ in range(600):
        b.tick()
    assert b.bac == 0


def test_minutes_until_below():
    assert minutes_until_below(0.05, 0.08) == 0
    assert minutes_until_below(0.11, 0.08) == pytest.approx(128, abs=1)


# -- bracelet lag -------------------------------------------------------------
def test_bracelet_lags_true_bac_while_rising():
    v = Venue(seed=1)
    g = drinker(v, [(1, "shot"), (5, "shot"), (10, "shot")])
    v.advance(30)
    assert g.latest.bac > 0.03
    assert g.latest.reading < g.latest.bac / 2


# -- lock rules ---------------------------------------------------------------
def test_heavy_drinking_locks_car():
    v = Venue(seed=1)
    g = drinker(v, [(t, "shot") for t in range(1, 80, 8)])
    v.advance(180)
    assert g.status == Status.LOCKED
    assert g.access.locked


def test_light_drinking_stays_available():
    v = Venue(seed=1)
    g = drinker(v, [(1, "wine")], weight=60, sex="female")
    v.advance(180)
    assert g.status == Status.MONITORING


def test_predictive_lock_fires_earlier_than_reading_lock():
    def lock_time(predictive):
        v = Venue(seed=2)
        v.predictive = predictive
        g = drinker(v, [(t, "beer") for t in range(1, 120, 15)])
        for _ in range(300):
            v.advance(1)
            if g.status == Status.LOCKED:
                return v.t
        return None
    with_pred, without = lock_time(True), lock_time(False)
    assert with_pred is not None and without is not None
    assert with_pred < without


# -- tampering ----------------------------------------------------------------
def test_broken_clasp_voids_session():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    v.tamper(g.id, "break")
    assert g.status == Status.VOIDED
    v.return_bracelet(g.id)
    assert g.kiosk.damaged


def test_scripted_tamper_in_demo():
    v = build_demo_venue(seed=1, prerun_minutes=100)
    jason = next(g for g in v.guests.values() if g.name == "Jason Ong")
    assert not jason.bracelet.skin_contact
    assert jason.status != Status.VOIDED
    assert v._guest_json(jason)["reading_paused"]


# -- kiosk --------------------------------------------------------------------
def test_breath_requires_bracelet_return():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    with pytest.raises(ValueError):
        v.breath_test(g.id)


def test_sober_guest_released():
    v = Venue(seed=1)
    g = drinker(v, [(1, "wine")], access="gate")
    v.advance(240)
    v.return_bracelet(g.id)
    res = v.breath_test(g.id)
    assert res["passed"]
    assert g.status == Status.RELEASED
    assert not g.access.locked


def test_drunk_guest_fails_breath_and_gets_alternatives():
    v = Venue(seed=1)
    g = drinker(v, [(t, "shot") for t in range(1, 60, 6)])
    v.advance(70)
    v.return_bracelet(g.id)
    res = v.breath_test(g.id)
    assert not res["passed"] and res["retest_in_min"] > 0
    assert g.status == Status.LOCKED
    v.choose_alternative(g.id, "driver")
    v.request_driver(g.id, 1, "message")
    for action in ("accept", "arrive", "verify"):
        v.driver_event(g.id, action)
    assert v.driver_breath_test(g.id)["passed"]
    assert g.status == Status.RELEASED and g.released_to_driver


@pytest.mark.parametrize("choice", ["ride", "driver", "overnight"])
def test_travel_options_available_before_limit(choice):
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    bay = g.parking_bay
    assert g.status == Status.MONITORING and not g.nudge_active
    v.choose_alternative(g.id, choice)
    assert g.status.value == choice
    assert g.access.locked and g.parking_bay == bay
    assert not g.released_to_driver


def test_travel_options_blocked_after_release():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    v.return_bracelet(g.id)
    assert v.breath_test(g.id)["passed"]
    for choice in ("ride", "driver", "overnight"):
        with pytest.raises(ValueError):
            v.choose_alternative(g.id, choice)
    assert g.status == Status.RELEASED and not g.access.locked


def test_limit_validation():
    v = Venue()
    v.set_limit(0.05)
    assert v.limit == 0.05
    with pytest.raises(ValueError):
        v.set_limit(0.2)


def test_snapshot_shape():
    v = build_demo_venue(seed=1)
    s = v.snapshot()
    assert s["t"] == 70 and len(s["guests"]) == 5
    assert set(s["kpis"]) == {"active", "locked", "tamper", "safe_rides", "released", "nudges", "early_rides"}
    h = v.history(s["guests"][0]["id"])
    assert len(h["points"]) == 70
    assert config.DEFAULT_LIMIT_PCT == s["limit"]
