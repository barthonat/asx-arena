"""Test the price-jumped rule on history: each style's current rules, with the rule off and at several cut-offs."""
import json, logging, time
import pandas as pd
from . import config, signals, data, params as pstore
from .engine import Arena, new_state, new_benchmark

CUTS = [None, 0.03, 0.05, 0.08, 0.12]

def main():
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if "--synthetic" in sys.argv:
        from . import synthetic
        md = synthetic.make(n_days=900)
    else:
      md = data.build_market_data(first_run=False, period="10y", shorts_backfill_days=2600,
                                with_announcements=False, with_macro=False)
    F = signals.Features(md)
    store = pstore.load()
    start = max(config.MIN_HISTORY, 260)
    out = {"from": md.dates[start].date().isoformat(), "to": md.dates[-1].date().isoformat(), "rows": []}
    for cut in CUTS:
        t0 = time.time()
        ar = Arena(md, "2999-01-01", fast=True, features=F)
        ar.gap_skip = {r: cut for r in config.ROLES}
        states, skips = {}, {}
        for role in config.ROLES:
            for prof in config.PROFILES:
                if prof.id in config.REACTIVE_BASE:
                    continue
                mid = f"{role}-{prof.id}"
                s = new_state(mid)
                s["params"] = pstore.for_model(store, mid)[0]
                states[mid] = s
        bench = new_benchmark()
        ar.run(states, bench, start, len(md.dates) - 1)
        be = bench["equity"]
        for mid, s in states.items():
            eq = pd.Series([x[1] for x in s["equity"]], index=pd.to_datetime([x[0] for x in s["equity"]]))
            def ret(years):
                lo = eq.index[-1] - pd.DateOffset(years=years)
                base = eq[eq.index <= lo]
                return float(eq.iloc[-1] / base.iloc[-1] - 1) if len(base) else None
            out["rows"].append({"cut": cut, "model": mid, "r1": ret(1), "r5": ret(5), "rall": float(eq.iloc[-1] / eq.iloc[0] - 1),
                                "trades": len(s["txns"]), "skips": s.get("gap_skips", 0)})
        logging.info("cut %s done in %.0fs", cut, time.time() - t0)
    out["index_all"] = be[-1][1] / be[0][1] - 1
    open("gaptest.json", "w").write(json.dumps(out, indent=1))

if __name__ == "__main__":
    main()
