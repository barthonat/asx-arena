"""Test 'wait for proof' and 'exit buffer' for Earnings Momentum on history."""
import itertools, json, logging, sys, time
import pandas as pd
from . import config, signals, data, params as pstore
from .engine import Arena, new_state, new_benchmark

CONFIRM = [0, 2, 3, 5]
BUFFER = [0.0, 0.03, 0.05]

def ret(eq, years):
    lo = eq.index[-1] - pd.DateOffset(years=years)
    base = eq[eq.index <= lo]
    return float(eq.iloc[-1] / base.iloc[-1] - 1) if len(base) else None

def main():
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
    for conf, buf in itertools.product(CONFIRM, BUFFER):
        t0 = time.time()
        ar = Arena(md, "2999-01-01", fast=True, features=F)
        states = {}
        for prof in config.PROFILES:
            if prof.id in config.REACTIVE_BASE:
                continue
            mid = f"earnings-{prof.id}"
            s = new_state(mid)
            s["params"] = {**pstore.for_model(store, mid)[0], "confirm_days": conf, "low_buffer": buf}
            states[mid] = s
        bench = new_benchmark()
        ar.run(states, bench, start, len(md.dates) - 1)
        for mid, s in states.items():
            eq = pd.Series([x[1] for x in s["equity"]], index=pd.to_datetime([x[0] for x in s["equity"]]))
            sells = [t for t in s["txns"] if t.get("side") == "sell"]
            quick = [t for t in sells if t.get("held_days") is not None and t["held_days"] <= 5]
            wins = [t for t in sells if (t.get("pnl") or 0) > 0]
            dd = float((eq / eq.cummax() - 1).min())
            out["rows"].append({"confirm": conf, "buffer": buf, "model": mid, "rall": float(eq.iloc[-1] / eq.iloc[0] - 1),
                                "r5": ret(eq, 5), "r1": ret(eq, 1), "maxdd": dd, "trades": len(s["txns"]),
                                "sells": len(sells), "win_rate": len(wins) / len(sells) if sells else None})
        out["index_all"] = bench["equity"][-1][1] / bench["equity"][0][1] - 1
        logging.info("confirm %s buffer %s done in %.0fs", conf, buf, time.time() - t0)
    print("RESULT", json.dumps(out))

if __name__ == "__main__":
    main()
