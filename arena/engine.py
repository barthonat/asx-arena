"""Paper-trading engine. Each model:
  1. decides after the close of day d (stops, thesis breaks, reviews),
  2. fills those orders at the open of day d+1 (with slippage and $2 brokerage),
  3. writes down every decision with its checks, links and a dated prediction.
"""
from __future__ import annotations

import math
from datetime import timedelta
from urllib.parse import quote

import numpy as np
import pandas as pd

from . import config, signals
from .marketdata import MarketData


def new_state(model_id):
    role, pid = model_id.split("-")
    return {
        "id": model_id, "role": role, "profile": pid, "cash": config.START_CASH,
        "positions": {}, "pending": [], "equity": [], "txns": [], "predictions": [],
        "reviews": [], "skipped": [], "last_review_idx_date": None, "last_date": None,
        "fees_paid": 0.0, "tracking": {},
    }


def new_benchmark():
    return {"id": "benchmark", "cash": config.START_CASH, "shares": 0, "equity": [], "last_date": None}


# ----------------------------------------------------------------------------
def links_for(md: MarketData, t, day: pd.Timestamp):
    code = md.code(t)
    d0 = (day - timedelta(days=30)).date().isoformat()
    d_news = (day - timedelta(days=10)).date().isoformat()
    dd = day.date().isoformat()
    out = []
    anns = [a for a in md.announcements.get(t, []) if d0 <= a["date"] <= dd]
    anns.sort(key=lambda a: (not a.get("price_sensitive"), a["date"]), reverse=False)
    for a in anns[:5]:
        out.append({"kind": "ASX announcement", "date": a["date"], "title": a["headline"], "url": a["url"],
                    "price_sensitive": a.get("price_sensitive", False)})
    for n in [n for n in md.news.get(t, []) if d_news <= n.get("date", "") <= dd][:4]:
        out.append({"kind": "News", "date": n["date"], "title": n["title"], "url": n["url"], "source": n.get("source", "")})
    q = quote(f'"{md.name(t)}" ASX after:{(day - timedelta(days=7)).date()} before:{(day + timedelta(days=1)).date()}')
    out.append({"kind": "News search", "date": dd, "title": f"News about {md.name(t)} in the week to {dd}",
                "url": f"https://news.google.com/search?q={q}&hl=en-AU&gl=AU&ceid=AU:en"})
    out.append({"kind": "Company page", "date": "", "title": f"{code} on Market Index (announcements, short interest)",
                "url": f"https://www.marketindex.com.au/asx/{code.lower()}"})
    return out


class Arena:
    def __init__(self, md: MarketData, live_start: str):
        self.md = md
        self.F = signals.Features(md)
        self.dates = md.dates
        self.live_start = live_start
        self._cache = {}

    # ------------------------------------------------------------------
    def scores(self, role, i, top_n):
        key = (role, i, top_n)
        if key not in self._cache:
            uni = self.F.universe(i, top_n)
            res = signals.SCORERS[role](self.F, i, uni)
            self._cache = {k: v for k, v in self._cache.items() if k[1] >= i - 1}
            self._cache[key] = (uni, res)
        return self._cache[key]

    def phase(self, day):
        return "replay" if day < self.live_start else "live"

    def px(self, frame, t, i):
        v = frame[t].iloc[i]
        return None if pd.isna(v) else float(v)

    def last_close(self, t, i):
        s = self.md.close[t].iloc[: i + 1].dropna()
        return float(s.iloc[-1]) if len(s) else 0.0

    # ------------------------------------------------------------------
    def step_benchmark(self, b, i):
        day = self.dates[i].date().isoformat()
        if b["shares"] == 0:
            o = self.md.bench_open.iloc[i]
            if not pd.isna(o):
                px = float(o) * (1 + config.SLIPPAGE)
                b["shares"] = int((b["cash"] - config.BROKERAGE) // px)
                b["cash"] -= b["shares"] * px + config.BROKERAGE
        c = self.md.bench_close.iloc[: i + 1].dropna().iloc[-1]
        b["equity"].append([day, round(b["cash"] + b["shares"] * float(c), 2)])
        b["last_date"] = day

    # ------------------------------------------------------------------
    def execute(self, s, i):
        md, day = self.md, self.dates[i]
        dstr = day.date().isoformat()
        keep = []
        for o in sorted(s["pending"], key=lambda o: o["side"] != "sell"):
            t = o["ticker"]
            op = self.px(md.open, t, i)
            if op is None:
                if int(self.dates.searchsorted(pd.Timestamp(o["decided_on"]))) + config.ORDER_EXPIRY_DAYS <= i:
                    s["skipped"].append({"date": dstr, "ticker": t, "side": o["side"], "why": "No trading for 3 days; order cancelled."})
                else:
                    keep.append(o)
                continue
            if o["side"] == "sell":
                pos = s["positions"].pop(t, None)
                if not pos:
                    continue
                fill = op * (1 - config.SLIPPAGE)
                proceeds = pos["shares"] * fill - config.BROKERAGE
                s["cash"] += proceeds
                s["fees_paid"] += config.BROKERAGE
                pnl = proceeds - pos["cost"]
                held = (day - pd.Timestamp(pos["entry_date"])).days
                txn = {**self._txn_base(s, o, dstr, fill, pos["shares"]),
                       "pnl": round(pnl, 2), "pnl_pct": round(pnl / pos["cost"], 4), "days_held": held,
                       "entry_date": pos["entry_date"], "entry_price": pos["avg_price"], "buy_id": pos.get("buy_id")}
                s["txns"].append(txn)
                for p in s["predictions"]:
                    if p["id"] == pos.get("prediction_id") and p["status"] == "open":
                        p["exit_reason"] = o["reason_type"]
            else:
                fill = op * (1 + config.SLIPPAGE)
                budget = min(o["target_value"], s["cash"] - config.BROKERAGE)
                shares = int(budget // fill) if budget > 0 else 0
                if shares * fill < config.MIN_FIRST_PARCEL:
                    s["skipped"].append({"date": dstr, "ticker": t, "side": "buy",
                                         "why": f"Not enough cash for the $500 ASX minimum parcel (had ${budget:,.0f})."})
                    continue
                cost = shares * fill + config.BROKERAGE
                s["cash"] -= cost
                s["fees_paid"] += config.BROKERAGE
                txn = self._txn_base(s, o, dstr, fill, shares)
                s["txns"].append(txn)
                pred = self._prediction(s, o, i, fill, txn["id"])
                s["predictions"].append(pred)
                s["positions"][t] = {"shares": shares, "avg_price": round(fill, 4), "cost": round(cost, 2),
                                     "entry_date": dstr, "high": fill, "buy_id": txn["id"],
                                     "prediction_id": pred["id"], "event_low": o.get("event_low"),
                                     "thesis": o["summary"]}
        s["pending"] = keep

    def _txn_base(self, s, o, dstr, fill, shares):
        n = len(s["txns"]) + 1
        return {
            "id": f"{s['id']}-{n}", "date": dstr, "decided_on": o["decided_on"], "phase": self.phase(dstr),
            "side": o["side"], "ticker": o["ticker"], "code": self.md.code(o["ticker"]), "name": self.md.name(o["ticker"]),
            "shares": shares, "price": round(fill, 4), "value": round(shares * fill, 2), "fees": config.BROKERAGE,
            "reason_type": o["reason_type"], "summary": o["summary"], "checks": o.get("checks", []),
            "links": o.get("links", []), "regime": o.get("regime", ""),
        }

    def _prediction(self, s, o, i, fill, txn_id):
        # Confidence is learned: start from this model's own track record
        # (shrunk towards 55% until there is evidence), nudged by today's score.
        res = [p for p in s["predictions"] if p["status"] == "resolved"]
        hits = sum(p["correct"] for p in res)
        prior = (hits + 0.55 * 10) / (len(res) + 10)
        score = max(0.0, min(1.0, o.get("score", 0.5)))
        conf = round(max(0.35, min(0.80, prior + 0.06 * (score - 0.5))), 3)
        end_i = min(i + config.PREDICTION_HORIZON, 10 ** 9)
        return {
            "id": f"P-{txn_id}", "model": s["id"], "role": s["role"], "profile": s["profile"],
            "ticker": o["ticker"], "code": self.md.code(o["ticker"]), "name": self.md.name(o["ticker"]),
            "made_on": self.dates[i].date().isoformat(), "phase": self.phase(self.dates[i].date().isoformat()),
            "claim": f"{self.md.code(o['ticker'])} beats the ASX 200 ETF over the next {config.PREDICTION_HORIZON} trading days (about 3 months)",
            "confidence": conf, "entry_price": round(fill, 4),
            "bench_entry": float(self.md.bench_open.iloc[i]) if not pd.isna(self.md.bench_open.iloc[i]) else float(self.md.bench_close.iloc[i - 1]),
            "entry_idx_date": self.dates[i].date().isoformat(), "regime": o.get("regime", ""),
            "status": "open", "exit_reason": None,
        }

    # ------------------------------------------------------------------
    def resolve_predictions(self, s, i):
        md = self.md
        for p in s["predictions"]:
            if p["status"] != "open":
                continue
            j = int(self.dates.searchsorted(pd.Timestamp(p["entry_idx_date"])))
            if i - j < config.PREDICTION_HORIZON:
                continue
            c = self.last_close(p["ticker"], i)
            b = float(md.bench_close.iloc[: i + 1].dropna().iloc[-1])
            stock_r = c / p["entry_price"] - 1
            bench_r = b / p["bench_entry"] - 1
            ex = stock_r - bench_r
            p.update({"status": "resolved", "resolved_on": self.dates[i].date().isoformat(),
                      "stock_return": round(stock_r, 4), "bench_return": round(bench_r, 4),
                      "excess": round(ex, 4), "correct": bool(ex > 0)})
            if not p["correct"]:
                if bench_r < -0.05:
                    cause = "Market fell sharply (macro shock)"
                elif p.get("exit_reason") == "stop":
                    cause = "Stopped out: price fell through the trailing stop"
                elif p.get("exit_reason") == "thesis":
                    cause = "Thesis broke before the 3 months were up"
                elif stock_r < -0.15:
                    cause = "Large stock-specific fall"
                else:
                    cause = "Lagged the market without a clear trigger"
                p["cause"] = cause

    # ------------------------------------------------------------------
    def decide(self, s, i):
        md, F = self.md, self.F
        prof = config.profile_by_id(s["profile"])
        role = s["role"]
        day = self.dates[i]
        dstr = day.date().isoformat()
        regime = F.regime(i)
        C = md.close.iloc[i]
        selling = set()
        orders = []

        # 1. daily risk checks on holdings
        for t, pos in s["positions"].items():
            c = C.get(t)
            if c is None or pd.isna(c):
                continue
            pos["high"] = max(pos["high"], float(c))
            stop = pos["high"] * (1 - prof.trailing_stop)
            pos["stop"] = round(stop, 4)
            if c < stop:
                orders.append(self._sell(t, i, "stop",
                                         f"Trailing stop hit: closed at ${c:.2f}, more than {prof.trailing_stop:.0%} below its high since purchase (${pos['high']:.2f}). The {prof.name} profile cuts losses at this level.",
                                         regime))
                selling.add(t)
                continue
            br = signals.thesis_break(role, F, i, t, pos)
            if br:
                orders.append(self._sell(t, i, "thesis", br + " That was part of the reason for owning it, so the model sells.", regime))
                selling.add(t)

        # 2. periodic review
        last = s.get("last_review_idx_date")
        due = last is None or i - self.dates.get_loc(pd.Timestamp(last)) >= prof.rebalance_every
        uni, res = self.scores(role, i, prof.universe_top)
        eligible = sorted([t for t in uni if res[t]["eligible"]], key=lambda t: -res[t]["score"])
        rank = {t: k + 1 for k, t in enumerate(eligible)}
        if due:
            s["last_review_idx_date"] = dstr
            for t in list(s["positions"]):
                if t in selling:
                    continue
                r = res.get(t)
                if r is None or not r["eligible"]:
                    failed = [c["name"] for c in (r or {}).get("checks", []) if c["pass"] is False]
                    why = ("No longer passes: " + "; ".join(failed)) if failed else "Dropped out of this profile's stock universe (size or liquidity)."
                    o = self._sell(t, i, "review", why + ".", regime)
                    o["checks"] = (r or {}).get("checks", [])
                    orders.append(o)
                    selling.add(t)

            equity = s["cash"] + sum(p["shares"] * self.last_close(t, i) for t, p in s["positions"].items())
            kept = {t: p for t, p in s["positions"].items() if t not in selling}
            kept_value = sum(p["shares"] * self.last_close(t, i) for t, p in kept.items())
            cap = 1.0 if F.market_up(i) else prof.max_invested_downtrend
            if s.get("risk_off_until") and dstr <= s["risk_off_until"]:
                cap = min(cap, prof.max_invested_downtrend)
            blocked = {t for t, until in s.get("blocked", {}).items() if dstr <= until}
            room = equity * cap - kept_value
            slots = prof.max_positions - len(kept)
            target = equity * min(prof.max_weight, 1.0 / prof.max_positions)
            sector_val = {}
            for t, p in kept.items():
                sec = md.sectors.get(t, "Unknown")
                sector_val[sec] = sector_val.get(sec, 0) + p["shares"] * self.last_close(t, i)
            for t in eligible:
                if slots <= 0 or room < config.MIN_FIRST_PARCEL:
                    break
                if t in kept or t in blocked:
                    continue
                sec = md.sectors.get(t, "Unknown")
                size = min(target, room)
                if sector_val.get(sec, 0) + size > equity * prof.sector_cap:
                    continue
                r = res[t]
                summary = (f"Passed every {config.ROLES[role]['name']} check and ranked #{rank[t]} of {len(eligible)} qualifying stocks "
                           f"(out of {len(uni)} reviewed). Market: {regime}"
                           + ("" if cap == 1.0 else f", so this profile keeps up to {1 - cap:.0%} in cash") + ".")
                o = {"side": "buy", "ticker": t, "decided_on": dstr, "reason_type": "entry", "summary": summary,
                     "checks": r["checks"], "links": links_for(md, t, day), "target_value": round(size, 2),
                     "score": r["score"], "regime": regime,
                     "event_low": (r.get("facts") or {}).get("event_low")}
                orders.append(o)
                sector_val[sec] = sector_val.get(sec, 0) + size
                room -= size
                slots -= 1
            s["reviews"].append({"date": dstr, "regime": regime, "reviewed": len(uni), "qualifying": len(eligible),
                                 "top": [{"code": md.code(t), "score": round(res[t]["score"], 3)} for t in eligible[:10]]})
            s["reviews"] = s["reviews"][-150:]

        s["pending"].extend(orders)
        self._tracking(s, i, uni, res, eligible, rank, regime, prof, due)

    def _sell(self, t, i, kind, why, regime):
        day = self.dates[i]
        return {"side": "sell", "ticker": t, "decided_on": day.date().isoformat(), "reason_type": kind,
                "summary": why, "checks": [], "links": links_for(self.md, t, day), "regime": regime}

    def _tracking(self, s, i, uni, res, eligible, rank, regime, prof, reviewed_today):
        md = self.md
        day = self.dates[i]
        nxt = prof.rebalance_every - (i - self.dates.get_loc(pd.Timestamp(s["last_review_idx_date"])))
        holdings = []
        for t, p in s["positions"].items():
            c = self.last_close(t, i)
            r = res.get(t, {})
            holdings.append({
                "ticker": t, "code": md.code(t), "name": md.name(t), "sector": md.sectors.get(t, ""), "shares": p["shares"],
                "avg_price": p["avg_price"], "last": round(c, 4), "value": round(p["shares"] * c, 2),
                "pnl_pct": round(c / p["avg_price"] - 1, 4), "entry_date": p["entry_date"],
                "stop": p.get("stop"), "thesis": p.get("thesis", ""), "checks": r.get("checks", []),
                "still_qualifies": bool(r.get("eligible")) if r else None,
                "pending_sell": any(o["ticker"] == t and o["side"] == "sell" for o in s["pending"]),
                "links": links_for(md, t, day)[:4],
            })
        watch = []
        for t in [x for x in eligible if x not in s["positions"]][:8]:
            watch.append({"code": md.code(t), "name": md.name(t), "rank": rank[t], "score": round(res[t]["score"], 3),
                          "checks": res[t]["checks"], "status": "Qualifies; waiting for a slot or the next review",
                          "links": links_for(md, t, day)[:3]})
        near = []
        for t in sorted([x for x in uni if not res[x]["eligible"] and x not in s["positions"]], key=lambda x: -res[x]["score"]):
            fails = [c for c in res[t]["checks"] if c["pass"] is False]
            if len(fails) == 1:
                near.append({"code": md.code(t), "name": md.name(t), "missing": fails[0]["name"], "value": fails[0]["value"]})
            if len(near) >= 6:
                break
        pend = [{"side": o["side"], "code": md.code(o["ticker"]), "name": md.name(o["ticker"]), "summary": o["summary"]}
                for o in s["pending"]]
        s["tracking"] = {"date": day.date().isoformat(), "regime": regime, "next_review_in_days": max(int(nxt), 0),
                         "reviewed_today": reviewed_today, "holdings": holdings, "watchlist": watch,
                         "near_misses": near, "pending_orders": pend, "universe_size": len(uni),
                         "qualifying": len(eligible)}

    def mark(self, s, i):
        eq = s["cash"] + sum(p["shares"] * self.last_close(t, i) for t, p in s["positions"].items())
        s["equity"].append([self.dates[i].date().isoformat(), round(eq, 2), round(s["cash"], 2)])

    # ------------------------------------------------------------------
    def run(self, states, bench, start_i, end_i):
        """Process trading days start_i..end_i inclusive."""
        for i in range(start_i, end_i + 1):
            for s in states.values():
                self.execute(s, i)
                self.mark(s, i)
                self.resolve_predictions(s, i)
                self.decide(s, i)
                s["last_date"] = self.dates[i].date().isoformat()
            self.step_benchmark(bench, i)
