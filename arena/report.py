"""Performance metrics, the learning summary, and the JSON files the dashboard reads."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import config

PERIODS = {"DoD": 1, "WoW": 5, "MoM": 21, "YoY": 252}


def _series(equity):
    if not equity:
        return pd.Series(dtype=float)
    return pd.Series([e[1] for e in equity], index=pd.to_datetime([e[0] for e in equity]))


def period_returns(eq: pd.Series, live_start: str):
    out = {}
    for k, n in PERIODS.items():
        out[k] = float(eq.iloc[-1] / eq.iloc[-1 - n] - 1) if len(eq) > n else None
    out["Total"] = float(eq.iloc[-1] / config.START_CASH - 1) if len(eq) else None
    live = eq[eq.index >= pd.Timestamp(live_start)]
    pre = eq[eq.index < pd.Timestamp(live_start)]
    if len(live):
        base = pre.iloc[-1] if len(pre) else config.START_CASH
        out["Live"] = float(live.iloc[-1] / base - 1)
    else:
        out["Live"] = None
    return out


def max_drawdown(eq: pd.Series):
    if eq.empty:
        return 0.0
    return float((eq / eq.cummax() - 1).min())


def volatility(eq: pd.Series):
    r = eq.pct_change().dropna()
    return float(r.std() * np.sqrt(252)) if len(r) > 5 else None


def model_metrics(s, bench_eq: pd.Series, live_start):
    eq = _series(s["equity"])
    pr = period_returns(eq, live_start)
    bp = period_returns(bench_eq, live_start)
    sells = [t for t in s["txns"] if t["side"] == "sell"]
    wins = [t for t in sells if t["pnl"] > 0]
    losses = [t for t in sells if t["pnl"] <= 0]
    invested = eq.iloc[-1] - s["cash"] if len(eq) else 0
    vol = volatility(eq)
    ann = (eq.iloc[-1] / config.START_CASH) ** (252 / max(len(eq), 1)) - 1 if len(eq) > 20 else None
    return {
        "equity": round(float(eq.iloc[-1]), 2) if len(eq) else config.START_CASH,
        "returns": pr,
        "excess": {k: (pr[k] - bp[k]) if pr.get(k) is not None and bp.get(k) is not None else None for k in pr},
        "max_drawdown": max_drawdown(eq), "volatility": vol,
        "return_per_risk": (ann / vol) if (ann is not None and vol) else None,
        "trades": len(s["txns"]), "closed": len(sells),
        "win_rate": len(wins) / len(sells) if sells else None,
        "avg_win": float(np.mean([t["pnl_pct"] for t in wins])) if wins else None,
        "avg_loss": float(np.mean([t["pnl_pct"] for t in losses])) if losses else None,
        "fees": round(s["fees_paid"], 2), "slippage": round(s.get("slippage_paid", 0.0), 2),
        "interest": round(s.get("interest_earned", 0.0), 2),
        "costs": round(s["fees_paid"] + s.get("slippage_paid", 0.0), 2),
        "costs_pct": (s["fees_paid"] + s.get("slippage_paid", 0.0)) / config.START_CASH,
        "cash_pct": float(s["cash"] / eq.iloc[-1]) if len(eq) else 1.0,
        "invested": round(float(invested), 2), "holdings": len(s["positions"]),
    }


def learning(preds):
    res = [p for p in preds if p["status"] == "resolved"]
    n = len(res)
    out = {"resolved": n, "open": sum(1 for p in preds if p["status"] == "open"),
           "hit_rate": (sum(p["correct"] for p in res) / n) if n else None,
           "avg_excess": float(np.mean([p["excess"] for p in res])) if n else None}
    bins = [(0.0, 0.50), (0.50, 0.55), (0.55, 0.60), (0.60, 1.0)]
    cal = []
    for lo, hi in bins:
        g = [p for p in res if lo <= p["confidence"] < hi]
        cal.append({"range": "under 50%" if lo == 0 else ("60% and over" if hi == 1 else f"{lo:.0%}-{hi:.0%}"), "n": len(g),
                    "expected": float(np.mean([p["confidence"] for p in g])) if g else None,
                    "actual": (sum(p["correct"] for p in g) / len(g)) if g else None})
    out["calibration"] = cal
    reg = {}
    for p in res:
        r = reg.setdefault(p.get("regime") or "Unknown", {"n": 0, "hits": 0, "ex": []})
        r["n"] += 1
        r["hits"] += int(p["correct"])
        r["ex"].append(p["excess"])
    out["by_regime"] = [{"regime": k, "n": v["n"], "hit_rate": v["hits"] / v["n"], "avg_excess": float(np.mean(v["ex"]))}
                        for k, v in sorted(reg.items())]
    causes = {}
    for p in res:
        if not p["correct"]:
            causes[p.get("cause", "Unknown")] = causes.get(p.get("cause", "Unknown"), 0) + 1
    out["mistake_causes"] = sorted([{"cause": k, "n": v} for k, v in causes.items()], key=lambda x: -x["n"])
    # suggestions, only with enough evidence
    sug = []
    need = config.MIN_SAMPLE_FOR_SUGGESTION
    if n < need:
        sug.append(f"Not enough evidence yet: {n} of {need} resolved predictions needed before any rule change is suggested.")
    else:
        if out["hit_rate"] < 0.45:
            sug.append(f"Hit rate is {out['hit_rate']:.0%} over {n} calls, below a coin flip. Review this role's entry rules.")
        for r in out["by_regime"]:
            if r["n"] >= need and r["hit_rate"] < 0.40:
                sug.append(f"In '{r['regime']}' markets it was right only {r['hit_rate']:.0%} of {r['n']} times. Consider pausing new buys in that regime.")
        for c in cal:
            if c["n"] >= 15 and c["actual"] is not None and c["expected"] - c["actual"] > 0.10:
                sug.append(f"Overconfident: calls at {c['range']} confidence came true only {c['actual']:.0%} of the time. Lower its confidence.")
        if causes and max(causes.values()) >= max(5, 0.4 * (n - sum(p['correct'] for p in res))):
            top = max(causes, key=causes.get)
            sug.append(f"Most misses share one cause: '{top}'. A rule targeting this is worth testing on held-out data.")
        if len(sug) == 0:
            sug.append("No change suggested: results are within normal ranges for this sample size.")
    out["suggestions"] = sug
    return out


_LC = None
def _last_closes():
    """Latest saved close per ticker (for estimating share counts on planned buys)."""
    global _LC
    if _LC is None:
        _LC = {}
        try:
            import pandas as _pd
            p = config.HISTORY_DIR / "close_pit.csv"
            if p.exists():
                df = _pd.read_csv(p).sort_values("date")
                _LC = df.groupby("ticker")["close"].last().to_dict()
        except Exception:
            _LC = {}
    return _LC


def build_site(states, bench, live_start, md, out_dir=None, notes=None, write_macro=True):
    out_dir = out_dir or config.SITE_DATA_DIR
    (out_dir / "models").mkdir(parents=True, exist_ok=True)
    beq = _series(bench["equity"])
    models = []
    for mid, s in states.items():
        prof = config.profile_by_id(s["profile"])
        m = model_metrics(s, beq, live_start)
        lr = learning(s["predictions"])
        eq = s["equity"]
        models.append({"id": mid, "role": s["role"], "role_name": config.ROLES[s["role"]]["name"],
                       "profile": s["profile"], "profile_name": prof.name, "metrics": m,
                       "hit_rate": lr["hit_rate"], "resolved": lr["resolved"],
                       "params_version": s.get("params_version", "default"),
                       "equity": [[e[0], e[1]] for e in eq]})
        for po in (s.get("tracking") or {}).get("pending_orders", []):
            o = next((x for x in s.get("pending", []) if x["ticker"].replace(".AX", "") == po["code"] and x["side"] == po["side"]), None)
            if o:   # full reasoning for the trade-plan page
                for k in ("checks", "links", "regime", "reason_type", "decided_on", "score"):
                    if o.get(k) is not None:
                        po[k] = o[k]
            pos = s.get("positions", {}).get(po["code"] + ".AX")
            if po["side"] == "sell" and pos:
                po["avg_price"], po["entry_date"] = pos.get("avg_price"), pos.get("entry_date")
                po["thesis"] = pos.get("thesis")
            if po.get("amount") is not None:
                continue
            o = next((x for x in s.get("pending", []) if x["ticker"].replace(".AX", "") == po["code"] and x["side"] == po["side"]), None)
            if po["side"] == "buy" and o:
                po["amount"] = round(o.get("target_value", 0), 2)
                px = _last_closes().get(o["ticker"])
                if px:
                    po["last_close"] = round(px, 4)
                    po["est_shares"] = int(po["amount"] // (px * (1 + config.SLIPPAGE)))
            elif po["side"] == "sell":
                pos = s.get("positions", {}).get(po["code"] + ".AX")
                h = next((x for x in (s.get("tracking") or {}).get("holdings", []) if x.get("code") == po["code"]), None)
                if pos:
                    po["shares"] = pos["shares"]
                    if h and h.get("last"):
                        po["amount"], po["last_close"] = round(pos["shares"] * h["last"], 2), h["last"]
        detail = {k: s.get(k) for k in ("id", "role", "profile", "cash", "txns", "reviews", "skipped", "tracking", "fees_paid",
                                         "slippage_paid", "interest_earned", "params_version", "rules_log")}
        from . import signals, params as pstore
        detail["rules"] = [{"key": k, "label": pstore.LABELS.get(k, k), "value": v,
                            "default": signals.params_for(s["role"]).get(k)}
                           for k, v in signals.params_for(s["role"], s.get("params")).items()]
        detail["predictions"] = s["predictions"][-400:]
        detail["metrics"] = m
        detail["learning"] = lr
        detail["role_info"] = config.ROLES[s["role"]]
        detail["profile_info"] = prof.__dict__
        (out_dir / "models" / f"{mid}.json").write_text(json.dumps(detail, default=str))
    bm = period_returns(beq, live_start)
    # ASX 200 price index (what Google and news sites quote: no dividends), same dates
    price_index = []
    ic = getattr(md, "index_close", None)
    if ic is not None and len(bench["equity"]):
        vals = {(d.date().isoformat() if hasattr(d, "date") else str(d)): v for d, v in ic.dropna().items()}
        last = None
        for d, _ in bench["equity"]:
            last = vals.get(d, last)
            if last is not None:
                price_index.append([d, round(float(last), 2)])
    else:
        try:
            price_index = json.loads((out_dir / "summary.json").read_text())["benchmark"].get("price_index", [])
        except Exception:
            price_index = []
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "data_source": md.source, "live_start": live_start,
        "first_date": bench["equity"][0][0] if bench["equity"] else None,
        "last_date": bench["equity"][-1][0] if bench["equity"] else None,
        "start_cash": config.START_CASH, "brokerage": config.BROKERAGE, "slippage": config.SLIPPAGE,
        "horizon": config.PREDICTION_HORIZON,
        "benchmark": {"name": "ASX 200 ETF (STW), bought and held", "returns": bm,
                      "max_drawdown": max_drawdown(beq), "equity": bench["equity"],
                      "includes_dividends": True, "price_index": price_index,
                      "price_index_name": "S&P/ASX 200 price index (points, no dividends)",
                      "volatility": volatility(beq)},
        "roles": config.ROLES, "profiles": [p.__dict__ for p in config.PROFILES],
        "models": models, "notes": notes or [],
        "fundamentals_asof": md.fundamentals_asof,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, default=str))
    if write_macro:
        (out_dir / "macro.json").write_text(json.dumps(md.macro or {}, default=str))
