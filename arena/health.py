"""Model health: a daily, rule-by-rule review of what the models actually did.

It only reports facts and flags; it never changes a rule. Run after every evening check for both modes.
Expectations come from the replay (the history test of the same rules), so live results can be compared
with what the rules promised.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date

from . import config

log = logging.getLogger("arena.health")

EXIT_NAMES = {"stop": "Safety sell (trailing stop)", "thesis": "Reason for owning it broke",
              "review": "Dropped at a review", "news": "Sold on news"}
QUICK_DAYS = 7          # calendar days: a buy that's sold within about a trading week
MIN_N = 8               # closed trades needed before comparing live with history


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def closed_trades(s: dict) -> list[dict]:
    """Pair each sell with the buy that opened the holding: gain or loss after brokerage both ways."""
    open_buy, out = {}, []
    for t in s["txns"]:
        if t["side"] == "buy":
            if t["ticker"] in open_buy:          # added to a holding: merge into one cost base
                b = open_buy[t["ticker"]]
                b["cost"] += t["value"] + t["fees"]
            else:
                open_buy[t["ticker"]] = {"cost": t["value"] + t["fees"], "date": t["date"], "phase": t.get("phase"),
                                         "reason": t.get("reason_type", "entry")}
        else:
            b = open_buy.pop(t["ticker"], None)
            if not b:
                continue
            pnl = t["value"] - t["fees"] - b["cost"]
            out.append({"code": t.get("code", t["ticker"].split(".")[0]), "name": t.get("name", ""),
                        "bought": b["date"], "sold": t["date"], "days": _days(b["date"], t["date"]),
                        "exit": t.get("reason_type", "stop"), "pnl": round(pnl, 2), "pct": round(pnl / b["cost"], 4),
                        "phase": "live" if t.get("phase") == "live" else "replay", "id": t.get("id")})
    return out


def _stats(trades: list[dict]) -> dict:
    n = len(trades)
    if not n:
        return {"n": 0}
    wins = [t for t in trades if t["pnl"] > 0]
    quick = [t for t in trades if t["days"] <= QUICK_DAYS]
    gains = sum(t["pnl"] for t in wins)
    losses = -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    return {"n": n, "win_rate": round(len(wins) / n, 3), "avg_pct": round(sum(t["pct"] for t in trades) / n, 4),
            "total": round(sum(t["pnl"] for t in trades), 2),
            "avg_win_pct": round(sum(t["pct"] for t in wins) / len(wins), 4) if wins else None,
            "avg_loss_pct": round(sum(t["pct"] for t in trades if t["pnl"] <= 0) / max(1, n - len(wins)), 4) if n > len(wins) else None,
            "profit_factor": round(gains / losses, 2) if losses > 0 else None,
            "quick_n": len(quick), "quick_win_rate": round(sum(t["pnl"] > 0 for t in quick) / len(quick), 3) if quick else None,
            "quick_total": round(sum(t["pnl"] for t in quick), 2)}


def _drawdown(eq: list) -> float:
    peak, worst = None, 0.0
    for row in eq:
        v = row[1]
        peak = v if peak is None or v > peak else peak
        worst = min(worst, v / peak - 1)
    return round(worst, 4)


def _predictions(s: dict, phase: str) -> dict:
    ps = [p for p in s.get("predictions", []) if p.get("status") == "resolved" and (p.get("phase") == phase)]
    if not ps:
        return {"n": 0}
    hit = sum(1 for p in ps if p.get("correct"))
    conf = sum(p.get("confidence", 0) for p in ps) / len(ps)
    return {"n": len(ps), "hit_rate": round(hit / len(ps), 3), "avg_confidence": round(conf, 3)}


def build(states: dict, bench: dict, live_start: str, out_path, ref_states: dict | None = None, mode: str = "record"):
    """ref_states: where the history expectation comes from (the track record's replay of the same rules)."""
    ref_states = ref_states or states
    models, rules = [], defaultdict(list)
    for mid, s in states.items():
        trades = closed_trades(s)
        live = [t for t in trades if t["phase"] == "live" or t["sold"] >= live_start]
        hist = [t for t in closed_trades(ref_states.get(mid, s)) if t["phase"] == "replay" and t["sold"] < live_start]
        for t in live:
            rules[(s["role"], t["exit"])].append(t)
        eq = s.get("equity", [])
        live_eq = [e for e in eq if e[0] >= live_start]
        ref_eq = [e for e in ref_states.get(mid, s).get("equity", []) if e[0] < live_start]
        L, H = _stats(live), _stats(hist)
        flags = []
        if L["n"] >= MIN_N and H["n"] >= MIN_N:
            if L["win_rate"] < H["win_rate"] - 0.15:
                flags.append(f"Winning {L['win_rate']:.0%} of sales live vs {H['win_rate']:.0%} in its history test.")
            if (L.get("avg_pct") or 0) < (H.get("avg_pct") or 0) - 0.03:
                flags.append(f"Average sale {L['avg_pct']:+.1%} live vs {H['avg_pct']:+.1%} in history.")
        if L.get("quick_n", 0) >= 4 and (L.get("quick_win_rate") or 0) < 0.3:
            flags.append(f"{L['quick_n']} quick in-and-out trades (sold within a week), only {L['quick_win_rate']:.0%} at a profit "
                         f"({L['quick_total']:+,.0f}).")
        dd_live, dd_hist = _drawdown(live_eq), _drawdown(ref_eq)
        if live_eq and dd_live < dd_hist - 0.02:
            flags.append(f"Worst fall live {dd_live:.0%} is deeper than anything in its history test ({dd_hist:.0%}).")
        pl, ph = _predictions(s, "live"), _predictions(ref_states.get(mid, s), "replay")
        if pl["n"] >= MIN_N and ph["n"] >= MIN_N and pl["hit_rate"] < ph["hit_rate"] - 0.15:
            flags.append(f"Its ‘beats the index’ predictions come true {pl['hit_rate']:.0%} of the time live vs {ph['hit_rate']:.0%} in history.")
        ret_live = (live_eq[-1][1] / live_eq[0][1] - 1) if len(live_eq) > 1 else None
        models.append({"id": mid, "role": s["role"], "profile": s["profile"], "rules_version": s.get("params_version", "default"),
                       "live": L, "history": H, "live_return": round(ret_live, 4) if ret_live is not None else None,
                       "dd_live": dd_live, "dd_history": dd_hist, "pred_live": pl, "pred_history": ph,
                       "flags": flags, "status": "watch" if flags else ("ok" if L["n"] >= MIN_N else "early"),
                       "recent": sorted(live, key=lambda t: t["sold"], reverse=True)[:8],
                       "skipped": [x for x in s.get("skipped", []) if x.get("date", "") >= live_start][-6:]})
    # per rule, across every risk level of a style: the place where patterns show up first
    hist_rules = defaultdict(list)
    for mid, s in ref_states.items():
        for t in closed_trades(s):
            if t["phase"] == "replay" and t["sold"] < live_start:
                hist_rules[(s["role"], t["exit"])].append(t)
    rule_rows = []
    for key in sorted(set(rules) | set(hist_rules)):
        role, ex = key
        rule_rows.append({"role": role, "style": config.ROLES[role]["name"], "exit": ex, "exit_name": EXIT_NAMES.get(ex, ex),
                          "live": _stats(rules.get(key, [])), "history": _stats(hist_rules.get(key, []))})
    be = [e for e in (bench or {}).get("equity", []) if e[0] >= live_start]
    out = {"mode": mode, "live_start": live_start, "as_of": max((s.get("last_date") or "") for s in states.values()),
           "index_return_live": round(be[-1][1] / be[0][1] - 1, 4) if len(be) > 1 else None,
           "min_n": MIN_N, "quick_days": QUICK_DAYS, "models": models, "rules": rule_rows,
           "watch": sum(1 for m in models if m["flags"])}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, default=str))
    log.info("Model health (%s): %d models, %d to watch", mode, len(models), out["watch"])
    return out
