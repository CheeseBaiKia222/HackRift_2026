"""End-of-night venue report (Venue.report, GET /api/report)."""
from fastapi.testclient import TestClient

from haltkey.api import app, sim
from haltkey.engine import Venue
from haltkey.models import Status


def venue():
    return Venue(seed=1, use_model=False)


def test_empty_night():
    r = venue().report()
    assert r["headline"] == {"guests": 0, "kept_off_road": 0, "released_over_limit": 0, "home_safe": 0, "still_here": 0}
    assert r["ai"]["avg_nudge_lead_min"] is None and r["safety"]["median_response_min"] is None


def test_sober_guest_drives_home():
    v = venue()
    g = v.check_in("Ana", 65, "female", "digital")
    v.serve_drink(g.id, "wine"); v.advance(300)
    v.return_bracelet(g.id); assert v.breath_test(g.id)["passed"]
    r = v.report()
    assert r["journeys"]["sober"] == 1 and r["headline"]["home_safe"] == 1
    assert r["bracelets"]["returned_intact"] == 1
    row = r["guests"][0]
    assert row["outcome"] == "sober" and row["drinks"] == 1 and row["breath_pct"] < r["limit"]


def test_locked_guest_who_fails_breath_and_takes_ride():
    v = venue()
    g = v.check_in("Max", 75, "male", "locker")
    for _ in range(6):
        v.serve_drink(g.id, "cocktail")
    for _ in range(240):
        v.advance(1)
        if g.status == Status.LOCKED:
            break
    assert g.locked_at is not None and g.lock_kind in ("predicted", "reading")
    v.return_bracelet(g.id)
    assert not v.breath_test(g.id)["passed"]
    v.choose_alternative(g.id, "ride")
    r = v.report()
    assert r["headline"]["kept_off_road"] == 1 and r["headline"]["released_over_limit"] == 0
    assert r["safety"]["locks"] == 1 and r["safety"]["failed_breaths"] == 1
    assert r["journeys"]["ride"] == 1 and r["guests"][0]["outcome_label"] == "Ride home"
    assert r["guests"][0]["peak_reading"] > 0.03


def test_breath_fail_while_monitoring_counts_as_breath_lock():
    v = venue()
    v.predictive = False
    g = v.check_in("Kai", 70, "male", "gate")
    for _ in range(6):
        v.serve_drink(g.id, "shot")
    v.advance(40)                       # true BAC high, bracelet still lagging behind
    assert g.status == Status.MONITORING
    v.return_bracelet(g.id)
    assert not v.breath_test(g.id)["passed"]
    assert g.lock_kind == "breath" and v.report()["safety"]["locks"] == 1


def test_tamper_and_staff_response():
    v = venue()
    g = v.check_in("Lee", 70, "male", "locker")
    v.advance(5)
    v.tamper(g.id, "break")
    v.advance(3)
    aid = next(a.id for a in v.alerts.values() if a.kind == "tamper")
    v.acknowledge_alert(aid, "aisha")
    r = v.report()
    assert r["safety"]["tamper"] == 1 and r["guests"][0]["lock_kind"] == "tamper"
    assert r["safety"]["alerts_answered"] == 1 and r["safety"]["median_response_min"] == 3
    assert r["journeys"]["venue"] == 1 and r["bracelets"]["damaged"] == 1


def test_nudge_lead_and_report_endpoint():
    with TestClient(app) as c:
        gid = c.post("/api/demo/start").json()["guest_id"]
        G = f"/api/guests/{gid}"
        for kind in ("beer", "cocktail", "cocktail"):
            c.post(G + "/drinks", json={"kind": kind})
            c.post("/api/clock/skip", json={"minutes": 15})
        c.post("/api/demo/advance", json={"guest_id": gid, "until": "locked", "max_minutes": 180})
        r = c.get("/api/report").json()
        row = next(x for x in r["guests"] if x["id"] == gid)
        assert row["nudged_at"] < row["locked_at"]
        assert r["ai"]["avg_nudge_lead_min"] > 0 and r["headline"]["guests"] == 6
    sim.reset()
