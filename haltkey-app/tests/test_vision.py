import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from haltkey import api
from haltkey.engine import Venue
from haltkey.models import Status

CCTV = Path(__file__).resolve().parent.parent / "static" / "CCTV"


def venue_with_guest():
    v = Venue(seed=1, use_model=False)
    g = v.check_in("Cam Guest", 75, "male", "locker", plate="SCM 1 A", at=0)
    v.advance(2)
    return v, g


def camera_alerts(v, g):
    return [a for a in v.alerts.values() if a.kind == "camera" and a.guest_id == g.id]


def test_approach_at_held_car_alerts_security():
    v, g = venue_with_guest()
    v._lock(g, "Bracelet reading over limit", "Locked.")
    r = v.camera_approach(g.id, 94)
    assert r == {"alert": True, "status": "locked"}
    alerts = camera_alerts(v, g)
    assert len(alerts) == 1 and alerts[0].team == "security"
    assert g.plate in alerts[0].msg


def test_repeat_approach_updates_the_same_alert():
    v, g = venue_with_guest()
    v._lock(g, "x", "Locked.")
    v.camera_approach(g.id, 94)
    v.camera_approach(g.id, 150)
    assert len(camera_alerts(v, g)) == 1


def test_approach_while_monitoring_is_logged_only():
    v, g = venue_with_guest()
    r = v.camera_approach(g.id, 61)
    assert r == {"alert": False, "status": "monitoring"}
    assert not camera_alerts(v, g)
    assert any("Car park camera" in e.msg for e in v.events)


def test_ride_home_still_counts_as_held():
    v, g = venue_with_guest()
    v._lock(g, "x", "Locked.")
    v.choose_alternative(g.id, "ride")
    assert g.status == Status.RIDE
    assert v.camera_approach(g.id, 7)["alert"] is True


def test_released_car_is_rejected():
    v, g = venue_with_guest()
    v.return_bracelet(g.id)
    v.breath_test(g.id)
    assert g.status == Status.RELEASED
    with pytest.raises(ValueError):
        v.camera_approach(g.id, 1)


def test_events_file_matches_annotated_video():
    events_file = CCTV / "carpark_events.json"
    if not events_file.exists():
        pytest.skip("run python -m haltkey.vision to generate camera events")
    info = json.loads(events_file.read_text())
    assert (CCTV / info["video"]).exists()
    assert info["events"], "expected at least one approach event"
    times = [e["t"] for e in info["events"]]
    assert times == sorted(times) and 0 <= times[0] and times[-1] <= info["duration_s"]
    assert all(isinstance(e["person_track"], int) for e in info["events"])


def test_cctv_approach_endpoint():
    api.sim.reset()
    with TestClient(api.app) as c:
        gid = c.get("/api/state").json()["guests"][0]["id"]
        r = c.post("/api/cctv/approach", json={"guest_id": gid, "person_track": 3})
        assert r.status_code == 200 and "alert" in r.json()
        assert c.post("/api/cctv/approach", json={"guest_id": 999, "person_track": 3}).status_code == 404
