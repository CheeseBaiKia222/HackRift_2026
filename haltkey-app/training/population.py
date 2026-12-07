"""Random guests and drinking patterns for training and evaluating the forecast."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from haltkey import config
from haltkey.physiology import Traits


@dataclass
class Pour:
    t: int
    kind: str
    grams: float        # what was really in the glass
    recorded: bool      # False = a friend bought it, so the venue never logged it


@dataclass
class Person:
    weight_kg: float
    sex: str
    traits: Traits
    pours: list[Pour]


def random_person(rng: random.Random, harder: bool = False) -> Person:
    """`harder` draws people unlike the training set: slow absorption after a heavy meal,
    slower sensors and twice as many unrecorded drinks."""
    sex = rng.choice(("male", "female"))
    weight = min(130, max(42, rng.gauss(74 if sex == "male" else 60, 12)))
    traits = Traits.sample(rng)
    if harder:
        traits = Traits(traits.r_scale, math.exp(rng.uniform(math.log(1.0), math.log(2.5))),
                        traits.elimination_pct_per_hour, rng.randint(60, 100), rng.uniform(0.75, 1.0))
    missed = 0.30 if harder else 0.15
    pace, t, pours = rng.uniform(8, 45), rng.randint(1, 30), []
    for _ in range(rng.randint(0, 9)):
        kind = rng.choice(list(config.DRINKS))
        pours.append(Pour(t, kind, config.DRINKS[kind][0] * rng.uniform(0.85, 1.2), rng.random() > missed))
        t += max(1, round(pace * rng.uniform(0.4, 1.6)))
    return Person(weight, sex, traits, pours)
