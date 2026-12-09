import pytest
from fastapi.testclient import TestClient

from haltkey import api, config
from haltkey.engine import Venue
from haltkey.models import Status


def heavy_drinker(v: Venue):
    g = v.check_in("Test Guest", 75, "male", "locker", plate="SXX 1 A", at=0)
    for t in (1, 10, 20, 30, 40):
        v.schedule_drink(g.id, t, "cocktail")
    return g


def run_until(v: Venue, cond, limit=240):
    for _ in range(limit):
        v.advance(1)
        if cond():
            return v.t
    raise AssertionError("condition never met")


def test_nudge_fires_before_true_bac_passes_limit_and_before_lock():
    v = Venue(seed=1)
    g = heavy_drinker(v)
    nudged = run_until(v, lambda: g.nudge_active)
    assert g.status == Status.MONITORING
    assert g.latest.bac < v.limit
    assert g.risk >= config.NUDGE_RISK
    over = run_until(v, lambda: g.latest.bac >= v.limit)
    assert nudged < over
    assert any("AI nudge sent" in e.msg for e in v.events)


def test_light_drinker_is_not_nudged():
    v = Venue(seed=1)
    g = v.check_in("Light", 70, "female", "locker", plate="SXX 2 B", at=0)
    v.schedule_drink(g.id, 5, "wine")
    v.advance(180)
    assert g.nudges_sent == 0


def test_ride_from_nudge_before_lock():
    v = Venue(seed=1)
    g = heavy_drinker(v)
    run_until(v, lambda: g.nudge_active)
    v.choose_alternative(g.id, "ride")
    assert g.status == Status.RIDE and g.nudge_ride and not g.nudge_active
    assert v.snapshot()["kpis"]["early_rides"] == 1


def test_voluntary_ride_is_not_counted_as_an_ai_nudge():
    v = Venue(seed=1)
    g = v.check_in("Sober", 70, "male", "locker", plate="SXX 3 C", at=0)
    v.advance(5)
    assert not g.nudge_active
    v.choose_alternative(g.id, "ride")
    assert g.status == Status.RIDE and not g.nudge_ride
    assert v.snapshot()["kpis"]["early_rides"] == 0
    assert g.access.locked
    v.cancel_ride(g.id)
    assert g.status == Status.MONITORING and g.access.locked


def test_snooze_hides_nudge_then_it_returns():
    v = Venue(seed=1)
    g = heavy_drinker(v)
    run_until(v, lambda: g.nudge_active)
    v.snooze_nudge(g.id)
    assert not g.nudge_active
    v.advance(config.NUDGE_SNOOZE_MIN - 1)
    assert not g.nudge_active
    v.advance(2)
    assert g.nudge_active or g.status != Status.MONITORING


def test_snooze_without_nudge_is_rejected():
    v = Venue(seed=1)
    g = v.check_in("Sober", 70, "male", "locker", plate="SXX 4 D", at=0)
    v.advance(5)
    with pytest.raises(ValueError):
        v.snooze_nudge(g.id)


def test_nudge_api_fields_and_snooze_endpoint():
    api.sim.reset()
    with TestClient(api.app) as c:
        state = c.get("/api/state").json()
        g = state["guests"][0]
        for key in ("risk", "forecast_pct", "nudge", "forecast_horizon_min"):
            assert key in g
        assert "nudges" in state["kpis"]
        r = c.post(f"/api/guests/{g['id']}/nudge/snooze")
        assert r.status_code == (200 if g["nudge"] else 400)
