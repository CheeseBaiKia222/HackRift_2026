from fastapi.testclient import TestClient

from haltkey.api import app, sim


def client():
    sim.reset()
    sim.speed = 0  # freeze the clock so tests are deterministic
    return TestClient(app)


def test_state_and_frontend():
    with client() as c:
        s = c.get("/api/state").json()
        assert s["venue"] == "Quayside Social" and len(s["guests"]) == 5
        assert "Haltkey" in c.get("/").text


def test_full_loop_over_http():
    with client() as c:
        gid = c.post("/api/guests", json={"name": "Ana", "weight_kg": 65, "sex": "female", "access": "digital"}).json()["id"]
        assert c.post(f"/api/guests/{gid}/drinks", json={"kind": "wine"}).status_code == 200
        c.post("/api/clock/skip", json={"minutes": 300})
        assert c.post(f"/api/guests/{gid}/kiosk/breath").status_code == 400   # bracelet not returned yet
        c.post(f"/api/guests/{gid}/kiosk/return")
        assert c.post(f"/api/guests/{gid}/kiosk/breath").json()["passed"]
        g = next(g for g in c.get("/api/state").json()["guests"] if g["id"] == gid)
        assert g["status"] == "released"


def test_validation_errors():
    with client() as c:
        assert c.post("/api/settings", json={"limit": 0.2}).status_code == 400
        assert c.post("/api/guests/999/drinks", json={"kind": "beer"}).status_code == 404
        assert c.post("/api/guests/1/drinks", json={"kind": "absinthe"}).status_code == 422
        assert c.post("/api/clock", json={"speed": 7}).status_code == 422


def test_sober_guest_can_choose_each_travel_option_over_http():
    for choice in ("ride", "driver", "overnight"):
        with client() as c:
            gid = c.post("/api/guests", json={"name":"Planning ahead"}).json()["id"]
            before = next(g for g in c.get("/api/state").json()["guests"] if g["id"] == gid)
            assert before["status"] == "monitoring" and not before["nudge"]
            assert c.post(f"/api/guests/{gid}/alternative", json={"choice":choice}).status_code == 200
            after = next(g for g in c.get("/api/state").json()["guests"] if g["id"] == gid)
            assert after["status"] == choice
            assert after["parking_bay"] == before["parking_bay"]
            assert after["released_at"] is None
