"""Compare release and lock decisions on simulated people the model never saw.

    python -m training.evaluate

Runs the real venue engine and writes haltkey/model_data/evaluation.json for the app.
"""

from __future__ import annotations

import argparse
import json
import random
from statistics import median

from haltkey import config
from haltkey.engine import Venue
from haltkey.forecast import HORIZON_MIN, MODEL_PATH
from haltkey.models import Status

from .population import Person, random_person

LIMIT = config.DEFAULT_LIMIT_PCT


def admit(p: Person, seed: int, mode: str):
    v = Venue(seed=seed)
    v.mode = mode
    g = v.check_in("Sim", p.weight_kg, p.sex, "locker", plate="SIM", at=0, traits=p.traits)
    for d in p.pours:
        v.schedule_drink(g.id, d.t, d.kind, d.recorded, d.grams)
    return v, g


def kiosk(people: list[Person], rng: random.Random) -> dict:
    """Everyone leaves 2-60 min after their last drink and takes one breath test."""
    rows = []       # (formula's peak, AI risk, truly over within the hour) for those who pass breath
    for i, p in enumerate(people):
        v, g = admit(p, i, "reading")
        v.advance(p.pours[-1].t + rng.randint(2, 60))
        breath = v.breathalyser.measure(g.body.bac, v.rng).bac_pct
        if breath >= LIMIT:
            continue
        formula, risk = float(g.observer.physics(breath)[-1]), v.ai.forecast(g.observer, LIMIT, breath).risk
        peak = max([g.body.bac] + [g.body.tick(1) for _ in range(HORIZON_MIN)])
        rows.append((formula, risk, peak >= LIMIT))

    def score(hold) -> dict:
        return {"released": sum(not hold(r) for r in rows), "unsafe": sum(r[2] and not hold(r) for r in rows),
                "needless_holds": sum(hold(r) and not r[2] for r in rows)}

    ai = score(lambda r: r[1] >= config.AI_RELEASE_MAX_RISK)
    # Fair fight: give the formula whatever safety margin makes it hold as many safe guests as the AI.
    safe = sorted((r[0] for r in rows if not r[2]), reverse=True)
    cutoff = safe[max(0, ai["needless_holds"] - 1)]
    return {"people": len(people), "passed_breath": len(rows), "truly_safe": len(safe),
            "policies": {"breath": score(lambda r: False), "formula": score(lambda r: r[0] >= LIMIT),
                         "formula_margin": score(lambda r: r[0] >= cutoff), "ai": ai}}


def locks(people: list[Person]) -> dict:
    """During the evening: how soon after truly crossing the limit does the car lock?"""
    first = {k: [] for k in ("reading", "trend", "formula", "ai")}
    over = []
    for i, p in enumerate(people):
        for mode in config.MODES:
            v, g = admit(p, i, mode)
            crossed = locked = formula = None
            for _ in range(p.pours[-1].t + 180):
                v.advance(1)
                if crossed is None and g.body.bac >= LIMIT:
                    crossed = v.t
                if locked is None and g.status == Status.LOCKED:
                    locked = v.t
                if mode == "reading" and formula is None and (locked or g.observer.physics()[-1] >= LIMIT):
                    formula = v.t
            first[mode].append(locked)
            if mode == "reading":
                first["formula"].append(formula)
                over.append(crossed)
    out = {}
    for k, times in first.items():
        delays = [t - o for t, o in zip(times, over) if o is not None and t is not None]
        out[k] = {"median_delay_min": median(delays), "locked_before_over": sum(d <= 0 for d in delays),
                  "missed": sum(o is not None and t is None for t, o in zip(times, over)),
                  "false_locks": sum(o is None and t is not None for t, o in zip(times, over))}
    n = sum(o is not None for o in over)
    return {"people": len(people), "crossed": n, "never_crossed": len(people) - n, "modes": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=int, default=40000)
    ap.add_argument("--lock-people", type=int, default=3000)
    a = ap.parse_args()
    result = {"limit": LIMIT, "max_release_risk": config.AI_RELEASE_MAX_RISK}
    for name, harder in (("typical", False), ("harder", True)):
        rng = random.Random(9001 + harder)      # seeds 1-3 were used for training
        people = []
        while len(people) < a.people:
            p = random_person(rng, harder)
            if p.pours:
                people.append(p)
        result[name] = {"kiosk": kiosk(people, rng), "locks": locks(people[:a.lock_people])}
    MODEL_PATH.with_name("evaluation.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
