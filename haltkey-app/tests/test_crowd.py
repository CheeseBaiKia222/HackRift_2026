"""Club camera crowd counting (haltkey.crowd): pure helpers plus the shipped counts file."""
import json

from haltkey import crowd


def test_smooth_ignores_short_glitches():
    counts = [10, 10, 10, 30, 10, 10, 10, 0, 10, 10]
    assert crowd.smooth(counts, 5) == [10] * 10


def test_level_thresholds():
    assert crowd.level(29, 30) == "busy" and crowd.level(30, 30) == "over"
    assert crowd.level(22, 30) == "normal" and crowd.level(23, 30) == "busy"   # busy from 75%


def test_series_samples_every_half_second():
    s = crowd.series(list(range(48)), 24.0)
    assert s[0] == [0.0, 0] and s[1] == [0.5, 12] and len(s) == 4


def test_counts_file_matches_videos_and_settings():
    data = json.loads(crowd.OUT_COUNTS.read_text())
    assert "no face recognition" in data["identity"]
    assert set(data["cameras"]) == set(crowd.CAMERAS)
    for cid, cam in data["cameras"].items():
        assert cam["limit"] == crowd.CAMERAS[cid]["limit"]
        assert (crowd.STATIC / cam["video"]).exists()
        ts = [t for t, _ in cam["counts"]]
        assert ts == sorted(ts) and ts[-1] <= cam["duration_s"]
        assert cam["peak"] == max(n for _, n in cam["counts"])


def test_demo_footage_shows_each_level():
    cams = json.loads(crowd.OUT_COUNTS.read_text())["cameras"]
    levels = {crowd.level(n, c["limit"]) for c in cams.values() for _, n in c["counts"]}
    assert {"normal", "busy", "over"} <= levels
