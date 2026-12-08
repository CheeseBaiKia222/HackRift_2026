import pytest

from haltkey import ml
from haltkey.engine import Venue

model = ml.load_model()
needs_model = pytest.mark.skipif(model is None, reason="xgboost or trained model not available")


def guest(v: Venue, drinks, weight=75, sex="male"):
    g = v.check_in("Test", weight, sex, "locker", plate="SXX 9 Z", at=0)
    for t, kind in drinks:
        v.schedule_drink(g.id, t, kind)
    return g


def test_features_match_names():
    v = Venue(seed=1, use_model=False)
    g = guest(v, [(1, "beer")])
    v.advance(10)
    row = ml.guest_features(g, v.t, v.limit)
    assert len(row) == len(ml.FEATURES)
    assert row[ml.FEATURES.index("grams_served")] == 13
    assert row[ml.FEATURES.index("limit_pct")] == v.limit


def test_features_never_include_true_bac():
    v = Venue(seed=1, use_model=False)
    g = guest(v, [(1, "cocktail"), (2, "cocktail")])
    v.advance(15)
    row = ml.guest_features(g, v.t, v.limit)
    assert g.latest.bac > 0.03
    assert round(g.latest.bac, 6) not in {round(x, 6) for x in row}


def test_rule_fallback_without_model():
    v = Venue(seed=1, use_model=False)
    assert v.snapshot()["forecast_model"] == {"kind": "rule"}
    g = guest(v, [(1, "cocktail")] * 4)
    v.advance(30)
    assert g.risk > 0.5


@needs_model
def test_model_loads_and_is_used():
    v = Venue(seed=1)
    info = v.snapshot()["forecast_model"]
    assert info["kind"] == "xgboost"
    assert info["training_nights"] > 0 and info["auc"] > 0.9


@needs_model
def test_model_separates_heavy_from_light_drinkers():
    v = Venue(seed=1)
    heavy = guest(v, [(1, "cocktail"), (8, "cocktail"), (15, "cocktail"), (22, "cocktail")], weight=65)
    light = v.check_in("Light", 80, "male", "locker", plate="SXX 8 Y", at=0)
    v.schedule_drink(light.id, 1, "beer")
    v.advance(30)
    assert heavy.risk > 0.8
    assert light.risk < 0.2
    assert 0 <= heavy.forecast_pct < 0.5


@needs_model
def test_model_warns_before_true_bac_passes_limit():
    v = Venue(seed=1)
    g = guest(v, [(t, "cocktail") for t in (1, 10, 20, 30, 40)])
    nudged = over = None
    for _ in range(180):
        v.advance(1)
        if nudged is None and g.nudges_sent:
            nudged = v.t
        if over is None and g.latest.bac >= v.limit:
            over = v.t
    assert nudged is not None and over is not None and nudged < over
