"""Manual plates and the existing random demo fallback use the same check-in flow."""
import re

import pytest
from fastapi.testclient import TestClient

from haltkey.api import app, sim


@pytest.fixture
def client():
    sim.reset()
    sim.speed = 0
    with TestClient(app) as c:
        yield c
    sim.reset()


@pytest.mark.parametrize("access", ["locker", "digital", "gate"])
def test_manual_plate_is_normalized_and_used_for_custody_and_report(client, access):
    r = client.post("/api/guests", json={"name":"Manual plate", "plate":"  smb   302 h  ", "access":access})
    assert r.status_code == 201
    gid = r.json()["id"]
    guest = next(g for g in client.get("/api/state").json()["guests"] if g["id"] == gid)
    assert guest["plate"] == "SMB 302 H"
    assert guest["parking_bay"]
    assert sim.venue.get(gid).access.plate == "SMB 302 H"
    assert sim.venue.get(gid).access.locked
    row = next(g for g in client.get("/api/report").json()["guests"] if g["id"] == gid)
    assert row["plate"] == "SMB 302 H"


@pytest.mark.parametrize("extra", [{}, {"plate":None}, {"plate":""}, {"plate":"   "}])
def test_omitted_or_blank_plate_keeps_random_demo_fallback(client, extra):
    r = client.post("/api/guests", json={"name":"Random plate", **extra})
    assert r.status_code == 201
    plate = sim.venue.get(r.json()["id"]).plate
    assert re.fullmatch(r"S[A-Z]K [0-9]{3,4} [A-Z]", plate)


@pytest.mark.parametrize("plate", ["<script>", "A"*21, "AB--123", "-123", 123])
def test_invalid_plate_rejected_without_creating_a_guest(client, plate):
    before = len(sim.venue.guests)
    assert client.post("/api/guests", json={"name":"Invalid plate", "plate":plate}).status_code == 422
    assert len(sim.venue.guests) == before


def test_hyphenated_plate_is_supported(client):
    r = client.post("/api/guests", json={"name":"Hyphenated", "plate":"ab-1234"})
    assert r.status_code == 201
    assert sim.venue.get(r.json()["id"]).plate == "AB-1234"
