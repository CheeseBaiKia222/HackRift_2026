"""The scripted on-stage demo (static/demo.js) runs the same story every time."""
from fastapi.testclient import TestClient

from haltkey.api import app, sim


def run_story(c):
    r = c.post("/api/demo/start").json()
    gid, G = r["guest_id"], f"/api/guests/{r['guest_id']}"
    s = c.get("/api/state").json()
    assert s["speed"] == 0                                       # presenter controls the pace
    assert all(g["status"] == "monitoring" for g in s["guests"] if g["id"] == gid)

    for kind in ("beer", "cocktail"):
        c.post(G + "/drinks", json={"kind": kind})
        c.post("/api/clock/skip", json={"minutes": 15})
    c.post(G + "/drinks", json={"kind": "cocktail"})
    nudge = c.post("/api/demo/advance", json={"guest_id": gid, "until": "nudge", "max_minutes": 60}).json()
    g = next(x for x in c.get("/api/state").json()["guests"] if x["id"] == gid)
    assert nudge["reached"] and g["nudge"] and g["status"] == "monitoring"
    assert g["reading"] is None or g["reading"] < 0.02           # AI warns while the bracelet still reads ~0

    assert c.post(G + "/nudge/snooze").status_code == 200
    c.post(G + "/drinks", json={"kind": "shot"})
    lock = c.post("/api/demo/advance", json={"guest_id": gid, "until": "locked", "max_minutes": 120}).json()
    assert lock["reached"]

    cam = c.post("/api/cctv/approach", json={"guest_id": gid, "person_track": 61}).json()
    assert cam["alert"]

    c.post(G + "/kiosk/return")
    breath = c.post(G + "/kiosk/breath").json()
    assert not breath["passed"]
    assert c.post(G + "/alternative", json={"choice": "ride"}).status_code == 200
    s = c.get("/api/state").json()
    assert next(x for x in s["guests"] if x["id"] == gid)["status"] == "ride"

    # Next morning: the story guest is sober and collects his car.
    c.post("/api/clock/morning")
    assert c.post(G + "/kiosk/morning").json()["passed"]
    s = c.get("/api/state").json()
    assert next(x for x in s["guests"] if x["id"] == gid)["status"] == "released"
    return s


def test_story_runs_end_to_end_repeatably():
    with TestClient(app) as c:
        for _ in range(3):
            s = run_story(c)
            kinds = {(a["kind"], a["team"]) for a in s["alerts"] if a["guest_id"] == max(g["id"] for g in s["guests"])}
            assert {("lock", "security"), ("camera", "security"), ("breath", "security")} <= kinds
    sim.reset()


def test_story_has_no_background_tamper_alerts():
    with TestClient(app) as c:
        run_story(c)
        assert not [a for a in c.get("/api/state").json()["alerts"] if a["kind"] == "tamper"]
    sim.reset()


def test_advance_stops_at_max_minutes():
    with TestClient(app) as c:
        gid = c.post("/api/demo/start").json()["guest_id"]
        r = c.post("/api/demo/advance", json={"guest_id": gid, "until": "locked", "max_minutes": 10}).json()
        assert r == {"reached": False, "minutes": 10, "t": r["t"]}
        assert c.post("/api/demo/advance", json={"guest_id": 999, "until": "nudge"}).status_code == 404
    sim.reset()
