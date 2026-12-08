"""Train the XGBoost risk forecast on simulated nights.

    python -m haltkey.train            # train, evaluate, save model + charts
    python -m haltkey.train --guests 500   # quicker run

1. Generate: run the venue simulator on thousands of random guests (random weight, sex,
   arrival time and drinking pattern). Every minute, record what the venue can see
   (ml.guest_features) and, from the simulated ground truth, the BAC 30 min later.
2. Train: an XGBoost classifier (P(over the limit in 30 min)) and regressor (BAC in
   30 min), on 80% of guests.
3. Evaluate on the other 20% of guests, never seen in training, against the original
   hand-written rule and the bracelet lock rule.
4. Save: haltkey/ai_model/*.json and slide charts in docs/ai/.

All data is simulated. The model learns the simulator, not real people: retrain on
real pilot data before any real-world claim.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np

from . import config, ml
from .engine import Venue
from .models import Status

HORIZON = config.PREDICT_HORIZON_MIN
NIGHT_MIN = 360                      # 20:00 to 02:00
GUESTS_PER_VENUE = 50
LIMIT_MIX = ((0.08, 0.6), (0.05, 0.25), (0.03, 0.15))
EVAL_LIMIT = 0.08
DOCS_DIR = Path(__file__).resolve().parent.parent / "docs" / "ai"

STYLES = {            # (probability, drinks range, spread over minutes)
    "none": (0.08, (0, 0), 0),
    "light": (0.30, (1, 3), 180),
    "moderate": (0.30, (3, 6), 200),
    "heavy": (0.22, (6, 11), 220),
    "binge": (0.10, (4, 8), 60),
}
KINDS = (("beer", 0.35), ("wine", 0.2), ("shot", 0.2), ("cocktail", 0.25))


def _pick(rng: random.Random, pairs):
    return rng.choices([p[0] for p in pairs], weights=[p[1] for p in pairs])[0]


def random_guest(rng: random.Random) -> dict:
    sex = rng.choice(("male", "female"))
    weight = rng.uniform(55, 105) if sex == "male" else rng.uniform(45, 85)
    check_in = rng.randint(0, 90)
    style = _pick(rng, [(k, v[0]) for k, v in STYLES.items()])
    _, (lo, hi), spread = STYLES[style]
    start = check_in + rng.randint(0, 30)
    drinks = sorted((start + int(rng.uniform(0, spread)), _pick(rng, KINDS))
                    for _ in range(rng.randint(lo, hi)))
    return dict(sex=sex, weight=round(weight, 1), check_in=check_in, drinks=drinks)


def simulate(n_guests: int, seed: int):
    """Run simulated nights. Returns per-guest minute-by-minute records."""
    rng = random.Random(seed)
    guests = []
    for v_i in range(0, n_guests, GUESTS_PER_VENUE):
        v = Venue(seed=seed + v_i, use_model=False)   # rule only while generating data
        batch = []
        for _ in range(min(GUESTS_PER_VENUE, n_guests - v_i)):
            spec = random_guest(rng)
            g = v.check_in("Sim", spec["weight"], spec["sex"], "locker", plate="SIM 1 A",
                           at=spec["check_in"])
            for t, kind in spec["drinks"]:
                v.schedule_drink(g.id, t, kind)
            batch.append(dict(g=g, feats=[], ts=[], rule_pct=[], lock_t=None))
        for _ in range(NIGHT_MIN):
            v.advance(1)
            for rec in batch:
                g = rec["g"]
                if v.t <= g.check_in:
                    continue
                rec["ts"].append(v.t)
                rec["feats"].append(ml.guest_features(g, v.t, EVAL_LIMIT))
                rec["rule_pct"].append(g.forecast_pct)
                if rec["lock_t"] is None and g.status == Status.LOCKED:
                    rec["lock_t"] = v.t
        for rec in batch:
            g = rec.pop("g")
            rec["bac"] = {p.t: p.bac for p in g.hist}
            rec["reading"] = {p.t: p.reading for p in g.hist}
            rec["weight"], rec["sex"] = g.body.weight_kg, g.sex
            guests.append(rec)
    return guests


def build_rows(guests, rng: random.Random, every: int = 1, mixed_limits: bool = True):
    X, y_cls, y_reg = [], [], []
    for rec in guests:
        for i, t in enumerate(rec["ts"]):
            if i % every or (t + HORIZON) not in rec["bac"]:
                continue
            limit = _pick(rng, LIMIT_MIX) if mixed_limits else EVAL_LIMIT
            row = list(rec["feats"][i])
            row[-1] = limit
            future = rec["bac"][t + HORIZON]
            X.append(row)
            y_cls.append(1 if future >= limit else 0)
            y_reg.append(future)
    return np.asarray(X, dtype=np.float32), np.asarray(y_cls), np.asarray(y_reg, dtype=np.float32)


def first(ts, flags):
    return next((t for t, f in zip(ts, flags) if f), None)


def evaluate(guests, clf, threshold: float = config.NUDGE_RISK) -> dict:
    """Night-level comparison at the default 0.08% limit."""
    out = {k: {"leads": [], "false_alarms": 0} for k in ("xgboost", "rule", "bracelet_lock")}
    never_over = 0
    per_guest = []
    for rec in guests:
        ts = rec["ts"]
        X = np.asarray(rec["feats"], dtype=np.float32)
        xgb_risk = clf.predict_proba(X)[:, 1]
        rule_risk = [ml.rule_risk(p, EVAL_LIMIT) for p in rec["rule_pct"]]
        over_t = first(ts, [rec["bac"][t] >= EVAL_LIMIT for t in ts])
        warn = {"xgboost": first(ts, xgb_risk >= threshold),
                "rule": first(ts, [r >= threshold for r in rule_risk]),
                "bracelet_lock": rec["lock_t"]}
        if over_t is None:
            never_over += 1
            for k, t in warn.items():
                out[k]["false_alarms"] += t is not None
        else:
            for k, t in warn.items():
                # Never warned before the night ended counts as a miss (lead = None).
                out[k]["leads"].append(None if t is None else over_t - t)
        per_guest.append(dict(rec=rec, over_t=over_t, warn=warn, xgb_risk=xgb_risk, rule_risk=rule_risk))
    summary = {}
    for k, d in out.items():
        leads = d["leads"]
        warned = [x for x in leads if x is not None]
        summary[k] = {
            "warned_before_limit_pct": round(100 * sum(x >= 0 for x in warned) / max(1, len(leads)), 1),
            "warned_10min_early_pct": round(100 * sum(x >= 10 for x in warned) / max(1, len(leads)), 1),
            "median_lead_min": float(np.median(warned)) if warned else None,
            "false_alarm_pct": round(100 * d["false_alarms"] / max(1, never_over), 1),
        }
    summary["_counts"] = {"guests_over_limit": len(out["xgboost"]["leads"]), "guests_never_over": never_over}
    return summary, per_guest


def auc(y, score) -> float:
    from sklearn.metrics import roc_auc_score
    return round(float(roc_auc_score(y, score)), 4)


# -- charts ---------------------------------------------------------------------
INK, MUTED, GRID = "#191919", "#666666", "#e5e5e5"
C_XGB, C_RULE, C_LOCK = "#257de0", "#f47230", "#00b894"   # categorical slots 1-3
C_LIMIT = "#ec4647"


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=10)
    ax.yaxis.label.set_color(MUTED)
    ax.xaxis.label.set_color(MUTED)


def charts(metrics: dict, per_guest, importance: dict) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 11, "text.color": INK})
    paths = []
    names = [("xgboost", "XGBoost nudge", C_XGB), ("rule", "Hand-written rule nudge", C_RULE),
             ("bracelet_lock", "Bracelet lock (no AI)", C_LOCK)]

    # 1. Early warnings, warning time and false alarms, side by side (one axis per panel)
    panels = (("warned_10min_early_pct", "Over-limit guests warned\n10+ min before passing 0.08%", "%", "higher is better"),
              ("median_lead_min", "Median warning time\nbefore passing the limit", " min", "higher is better"),
              ("false_alarm_pct", "False alarms: guests who never\npassed the limit but were flagged", "%", "lower is better"))
    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8), sharey=True)
    for ax, (key, title, unit, note) in zip(axes, panels):
        vals = [metrics[k][key] or 0 for k, _, _ in names]
        ys = list(range(len(names)))[::-1]
        ax.barh(ys, vals, color=[c for _, _, c in names], height=0.55, edgecolor="white", linewidth=2)
        span = max(abs(v) for v in vals) or 1
        for y, v in zip(ys, vals):
            ax.text(v + (0.03 * span if v >= 0 else -0.03 * span), y, f"{v:.0f}{unit}", va="center",
                    ha="left" if v >= 0 else "right", color=INK, fontsize=11)
        ax.set_title(title, loc="left", fontsize=11.5, color=INK, pad=8)
        ax.text(0, -0.9, note, color=MUTED, fontsize=9)
        ax.axvline(0, color=MUTED, linewidth=1)
        lo = min(0, min(vals)) * 1.35
        ax.set_xlim(lo, max(vals) * 1.3 if max(vals) > 0 else span * 0.3)
        ax.set_ylim(-1.1, len(names) - 0.5)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        _style(ax)
    axes[0].set_yticks(list(range(len(names)))[::-1])
    axes[0].set_yticklabels([n for _, n, _ in names])
    c = metrics["_counts"]
    fig.text(0.01, -0.03, f"Held-out test set: {c['guests_over_limit']} simulated guests who passed 0.08% and "
             f"{c['guests_never_over']} who never did, none seen in training. Negative warning time = reacted after the guest was already over.",
             fontsize=9, color=MUTED)
    fig.tight_layout()
    p = DOCS_DIR / "warning_comparison.png"
    fig.savefig(p, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    paths.append(p)

    # 2. Feature importance
    labels = {"bracelet_pct": "Bracelet reading", "bracelet_slope_per_hr": "Bracelet trend",
              "sensor_ok": "Sensor ready", "grams_served": "Alcohol served (g)",
              "grams_last_30": "Alcohol served, last 30 min", "drinks_served": "Drinks served",
              "min_since_first_drink": "Time since first drink", "min_since_last_drink": "Time since last drink",
              "min_since_check_in": "Time since check-in", "weight_kg": "Body weight",
              "female": "Sex", "limit_pct": "Venue limit"}
    items = sorted(importance.items(), key=lambda kv: kv[1])
    total = sum(v for _, v in items) or 1
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    ax.barh([labels.get(k, k) for k, _ in items], [100 * v / total for _, v in items], color=C_XGB,
            height=0.6, edgecolor="white", linewidth=2)
    for i, (_, v) in enumerate(items):
        ax.text(100 * v / total + 0.6, i, f"{100 * v / total:.0f}%", va="center", fontsize=10, color=INK)
    ax.set_title("What the XGBoost model relies on (share of total gain)", loc="left", fontsize=12, pad=10)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    _style(ax)
    fig.tight_layout()
    p = DOCS_DIR / "feature_importance.png"
    fig.savefig(p, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    paths.append(p)

    # 3. One guest's night: a typical XGBoost lead, among guests where all three events happen
    # and XGBoost is not later than the rule (the common case), so the example is representative.
    full = [g for g in per_guest if g["over_t"] is not None and all(v is not None for v in g["warn"].values())
            and g["warn"]["xgboost"] <= g["warn"]["rule"]]
    if full:
        med = np.median([g["over_t"] - g["warn"]["xgboost"] for g in full])
        ex = min(full, key=lambda g: abs((g["over_t"] - g["warn"]["xgboost"]) - med))
        rec, ts = ex["rec"], ex["rec"]["ts"]
        hm = lambda t: f"{(20 * 60 + t) // 60 % 24:02d}:{(20 * 60 + t) % 60:02d}"  # noqa: E731
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
        a1.plot(ts, [rec["bac"][t] for t in ts], color=INK, linewidth=2, linestyle=(0, (5, 3)), label="True BAC (simulation only)")
        a1.plot(ts, [rec["reading"][t] if rec["reading"][t] is not None else np.nan for t in ts],
                color=C_LOCK, linewidth=2, label="Bracelet reading")
        a1.axhline(EVAL_LIMIT, color=C_LIMIT, linewidth=1.5)
        a1.text(ts[0], EVAL_LIMIT, "limit 0.08%", color=INK, va="bottom", fontsize=10)
        a1.set_ylabel("BAC %")
        a2.plot(ts, 100 * np.asarray(ex["xgb_risk"]), color=C_XGB, linewidth=2, label="XGBoost risk")
        a2.plot(ts, 100 * np.asarray(ex["rule_risk"]), color=C_RULE, linewidth=2, label="Hand-written rule risk")
        a2.axhline(100 * config.NUDGE_RISK, color=MUTED, linewidth=1, linestyle=(0, (2, 2)))
        a2.text(ts[-1], 100 * config.NUDGE_RISK, "nudge at 50% ", color=MUTED, va="bottom", ha="right", fontsize=10)
        a2.set_ylabel("Risk of being over\nthe limit in 30 min (%)")
        a2.set_ylim(0, 100)
        events = [(ex["warn"]["xgboost"], "XGBoost nudge", C_XGB), (ex["over_t"], "Actually over limit", C_LIMIT),
                  (ex["warn"]["bracelet_lock"], "Bracelet lock", C_LOCK)]
        for ax in (a1, a2):
            for t, _, c in events:
                ax.axvline(t, color=c, linewidth=1, alpha=0.7)
            ax.grid(True, axis="y", color=GRID, linewidth=0.8)
            _style(ax)
        ymax = a1.get_ylim()[1]
        for i, (t, name, _) in enumerate(sorted(events)):
            a1.text(t, ymax * (0.98 - 0.16 * i), f" {name} {hm(t)}", fontsize=9, color=INK, va="top",
                    bbox=dict(facecolor="white", edgecolor="none", pad=1, alpha=0.85))
        a1.legend(loc="upper left", bbox_to_anchor=(0, -0.02), ncol=2, frameon=False, fontsize=9)
        a2.legend(loc="lower right", frameon=False, fontsize=9)
        ticks = [t for t in range(0, NIGHT_MIN + 1, 60) if ts[0] <= t <= ts[-1]]
        a2.set_xticks(ticks)
        a2.set_xticklabels([hm(t) for t in ticks])
        sex = "female" if rec["sex"] == "female" else "male"
        a1.set_title(f"One simulated guest ({sex}, {rec['weight']:.0f} kg): XGBoost warns "
                     f"{ex['over_t'] - ex['warn']['xgboost']} min before they pass the limit",
                     loc="left", fontsize=12, pad=28)
        fig.tight_layout()
        p = DOCS_DIR / "example_night.png"
        fig.savefig(p, dpi=200, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        paths.append(p)
    return paths


def main() -> None:
    import xgboost as xgb

    ap = argparse.ArgumentParser(description="Train the Haltkey XGBoost risk forecast")
    ap.add_argument("--guests", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--no-charts", action="store_true")
    a = ap.parse_args()

    print(f"Simulating {a.guests} guest-nights…")
    guests = simulate(a.guests, a.seed)
    rng = random.Random(a.seed)
    rng.shuffle(guests)
    cut = int(len(guests) * 0.8)
    train, test = guests[:cut], guests[cut:]

    X_tr, yc_tr, yr_tr = build_rows(train, random.Random(a.seed), every=3)
    X_te, yc_te, yr_te = build_rows(test, random.Random(a.seed + 1), every=1)
    print(f"Training on {len(X_tr):,} rows from {len(train)} guests; testing on {len(test)} unseen guests")

    params = dict(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.8,
                  colsample_bytree=0.9, random_state=a.seed, n_jobs=4)
    clf = xgb.XGBClassifier(objective="binary:logistic", eval_metric="logloss", **params)
    clf.fit(X_tr, yc_tr)
    reg = xgb.XGBRegressor(objective="reg:squarederror", **params)
    reg.fit(X_tr, yr_tr)

    # Row-level scores on the test guests (mixed limits), with the rule as baseline.
    rule_scores = []
    for rec in test:
        for i, t in enumerate(rec["ts"]):
            if (t + HORIZON) in rec["bac"]:
                rule_scores.append(rec["rule_pct"][i])
    rule_scores = np.asarray(rule_scores) / X_te[:, -1]
    reg_mae = float(np.mean(np.abs(reg.predict(X_te) - yr_te)))

    night, per_guest = evaluate(test, clf)
    gains = clf.get_booster().get_score(importance_type="total_gain")
    importance = {name: float(gains.get(f"f{i}", 0.0)) for i, name in enumerate(ml.FEATURES)}

    metrics = {
        "training_nights": len(train), "test_nights": len(test), "features": ml.FEATURES,
        "horizon_min": HORIZON, "nudge_threshold": config.NUDGE_RISK, "data": "simulated (Widmark + 40 min sensor lag)",
        "xgboost": {"auc": auc(yc_te, clf.predict_proba(X_te)[:, 1]), "bac_mae_pct": round(reg_mae, 4), **night["xgboost"]},
        "rule": {"auc": auc(yc_te, rule_scores), **night["rule"]},
        "bracelet_lock": night["bracelet_lock"],
        "test_counts": night["_counts"],
        "feature_importance": {k: round(v / (sum(importance.values()) or 1), 4) for k, v in importance.items()},
    }
    ml.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    clf.save_model(str(ml.CLASSIFIER_FILE))
    reg.save_model(str(ml.REGRESSOR_FILE))
    ml.METRICS_FILE.write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps({k: metrics[k] for k in ("xgboost", "rule", "bracelet_lock", "test_counts")}, indent=2))

    if not a.no_charts:
        for p in charts({**night}, per_guest, importance):
            print("Chart:", p)


if __name__ == "__main__":
    main()
