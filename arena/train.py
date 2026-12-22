"""Walk-forward training: can a model's rules be tuned to beat the index fund?

For every model (role x risk profile) we simulate a small grid of rule settings
over ~10 years. Then, for each test year, we pick the setting that did best in
the 3 years BEFORE it and record how it did in the test year it never saw.
That out-of-sample record, compared with the default rules and the index fund,
is the honest measure of whether training helps.

Live rules only change when --adopt is passed (the monthly workflow passes it in
January, April, July and October), and only if the new setting clearly beats the
current one over the last 3 years AND training has helped that model out of sample.

    python -m arena.train              # report only
    python -m arena.train --adopt      # report and update live rules if justified
    python -m arena.train --synthetic  # offline test
"""
from __future__ import annotations

import argparse
import itertools
import json
import logging
import sys
import time
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from . import config, params as pstore, signals
from .engine import Arena, new_benchmark, new_state

log = logging.getLogger("arena.train")

COMMON_GRID = {"stop_mult": [0.75, 1.0, 1.5], "review_mult": [1, 2]}
ROLE_GRID = {
    "trend": {"mom_top": [0.70, 0.80], "near_high": [0.15, 0.25]},
    "earnings": {"jump": [0.04, 0.06], "window": [40, 60], "confirm_days": [0, 2, 3], "low_buffer": [0.0, 0.05]},
    "positioning": {"short_max": [3.0, 5.0], "short_rise": [0.25, 0.5]},
    "quality": {"pe_rel_max": [1.0, 1.1]},
}
TRAIN_YEARS = 3
ADOPT_MARGIN = 0.15         # information-ratio points a new setting must win by
TRAINABLE_ROLES = {"trend", "earnings", "positioning"}   # quality needs point-in-time fundamentals


def grid(role):
    g = {**COMMON_GRID, **ROLE_GRID[role]}
    keys = list(g)
    return [dict(zip(keys, vals)) for vals in itertools.product(*(g[k] for k in keys))]


def info_ratio(model_eq: pd.Series, bench_eq: pd.Series):
    d = (model_eq.pct_change() - bench_eq.pct_change()).dropna()
    if len(d) < 60 or d.std() == 0:
        return 0.0
    return float(d.mean() / d.std() * np.sqrt(252))


def year_return(eq: pd.Series, y):
    prev = eq[eq.index < pd.Timestamp(f"{y}-01-01")]
    cur = eq[eq.index.year == y]
    if cur.empty:
        return None
    base = prev.iloc[-1] if len(prev) else eq.iloc[0]
    return float(cur.iloc[-1] / base - 1)


def label(p, role):
    d = signals.params_for(role)
    diff = {k: v for k, v in p.items() if d.get(k) != v}
    return "default rules" if not diff else ", ".join(f"{k}={v}" for k, v in diff.items())


def simulate(md):
    t0 = time.time()
    F = signals.Features(md)
    arena = Arena(md, "2999-01-01", fast=True, features=F)
    states, keys = {}, {}
    for role in config.ROLES:
        for prof in config.PROFILES:
            if prof.id in config.REACTIVE_BASE:
                continue                     # news models share Balanced's rules
            for k, p in enumerate(grid(role)):
                s = new_state(f"{role}-{prof.id}")
                s["id"] = f"{role}-{prof.id}#{k}"
                s["params"] = p
                states[s["id"]] = s
                keys[s["id"]] = (f"{role}-{prof.id}", p)
    bench = new_benchmark()
    start = max(config.MIN_HISTORY, 260)
    log.info("Simulating %d rule settings over %s to %s", len(states), md.dates[start].date(), md.dates[-1].date())
    arena.run(states, bench, start, len(md.dates) - 1)
    log.info("Simulation took %.0fs", time.time() - t0)
    to_s = lambda e: pd.Series([x[1] for x in e], index=pd.to_datetime([x[0] for x in e]))
    curves = {sid: to_s(s["equity"]) for sid, s in states.items()}
    costs = {sid: {"fees": s["fees_paid"], "slippage": s["slippage_paid"], "interest": s["interest_earned"],
                   "trades": len(s["txns"])} for sid, s in states.items()}
    return curves, keys, to_s(bench["equity"]), costs


def walk_forward(curves, keys, bench, costs, current_store):
    years = sorted(set(bench.index.year))
    first_full = years[1] if len(years) > 1 else years[0]
    test_years = [y for y in years if y - TRAIN_YEARS >= first_full]
    by_model = {}
    for sid, (mid, p) in keys.items():
        by_model.setdefault(mid, []).append((sid, p))
    out, changes = [], []
    end = bench.index[-1]
    for mid, opts in by_model.items():
        role = mid.split("-")[0]
        default_sid = next(sid for sid, p in opts if label(p, role) == "default rules")
        rows, trained_eq, default_eq, index_eq = [], 1.0, 1.0, 1.0
        trained_wins = 0
        for y in test_years:
            lo, hi = pd.Timestamp(f"{y - TRAIN_YEARS}-01-01"), pd.Timestamp(f"{y}-01-01")
            win = lambda e: e[(e.index >= lo) & (e.index < hi)]
            irs = {sid: info_ratio(win(curves[sid]), win(bench)) for sid, _ in opts}
            best = max(irs, key=lambda s_: (irs[s_], s_ == default_sid))
            r_tr, r_def, r_idx = year_return(curves[best], y), year_return(curves[default_sid], y), year_return(bench, y)
            if None in (r_tr, r_def, r_idx):
                continue
            trained_eq *= 1 + r_tr
            default_eq *= 1 + r_def
            index_eq *= 1 + r_idx
            trained_wins += r_tr > r_idx
            partial = y == end.year and end.month < 12
            rows.append({"year": y, "partial": partial, "index": r_idx, "default": r_def, "trained": r_tr,
                         "chosen": label(next(p for s_, p in opts if s_ == best), role),
                         "train_window": f"{y - TRAIN_YEARS}-{y - 1}"})
        # current recommendation: best over the last 3 years
        lo = end - pd.DateOffset(years=TRAIN_YEARS)
        win = lambda e: e[e.index > lo]
        irs = {sid: info_ratio(win(curves[sid]), win(bench)) for sid, _ in opts}
        best = max(irs, key=lambda s_: (irs[s_], s_ == default_sid))
        best_p = next(p for s_, p in opts if s_ == best)
        cur_overrides, cur_version = pstore.for_model(current_store, mid)
        cur_full = signals.params_for(role, cur_overrides)
        cur_sid = next((s_ for s_, p in opts if all(cur_full.get(k) == v for k, v in p.items())), default_sid)
        helped = trained_eq >= default_eq and len(rows) >= 3
        improve = irs[best] - irs[cur_sid]
        if role not in TRAINABLE_ROLES:
            verdict = ("Not trained: free data only has today's company figures, so any past test would be using "
                       "information the model couldn't have had. Rules stay at their defaults.")
            adopt = False
        elif best == cur_sid:
            verdict, adopt = "Current rules are still the best of those tested over the last 3 years. No change.", False
        elif not helped:
            verdict = ("A different setting did better over the last 3 years, but in the year-by-year test, re-tuning "
                       "did not beat the default rules on unseen years, so it isn't trusted. No change.")
            adopt = False
        elif improve < ADOPT_MARGIN:
            verdict = f"A different setting did slightly better (by {improve:.2f} on the risk-adjusted score), below the {ADOPT_MARGIN} needed to switch. No change."
            adopt = False
        else:
            verdict = (f"Recommended change: '{label(best_p, role)}' beat the current rules by {improve:.2f} on the "
                       f"risk-adjusted score over the last 3 years, and re-tuning has helped this model on unseen years.")
            adopt = True
        c = costs[best]
        out.append({
            "id": mid, "role": role, "profile": mid.split("-")[1],
            "years": rows, "test_years": len(rows),
            "totals": {"index": index_eq - 1, "default": default_eq - 1, "trained": trained_eq - 1},
            "trained_beat_index_years": trained_wins,
            "current": {"version": cur_version, "label": label(cur_full, role), "ir_3y": irs[cur_sid]},
            "best": {"label": label(best_p, role), "params": best_p, "ir_3y": irs[best],
                     "trades_10y": c["trades"], "fees_10y": c["fees"], "slippage_10y": c["slippage"],
                     "interest_10y": c["interest"]},
            "verdict": verdict, "recommend": adopt,
        })
    return out, test_years


def adopt(report, store, today):
    changes = []
    store.setdefault("models", {})
    for r in report:
        if not r["recommend"]:
            continue
        version = f"{today}"
        before = store["models"].get(r["id"], {})
        store["models"][r["id"]] = {"params": r["best"]["params"], "version": version, "adopted_on": today,
                                    "reason": r["verdict"]}
        changes.append({"date": today, "model": r["id"], "from": before.get("version", "default"), "to": version,
                        "from_params": before.get("params", {}), "to_params": r["best"]["params"], "reason": r["verdict"]})
    store["updated"] = today
    return changes


def write_history(curves, keys, bench, store, md):
    """One daily track record per live model, using the rules it uses now, plus
    the index fund. The dashboard joins live results onto the end of these."""
    dates = [d.date().isoformat() for d in bench.index]
    models = {}
    for mid in config.MODEL_IDS:
        role, pid = mid.split("-")
        base = f"{role}-{config.REACTIVE_BASE.get(pid, pid)}"
        overrides, version = pstore.for_model(store, mid)
        full = signals.params_for(role, overrides)
        sid = next((sid for sid, (m, p) in keys.items() if m == base and all(full.get(k) == v for k, v in p.items())), None)
        if sid is None:
            continue
        c = curves[sid].reindex(bench.index).ffill()
        models[mid] = {"rules_version": version, "rules": label(full, role), "values": [round(float(v), 2) for v in c.values]}
    ic = getattr(md, "index_close", None)
    idx_price = ([None if pd.isna(v) else round(float(v), 2) for v in ic.reindex(bench.index).ffill().values]
                 if ic is not None else [])
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="minutes"), "data_source": md.source,
           "kind": "simulated", "start_cash": config.START_CASH,
           "note": "Simulated with each model's current rules on past prices. Flattered: only today's ASX 200 members, and Quality & Value uses today's company figures.",
           "dates": dates, "index": [round(float(v), 2) for v in bench.values],
           "index_includes_dividends": True,
           "index_note": "Index fund = STW bought and held with dividends reinvested (before franking credits). "
                         "index_price = the S&P/ASX 200 price index in points, which is what Google and news sites quote; it leaves dividends out.",
           "index_price": idx_price, "models": models}
    p = config.SITE_DATA_DIR / "history.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, separators=(",", ":")))
    log.info("History written: %d models, %d days", len(models), len(dates))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--adopt", action="store_true", help="update live rules where justified")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--period", default="10y")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.synthetic:
        from . import synthetic
        md = synthetic.make(n_days=2100)
    else:
        from . import data
        md = data.build_market_data(first_run=False, period=args.period, shorts_backfill_days=2600,
                                    with_announcements=False, with_macro=False)
    curves, keys, bench, costs = simulate(md)
    store = pstore.load()
    report, test_years = walk_forward(curves, keys, bench, costs, store)
    today = date.today().isoformat()
    changes = adopt(report, store, today) if args.adopt else []
    if changes:
        pstore.save(store, changes)
        log.info("Adopted new rules for: %s", ", ".join(c["model"] for c in changes))
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "data_source": md.source, "data_from": md.dates[0].date().isoformat(), "data_to": md.dates[-1].date().isoformat(),
        "test_years": test_years, "train_years": TRAIN_YEARS, "adopt_margin": ADOPT_MARGIN,
        "adopted_now": changes, "adoption_run": bool(args.adopt),
        "grid": {r: {**COMMON_GRID, **ROLE_GRID[r]} for r in ROLE_GRID}, "labels": pstore.LABELS,
        "changelog": json.loads(pstore.CHANGELOG.read_text()) if pstore.CHANGELOG.exists() else [],
        "caveats": [
            "Free price history only includes companies listed today, so failed companies are missing (survivorship bias). All results here are flattered, the index fund's included less so.",
            "Quality & Value can't be tested fairly: free data only has today's company figures. Its rules are not trained.",
            "News models (Balanced + news) use their Balanced twin's rules; past headlines aren't available to test the news reactions.",
            f"Each test year uses only rules chosen from the {TRAIN_YEARS} years before it. Switching rules at a year end is approximated, without the cost of the switch.",
        ],
        "models": report,
    }
    write_history(curves, keys, bench, pstore.load(), md)
    for p in (config.SITE_DATA_DIR / "training.json", config.DATA_DIR / "params" / "training_report.json"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, default=float))
    log.info("Training report written (%d models, test years %s)", len(report), test_years)
    return 0


if __name__ == "__main__":
    sys.exit(main())
