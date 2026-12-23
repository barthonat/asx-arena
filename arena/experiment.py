"""General history test for the weekly reviewer: try setting changes for one style on all three risk levels.

  python -m arena.experiment --role trend --grid '{"stop_mult": [1.0, 1.5, 2.0]}'

Each combination is run from 2018 to now. Results are reported for the whole period and separately for
the last 3 years, so a change that only helped long ago is visible. Prints one line: RESULT {json}.
"""
import argparse, itertools, json, logging, sys, time
import pandas as pd
from . import config, signals, data, params as pstore
from .engine import Arena, new_state, new_benchmark

MAX_COMBOS = 12

def ret(eq, years):
    lo = eq.index[-1] - pd.DateOffset(years=years)
    base = eq[eq.index <= lo]
    return float(eq.iloc[-1] / base.iloc[-1] - 1) if len(base) else None

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", required=True, choices=list(config.ROLES))
    ap.add_argument("--grid", required=True, help="JSON: setting -> list of values")
    ap.add_argument("--synthetic", action="store_true")
    a = ap.parse_args(argv)
    grid = json.loads(a.grid)
    known = set(signals.COMMON_DEFAULTS) | set(signals.DEFAULTS[a.role])
    bad = [k for k in grid if k not in known]
    if bad:
        print("RESULT", json.dumps({"error": f"unknown settings for {a.role}: {bad}", "known": sorted(known)})); return 1
    combos = [dict(zip(grid, v)) for v in itertools.product(*grid.values())]
    if len(combos) > MAX_COMBOS:
        print("RESULT", json.dumps({"error": f"{len(combos)} combinations; the limit is {MAX_COMBOS}"})); return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if a.synthetic:
        from . import synthetic
        md = synthetic.make(n_days=900)
    else:
        md = data.build_market_data(first_run=False, period="10y", shorts_backfill_days=2600, with_announcements=False, with_macro=False)
    F = signals.Features(md)
    store = pstore.load()
    start = max(config.MIN_HISTORY, 260)
    out = {"role": a.role, "grid": grid, "from": md.dates[start].date().isoformat(), "to": md.dates[-1].date().isoformat(),
           "current": {f"{a.role}-{p.id}": pstore.for_model(store, f"{a.role}-{p.id}")[0] for p in config.PROFILES if p.id not in config.REACTIVE_BASE},
           "rows": []}
    for combo in [{}] + combos:                       # {} = the current rules, as the baseline
        t0 = time.time()
        ar = Arena(md, "2999-01-01", fast=True, features=F)
        states = {}
        for prof in config.PROFILES:
            if prof.id in config.REACTIVE_BASE:
                continue
            mid = f"{a.role}-{prof.id}"
            s = new_state(mid)
            s["params"] = {**pstore.for_model(store, mid)[0], **combo}
            states[mid] = s
        bench = new_benchmark()
        ar.run(states, bench, start, len(md.dates) - 1)
        for mid, s in states.items():
            eq = pd.Series([x[1] for x in s["equity"]], index=pd.to_datetime([x[0] for x in s["equity"]]))
            r = eq.pct_change().dropna()
            out["rows"].append({"combo": combo or "current", "model": mid, "r_all": round(float(eq.iloc[-1] / eq.iloc[0] - 1), 4),
                                "r_3y": ret(eq, 3), "r_1y": ret(eq, 1), "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
                                "sharpe": round(float(r.mean() / r.std() * 252 ** 0.5), 2) if r.std() > 0 else None,
                                "trades": len(s["txns"])})
        logging.info("%s done in %.0fs", combo or "current", time.time() - t0)
    out["index_all"] = bench["equity"][-1][1] / bench["equity"][0][1] - 1
    print("RESULT", json.dumps(out))
    return 0

if __name__ == "__main__":
    sys.exit(main())
