import pytest
from fastapi.testclient import TestClient

from haltkey.api import app, sim
from haltkey.engine import Venue
from haltkey.models import Status


def venue():
    v = Venue(seed=1)
    g = v.check_in("Patron", 70, "male", "locker")
    v.advance(1)
    return v, g


def alerts(v, **want):
    return [a for a in v.alerts.values() if all(getattr(a, k) == x for k, x in want.items())]


def lock_by_drinking(v, g):
    for _ in range(8):
        v.serve_drink(g.id, "shot")
    v.advance(120)
    assert g.status == Status.LOCKED


def test_lock_alerts_security_and_bar_once():
    v, g = venue()
    assert not v.alerts
    lock_by_drinking(v, g)
    v.advance(60)
    assert len(v.alerts) == 2
    assert alerts(v, kind="lock", team="security")[0].title == "Car locked: Patron"
    assert alerts(v, kind="checkin", team="bar")[0].title == "Check in with Patron"


def test_broken_bracelet_alerts_security_but_a_break_does_not():
    v, g = venue()
    v.tamper(g.id, "remove")
    v.advance(5)
    assert not v.alerts
    v.wear_bracelet(g.id)
    v.tamper(g.id, "break")
    v.advance(5)
    assert [(a.kind, a.team) for a in v.alerts.values()] == [("tamper", "security")]


def test_failed_breath_test_updates_unclaimed_alert():
    v, g = venue()
    v.return_bracelet(g.id)
    g.body.body_g = 0.15 * g.body.grams_per_pct
    v.breath_test(g.id)
    assert {(a.kind, a.team) for a in v.alerts.values()} == {("breath", "security"), ("checkin", "bar")}
    v.advance(10)
    v.breath_test(g.id)
    (a,) = alerts(v, kind="breath")
    assert a.t == v.t
    v.acknowledge_alert(a.id, "aisha")
    v.breath_test(g.id)     # a claimed alert is kept; the new failure raises another
    assert len(alerts(v, kind="breath")) == 2


def test_failed_breath_test_after_broken_bracelet_tells_bar_once():
    v, g = venue()
    v.tamper(g.id, "break")
    v.return_bracelet(g.id)
    g.body.body_g = 0.15 * g.body.grams_per_pct
    assert not alerts(v, team="bar")
    v.breath_test(g.id)
    (bar,) = alerts(v, team="bar")
    v.acknowledge_alert(bar.id, "chloe")
    v.breath_test(g.id)
    assert alerts(v, team="bar") == [bar]


def test_failed_breath_test_after_lock_does_not_tell_bar_again():
    v, g = venue()
    lock_by_drinking(v, g)
    (bar,) = alerts(v, team="bar")
    v.acknowledge_alert(bar.id, "chloe")
    v.return_bracelet(g.id)
    assert not v.breath_test(g.id)["passed"]
    assert alerts(v, team="bar") == [bar]


def test_failed_driver_test_alerts_security():
    v, g = venue()
    lock_by_drinking(v, g)
    v.choose_alternative(g.id, "driver")
    v.request_driver(g.id, 1, "call")
    for action in ("accept", "arrive", "verify"):
        v.driver_event(g.id, action)
    v.return_bracelet(g.id)
    v.driver_breath_test(g.id, driver_bac=0.12)
    assert alerts(v, kind="driver", team="security")


def test_acknowledge_rules():
    v, g = venue()
    lock_by_drinking(v, g)
    (lock,), (bar,) = alerts(v, team="security"), alerts(v, team="bar")
    with pytest.raises(ValueError, match="security team"):
        v.acknowledge_alert(lock.id, "chloe")
    with pytest.raises(ValueError, match="Unknown staff"):
        v.acknowledge_alert(lock.id, "nobody")
    v.acknowledge_alert(lock.id, "aisha")
    assert (lock.ack_by, lock.ack_at) == ("Aisha", v.t)
    with pytest.raises(ValueError, match="Aisha is already responding"):
        v.acknowledge_alert(lock.id, "ben")
    v.acknowledge_alert(bar.id, "manager")
    assert bar.ack_by == "Duty manager"


def test_release_closes_only_that_guests_alerts():
    v, g = venue()
    other = v.check_in("Other", 70, "male", "digital")
    lock_by_drinking(v, g)
    v.tamper(other.id, "break")
    v.return_bracelet(g.id)
    g.body.stomach_g = g.body.body_g = 0.0
    assert v.breath_test(g.id)["passed"]
    assert all(a.closed_at == v.t for a in alerts(v, guest_id=g.id))
    assert all(a.closed_at is None for a in alerts(v, guest_id=other.id))
    with pytest.raises(ValueError, match="already closed"):
        v.acknowledge_alert(alerts(v, guest_id=g.id)[0].id, "manager")


def test_alerts_over_http():
    sim.reset()
    sim.speed = 0
    with TestClient(app) as c:
        gid = c.post("/api/guests", json={"name": "Ana"}).json()["id"]
        c.post(f"/api/guests/{gid}/tamper", json={"kind": "break"})
        s = c.get("/api/state").json()
        assert {p["team"] for p in s["staff"]} == {"all", "security", "bar"}
        a = next(a for a in s["alerts"] if a["guest_id"] == gid)
        assert c.post(f"/api/alerts/{a['id']}/ack", json={"staff_id": "ben"}).status_code == 200
        assert c.post(f"/api/alerts/{a['id']}/ack", json={"staff_id": "ben"}).status_code == 400
        assert c.post("/api/alerts/999/ack", json={"staff_id": "ben"}).status_code == 404
        a = next(a for a in c.get("/api/state").json()["alerts"] if a["guest_id"] == gid)
        assert a["ack_by"] == "Ben"
