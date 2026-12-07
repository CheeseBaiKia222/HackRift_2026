import pytest

from haltkey import config
from haltkey.engine import Venue
from haltkey.models import Status
from haltkey.forecast import Observer, load_model
from haltkey.physiology import Body
from haltkey.seed import build_demo_venue, build_last_round_venue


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


def test_ai_locks_before_trend_rule_and_trend_before_reading():
    def lock_time(mode):
        v = Venue(seed=2)
        v.set_mode(mode)
        g = drinker(v, [(t, "beer") for t in range(1, 120, 15)])
        for _ in range(300):
            v.advance(1)
            if g.status == Status.LOCKED:
                return v.t
        return None
    assert lock_time("ai") < lock_time("trend") < lock_time("reading")


# -- tampering ----------------------------------------------------------------
@pytest.mark.parametrize("kind", ["remove", "break"])
def test_tamper_voids_session(kind):
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    v.tamper(g.id, kind)
    assert g.status == Status.VOIDED
    v.return_bracelet(g.id)
    assert g.kiosk.damaged


def test_scripted_tamper_in_demo():
    v = build_demo_venue(seed=1, prerun_minutes=100)
    jason = next(g for g in v.guests.values() if g.name == "Jason Ong")
    assert jason.status == Status.VOIDED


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
    assert v.driver_breath_test(g.id)["passed"]
    assert g.status == Status.RELEASED and g.released_to_driver


def test_alternatives_blocked_when_not_locked():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    with pytest.raises(ValueError):
        v.choose_alternative(g.id, "ride")


def test_limit_validation():
    v = Venue()
    v.set_limit(0.05)
    assert v.limit == 0.05
    with pytest.raises(ValueError):
        v.set_limit(0.2)
    with pytest.raises(ValueError):
        v.set_mode("magic")


def test_snapshot_shape():
    v = build_demo_venue(seed=1)
    s = v.snapshot()
    assert s["t"] == 70 and len(s["guests"]) == 5
    assert set(s["kpis"]) == {"active", "locked", "tamper", "safe_rides", "released"}
    h = v.history(s["guests"][0]["id"])
    assert len(h["points"]) == 70
    assert config.DEFAULT_LIMIT_PCT == s["limit"]


# -- AI forecast --------------------------------------------------------------
def last_round(mode):
    v = build_last_round_venue()
    v.set_mode(mode)
    g = v.get(max(v.guests))
    v.return_bracelet(g.id)
    return v, g, v.breath_test(g.id)


def test_ai_holds_guest_who_passes_breath_but_is_still_climbing():
    v, g, res = last_round("ai")
    assert res["bac_pct"] < v.limit and res["held"] and not res["passed"]
    assert g.status == Status.LOCKED and g.access.locked
    v.advance(30)
    assert g.body.bac > v.limit                 # the forecast was right
    v.choose_alternative(g.id, "ride")          # and the guest still has a way home


def test_breath_only_would_have_released_the_same_guest():
    v, g, res = last_round("reading")
    assert res["passed"] and g.status == Status.RELEASED
    v.advance(30)
    assert g.body.bac > v.limit


def test_retest_estimate_covers_alcohol_still_absorbing():
    v, g, res = last_round("ai")
    v.advance(res["retest_in_min"])
    assert g.body.bac < v.limit
    assert v.breath_test(g.id)["passed"]


def test_ai_never_overrides_a_failed_breath_test():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(30)
    v.return_bracelet(g.id)
    g.body.body_g = 0.10 * g.body.grams_per_pct     # nothing recorded, bracelet saw nothing
    assert not v.breath_test(g.id)["passed"]
    assert g.access.locked


def test_just_served_drinks_raise_the_risk():
    obs = Observer(70, "male")
    for _ in range(60):
        obs.step(0.0)
    risks = [load_model().forecast(obs, 0.08, 0.05).risk]
    for _ in range(3):
        obs.log_drink(15)
        risks.append(load_model().forecast(obs, 0.08, 0.05).risk)
    assert risks == sorted(risks) and risks[0] < 0.1 < 0.9 < risks[-1]


def test_unrecorded_drinks_are_hidden_from_the_venue():
    v = Venue(seed=1)
    g = drinker(v, [])
    v.advance(5)
    v.serve_drink(g.id, "beer", recorded=False)
    v.advance(30)
    assert g.body.bac > 0 and g.observer.shadow.bac == 0
    assert v.snapshot()["guests"][0]["drinks_served"] == 0


# -- overnight collection and designated driver -------------------------------
@pytest.mark.parametrize("choice", ["overnight", "ride"])
def test_car_can_be_collected_next_morning(choice):
    v = Venue(seed=1)
    g = drinker(v, [(t, "shot") for t in range(1, 60, 8)])
    v.advance(120)
    v.choose_alternative(g.id, choice)
    v.return_bracelet(g.id)
    with pytest.raises(ValueError, match="07:00"):
        v.breath_test(g.id)
    v.advance(g.collect_from - v.t)
    assert (config.START_MINUTE_OF_DAY + v.t) % 1440 == 7 * 60
    assert v.breath_test(g.id)["passed"]
    assert g.status == Status.RELEASED


def test_drinking_driver_is_refused_and_alternatives_reopen():
    v = Venue(seed=1)
    g = drinker(v, [(t, "shot") for t in range(1, 60, 6)])
    v.advance(120)
    v.choose_alternative(g.id, "driver")
    assert not v.driver_breath_test(g.id, driver_bac=0.04)["passed"]
    assert g.status == Status.LOCKED and g.access.locked
    v.choose_alternative(g.id, "ride")
