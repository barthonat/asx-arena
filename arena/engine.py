"""Paper-trading engine. Each model:
  1. decides after the close of day d (stops, thesis breaks, reviews),
  2. fills those orders at the open of day d+1 (with slippage and $2 brokerage),
  3. earns interest on cash at the RBA cash rate,
  4. writes down every decision with its checks, links and a dated prediction.

fast=True skips explanations, links, tracking and predictions; training uses it
to test many rule settings over several years.
"""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote

import numpy as np
import pandas as pd

from . import config, signals
import logging
log = logging.getLogger("arena.engine")
from .marketdata import MarketData


def new_state(model_id, params=None, version=None):
    role, pid = model_id.split("-")
    return {
        "id": model_id, "role": role, "profile": pid, "cash": config.START_CASH,
        "positions": {}, "pending": [], "equity": [], "txns": [], "predictions": [],
        "reviews": [], "skipped": [], "last_review_idx_date": None, "last_date": None,
        "fees_paid": 0.0, "slippage_paid": 0.0, "interest_earned": 0.0, "tracking": {},
        "params": params or {}, "params_version": version or "default",
    }


def new_benchmark():
    return {"id": "benchmark", "cash": config.START_CASH, "shares": 0, "equity": [], "last_date": None}


def links_for(md: MarketData, t, day: pd.Timestamp):
    code = md.code(t)
    d0 = (day - timedelta(days=30)).date().isoformat()
    d_news = (day - timedelta(days=10)).date().isoformat()
    dd = day.date().isoformat()
    out = []
    anns = [a for a in md.announcements.get(t, []) if d0 <= a["date"] <= dd]
    anns.sort(key=lambda a: (not a.get("price_sensitive"), a["date"]))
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
    def __init__(self, md: MarketData, live_start: str, fast=False, features=None):
        self.md = md
        self.F = features or signals.Features(md)
        self.dates = md.dates
        self.live_start = live_start
        self.fast = fast
        self._cache = {}
        self._rate = {}
        self.gap_skip = dict(config.GAP_SKIP)

    # ------------------------------------------------------------------
    def P(self, s):
        return signals.params_for(s["role"], s.get("params"))

    def scores(self, role, i, top_n, P):
        key = (role, i, top_n, tuple(sorted((k, v) for k, v in P.items() if k in signals.DEFAULTS[role])))
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache = {k: v for k, v in self._cache.items() if k[1] >= i}
            self._cache[key] = signals.Scores(self.F, role, i, self.F.universe(i, top_n), P)
        return self._cache[key]

    def phase(self, day):
        return "replay" if day < self.live_start else "live"

    def price(self, t, i):
        return float(self.F.Cf[i, self.F.col[t]]) if t in self.F.col else 0.0

    def rate(self, i):
        if i not in self._rate:
            self._rate[i] = self.md.cash_rate_on(self.dates[i])
        return self._rate[i]

    # ------------------------------------------------------------------
    def step_benchmark(self, b, i):
        day = self.dates[i].date().isoformat()
        if b["shares"] == 0:
            o = self.F.BO[i]
            if not np.isnan(o):
                px = float(o) * (1 + config.SLIPPAGE)
                b["shares"] = int((b["cash"] - config.BROKERAGE) // px)
                b["cash"] -= b["shares"] * px + config.BROKERAGE
        c = self.F.B[i]
        b["equity"].append([day, round(b["cash"] + b["shares"] * float(c), 2)])
        b["last_date"] = day

    # ------------------------------------------------------------------
    def accrue_interest(self, s, i):
        if i == 0 or s["cash"] <= 0 or not s["equity"]:
            return
        days = (self.dates[i] - self.dates[i - 1]).days
        r = self.rate(i - 1)
        if r > 0 and days > 0:
            amt = s["cash"] * r / 100.0 * days / 365.0
            s["cash"] += amt
            s["interest_earned"] = s.get("interest_earned", 0.0) + amt

    def execute(self, s, i):
        F, day = self.F, self.dates[i]
        dstr = day.date().isoformat()
        keep = []
        for o in sorted(s["pending"], key=lambda o: o["side"] != "sell"):
            t = o["ticker"]
            j = F.col.get(t)
            op = None if j is None or np.isnan(F.O[i, j]) else float(F.O[i, j])
            if op is None:
                if int(self.dates.searchsorted(pd.Timestamp(o["decided_on"]))) + config.ORDER_EXPIRY_DAYS <= i:
                    if not self.fast:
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
                s["slippage_paid"] = s.get("slippage_paid", 0.0) + pos["shares"] * op * config.SLIPPAGE
                pnl = proceeds - pos["cost"]
                txn = {**self._txn_base(s, o, dstr, fill, pos["shares"]),
                       "pnl": round(pnl, 2), "pnl_pct": round(pnl / pos["cost"], 4),
                       "days_held": (day - pd.Timestamp(pos["entry_date"])).days,
                       "entry_date": pos["entry_date"], "entry_price": pos["avg_price"], "buy_id": pos.get("buy_id")}
                s["txns"].append(txn)
                for p in s["predictions"]:
                    if p["id"] == pos.get("prediction_id") and p["status"] == "open":
                        p["exit_reason"] = o["reason_type"]
            else:
                cap = self.gap_skip.get(s["role"])
                prev = float(F.C[i - 1, j]) if i > 0 and not np.isnan(F.C[i - 1, j]) else None
                if cap is not None and prev and op > prev * (1 + cap):
                    s.setdefault("recheck", {})[t] = o["target_value"]
                    s["gap_skips"] = s.get("gap_skips", 0) + 1
                    if not self.fast:
                        s["skipped"].append({"date": dstr, "ticker": t, "side": "buy", "gap": round(op / prev - 1, 4),
                                             "open": round(op, 4), "prev_close": round(prev, 4),
                                             "why": f"Opened at ${op:.2f}, {op / prev - 1:.0%} above the ${prev:.2f} close it was planned on. "
                                                    f"The price-jumped rule skips buys that open more than {cap:.0%} higher; it re-checks the stock tonight."})
                    continue
                fill = op * (1 + config.SLIPPAGE)
                budget = min(o["target_value"], s["cash"] - config.BROKERAGE)
                shares = int(budget // fill) if budget > 0 else 0
                if shares * fill < config.MIN_FIRST_PARCEL:
                    if not self.fast:
                        s["skipped"].append({"date": dstr, "ticker": t, "side": "buy",
                                             "why": f"Not enough cash for the $500 ASX minimum parcel (had ${budget:,.0f})."})
                    continue
                cost = shares * fill + config.BROKERAGE
                s["cash"] -= cost
                s["fees_paid"] += config.BROKERAGE
                s["slippage_paid"] = s.get("slippage_paid", 0.0) + shares * op * config.SLIPPAGE
                txn = self._txn_base(s, o, dstr, fill, shares)
                s["txns"].append(txn)
                pred_id = None
                if not self.fast:
                    pred = self._prediction(s, o, i, fill, txn["id"])
                    s["predictions"].append(pred)
                    pred_id = pred["id"]
                s["positions"][t] = {"shares": shares, "avg_price": round(fill, 4), "cost": round(cost, 2),
                                     "entry_date": dstr, "entry_i": i, "high": fill, "buy_id": txn["id"],
                                     "prediction_id": pred_id, "event_low": o.get("event_low"),
                                     "thesis": o["summary"], "fails": 0}
        s["pending"] = keep

    def _txn_base(self, s, o, dstr, fill, shares):
        n = len(s["txns"]) + 1
        t = o["ticker"]
        base = {"id": f"{s['id']}-{n}", "date": dstr, "decided_on": o["decided_on"], "phase": self.phase(dstr),
                "side": o["side"], "ticker": t, "code": self.md.code(t), "shares": shares,
                "price": round(fill, 4), "value": round(shares * fill, 2), "fees": config.BROKERAGE,
                "reason_type": o["reason_type"]}
        if not self.fast:
            base.update({"name": self.md.name(t), "summary": o["summary"], "checks": o.get("checks", []),
                         "links": o.get("links", []), "regime": o.get("regime", ""),
                         "params_version": s.get("params_version", "default")})
        return base

    def _prediction(self, s, o, i, fill, txn_id):
        res = [p for p in s["predictions"] if p["status"] == "resolved"]
        hits = sum(p["correct"] for p in res)
        prior = (hits + 0.55 * 10) / (len(res) + 10)
        score = max(0.0, min(1.0, o.get("score", 0.5)))
        conf = round(max(0.35, min(0.80, prior + 0.06 * (score - 0.5))), 3)
        bo = self.F.BO[i]
        return {
            "id": f"P-{txn_id}", "model": s["id"], "role": s["role"], "profile": s["profile"],
            "ticker": o["ticker"], "code": self.md.code(o["ticker"]), "name": self.md.name(o["ticker"]),
            "made_on": self.dates[i].date().isoformat(), "phase": self.phase(self.dates[i].date().isoformat()),
            "claim": f"{self.md.code(o['ticker'])} beats the ASX 200 ETF over the next {config.PREDICTION_HORIZON} trading days (about 3 months)",
            "confidence": conf, "entry_price": round(fill, 4),
            "bench_entry": float(bo) if not np.isnan(bo) else float(self.F.B[i - 1]),
            "entry_idx_date": self.dates[i].date().isoformat(), "regime": o.get("regime", ""),
            "status": "open", "exit_reason": None,
        }

    def resolve_predictions(self, s, i):
        for p in s["predictions"]:
            if p["status"] != "open":
                continue
            j = int(self.dates.searchsorted(pd.Timestamp(p["entry_idx_date"])))
            if i - j < config.PREDICTION_HORIZON:
                continue
            c = self.price(p["ticker"], i)
            b = float(self.F.B[i])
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
        md, F, fast = self.md, self.F, self.fast
        prof = config.profile_by_id(s["profile"])
        P = self.P(s)
        role = s["role"]
        day = self.dates[i]
        dstr = day.date().isoformat()
        regime = F.regime(i) if not fast else ""
        selling, orders = set(), []
        stop_pct = min(0.5, prof.trailing_stop * P["stop_mult"])

        # 1. daily risk checks
        for t, pos in s["positions"].items():
            j = F.col.get(t)
            if j is None or np.isnan(F.C[i, j]):
                continue
            c = float(F.C[i, j])
            pos["high"] = max(pos["high"], c)
            stop = pos["high"] * (1 - stop_pct)
            pos["stop"] = round(stop, 4)
            if c < stop:
                orders.append(self._sell(t, i, "stop",
                                         f"Trailing stop hit: closed at ${c:.2f}, more than {stop_pct:.0%} below its high since purchase (${pos['high']:.2f}). The {prof.name} profile cuts losses at this level.",
                                         regime))
                selling.add(t)
                continue
            br = signals.thesis_break(role, F, i, j, pos, P)
            if br:
                orders.append(self._sell(t, i, "thesis", br + " That was part of the reason for owning it, so the model sells.", regime))
                selling.add(t)

        # 2. periodic review
        every = prof.rebalance_every * int(P["review_mult"])
        last = s.get("last_review_idx_date")
        due = last is None or i - int(self.dates.searchsorted(pd.Timestamp(last))) >= every
        sc = None
        if due or not fast:
            sc = self.scores(role, i, prof.universe_top, P)
        if due:
            s["last_review_idx_date"] = dstr
            for t in list(s["positions"]):
                if t in selling:
                    continue
                pos = s["positions"][t]
                j = F.col.get(t)
                if j is not None and sc.is_eligible(j):
                    pos["fails"] = 0
                    continue
                pos["fails"] = pos.get("fails", 0) + 1
                held_days = i - pos.get("entry_i", i - 999)
                if P["confirm_exits"] and pos["fails"] < 2 and j is not None and j in sc.pos:
                    continue          # give it one more review before selling
                if held_days < P["min_hold"] and j is not None and j in sc.pos:
                    continue          # too soon; avoid paying to churn
                checks = sc.checks_of(j) if (j is not None and not fast) else []
                failed = [c["name"] for c in checks if c["pass"] is False]
                why = (("No longer passes: " + "; ".join(failed)) if failed else
                       "Dropped out of this profile's stock universe (size or liquidity).")
                if P["confirm_exits"] and pos["fails"] >= 2:
                    why += " (failed two reviews in a row)"
                o = self._sell(t, i, "review", why + ".", regime)
                o["checks"] = checks
                orders.append(o)
                selling.add(t)

            equity = s["cash"] + sum(p["shares"] * self.price(t, i) for t, p in s["positions"].items())
            kept = {t: p for t, p in s["positions"].items() if t not in selling}
            kept_value = sum(p["shares"] * self.price(t, i) for t, p in kept.items())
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
                sector_val[sec] = sector_val.get(sec, 0) + p["shares"] * self.price(t, i)
            ranked = sc.ranked()
            n_elig, n_uni = len(ranked), len(sc.idx)
            for rnk, j in enumerate(ranked, 1):
                if slots <= 0 or room < config.MIN_FIRST_PARCEL:
                    break
                t = F.tickers[j]
                if t in kept or t in blocked:
                    continue
                sec = md.sectors.get(t, "Unknown")
                size = min(target, room)
                if sector_val.get(sec, 0) + size > equity * prof.sector_cap:
                    continue
                o = {"side": "buy", "ticker": t, "decided_on": dstr, "reason_type": "entry",
                     "target_value": round(size, 2), "score": sc.score_of(j), "regime": regime,
                     "event_low": sc.facts(j).get("event_low"), "summary": ""}
                if not fast:
                    o["summary"] = (f"Passed every {config.ROLES[role]['name']} check and ranked #{rnk} of {n_elig} qualifying stocks "
                                    f"(out of {n_uni} reviewed). Market: {regime}"
                                    + ("" if cap == 1.0 else f", so this profile keeps up to {1 - cap:.0%} in cash") + ".")
                    o["checks"] = sc.checks_of(j)
                    o["links"] = links_for(md, t, day)
                orders.append(o)
                sector_val[sec] = sector_val.get(sec, 0) + size
                room -= size
                slots -= 1
            if not fast:
                s["reviews"].append({"date": dstr, "regime": regime, "reviewed": n_uni, "qualifying": n_elig,
                                     "top": [{"code": md.code(F.tickers[j]), "score": round(sc.score_of(j), 3)} for j in ranked[:10]]})
                s["reviews"] = s["reviews"][-150:]

        # 3. re-check buys skipped this morning by the price-jumped rule
        rc = s.pop("recheck", None) or {}
        if rc:
            if sc is None:
                sc = self.scores(role, i, prof.universe_top, P)
            planned = {o["ticker"] for o in orders} | {o["ticker"] for o in s["pending"]}
            for t, size in rc.items():
                j = F.col.get(t)
                if t in s["positions"] or t in planned or j is None or not sc.is_eligible(j):
                    if not fast:
                        s["skipped"].append({"date": dstr, "ticker": t, "side": "buy",
                                             "why": "Re-checked after the price jump: no longer passes every check, so the buy is dropped."})
                    continue
                n_buys = sum(1 for o in orders + s["pending"] if o["side"] == "buy")
                n_sells = sum(1 for o in orders + s["pending"] if o["side"] == "sell")
                spare = s["cash"] - sum(o["target_value"] for o in orders + s["pending"] if o["side"] == "buy")
                size = min(size, spare - config.BROKERAGE)
                if len(s["positions"]) - n_sells + n_buys >= prof.max_positions or size < config.MIN_FIRST_PARCEL:
                    continue
                o = {"side": "buy", "ticker": t, "decided_on": dstr, "reason_type": "entry",
                     "target_value": round(size, 2), "score": sc.score_of(j), "regime": regime,
                     "event_low": sc.facts(j).get("event_low"), "summary": ""}
                if not fast:
                    o["summary"] = ("Re-checked after this morning's price jump and it still passes every "
                                    f"{config.ROLES[role]['name']} check, so the buy is planned again at the new price.")
                    o["checks"] = sc.checks_of(j)
                    o["links"] = links_for(md, t, day)
                orders.append(o)

        for o in orders:
            o["rules"] = s.get("params_version", "default")
        s["pending"].extend(orders)
        if not fast:
            self._tracking(s, i, sc, regime, prof, due, every)

    def recheck_pending(self, s, i):
        """Rules changed after these orders were planned: check them again under the current rules
        before they reach the open. Orders the new rules wouldn't make are cancelled and noted."""
        v = s.get("params_version", "default")
        keep, F = [], self.F
        P, role = self.P(s), s["role"]
        prof = config.profile_by_id(s["profile"])
        sc = None
        for o in s["pending"]:
            stale = o.get("rules") != v          # unstamped orders predate stamping: check them too
            j = F.col.get(o["ticker"])
            if not stale or j is None or np.isnan(F.C[i, j]):
                keep.append(o)
                continue
            why = None
            if o["side"] == "sell":
                pos = s["positions"].get(o["ticker"])
                if pos and o.get("reason_type") == "thesis" and not signals.thesis_break(role, F, i, j, pos, P):
                    why = "the news move hasn’t reversed by enough to sell"
                elif pos and o.get("reason_type") == "stop":
                    stop = pos["high"] * (1 - min(0.5, prof.trailing_stop * P["stop_mult"]))
                    if F.C[i, j] >= stop:
                        why = "the price is still above the new safety sell level"
                elif o.get("reason_type") == "review":
                    sc = sc or self.scores(role, i, prof.universe_top, P)
                    if sc.is_eligible(j):
                        why = "the stock still passes every check"
            else:
                sc = sc or self.scores(role, i, prof.universe_top, P)
                if not sc.is_eligible(j):
                    why = "the stock no longer passes every check"
            if why:
                s.setdefault("skipped", []).append({"date": o["decided_on"], "ticker": o["ticker"], "side": o["side"], "cancelled": True,
                    "why": f"Cancelled before the open: the rules changed after this {o['side']} was planned, and under the new rules {why}."})
                log.info("%s: cancelled %s %s after a rules change", s["id"], o["side"], o["ticker"])
            else:
                o["rules"] = v
                keep.append(o)
        s["pending"] = keep
        # keep the published plan in step: drop cancelled orders from the tracking snapshot
        tr = s.get("tracking") or {}
        live = {(o["ticker"], o["side"]) for o in keep}
        if tr.get("pending_orders"):
            tr["pending_orders"] = [o for o in tr["pending_orders"]
                                    if (o.get("ticker") or (o.get("code", "") + ".AX"), o.get("side")) in live]
        for h in tr.get("holdings", []):
            if h.get("pending_sell"):
                h["pending_sell"] = (h["ticker"], "sell") in live

    def _sell(self, t, i, kind, why, regime):
        day = self.dates[i]
        o = {"side": "sell", "ticker": t, "decided_on": day.date().isoformat(), "reason_type": kind,
             "summary": why, "checks": [], "regime": regime}
        if not self.fast:
            o["links"] = links_for(self.md, t, day)
        return o

    def _tracking(self, s, i, sc, regime, prof, reviewed_today, every):
        md, F = self.md, self.F
        day = self.dates[i]
        nxt = every - (i - int(self.dates.searchsorted(pd.Timestamp(s["last_review_idx_date"]))))
        holdings = []
        for t, p in s["positions"].items():
            j = F.col.get(t)
            c = self.price(t, i)
            holdings.append({
                "ticker": t, "code": md.code(t), "name": md.name(t), "sector": md.sectors.get(t, ""),
                "shares": p["shares"], "avg_price": p["avg_price"], "last": round(c, 4),
                "value": round(p["shares"] * c, 2),
                # gain if sold at this price: after the $2 paid to buy (in cost) and the $2 it would cost to sell
                "pnl": round(p["shares"] * c - config.BROKERAGE - p["cost"], 2),
                "pnl_pct": round((p["shares"] * c - config.BROKERAGE) / p["cost"] - 1, 4), "cost": round(p["cost"], 2),
                "entry_date": p["entry_date"], "stop": p.get("stop"), "thesis": p.get("thesis", ""),
                "checks": sc.checks_of(j) if j is not None else [],
                "still_qualifies": sc.is_eligible(j) if j is not None and j in sc.pos else None,
                "pending_sell": any(o["ticker"] == t and o["side"] == "sell" for o in s["pending"]),
                "links": links_for(md, t, day)[:4],
            })
        ranked = sc.ranked()
        watch = []
        for rnk, j in enumerate(ranked, 1):
            t = F.tickers[j]
            if t in s["positions"]:
                continue
            watch.append({"code": md.code(t), "name": md.name(t), "rank": rnk, "score": round(sc.score_of(j), 3),
                          "checks": sc.checks_of(j), "status": "Qualifies; waiting for a slot or the next review",
                          "links": links_for(md, t, day)[:3]})
            if len(watch) >= 8:
                break
        near = []
        one_fail = [int(j) for j in sc.idx if sc.failed(int(j)) == 1 and F.tickers[int(j)] not in s["positions"]]
        for j in sorted(one_fail, key=lambda j: -sc.score_of(j))[:6]:
            fails = [c for c in sc.checks_of(j) if c["pass"] is False]
            if fails:
                near.append({"code": md.code(F.tickers[j]), "name": md.name(F.tickers[j]),
                             "missing": fails[0]["name"], "value": fails[0]["value"]})
        pend = []
        for o in s["pending"]:
            j = F.col.get(o["ticker"])
            close = None if j is None or np.isnan(F.C[i, j]) else float(F.C[i, j])
            row = {"side": o["side"], "code": md.code(o["ticker"]), "name": md.name(o["ticker"]), "summary": o["summary"],
                   "last_close": round(close, 4) if close else None}
            if o["side"] == "buy":
                row["amount"] = round(o.get("target_value", 0), 2)
                if close:
                    row["est_shares"] = int(o.get("target_value", 0) // (close * (1 + config.SLIPPAGE)))
            else:
                pos = s["positions"].get(o["ticker"])
                if pos:
                    row["shares"] = pos["shares"]
                    row["amount"] = round(pos["shares"] * close, 2) if close else None
            pend.append(row)
        s["tracking"] = {"date": day.date().isoformat(), "regime": regime, "next_review_in_days": max(int(nxt), 0),
                         "reviewed_today": reviewed_today, "holdings": holdings, "watchlist": watch,
                         "near_misses": near, "pending_orders": pend, "universe_size": len(sc.idx),
                         "qualifying": len(ranked), "cash_rate": self.rate(i),
                         "params_version": s.get("params_version", "default")}

    def mark(self, s, i):
        eq = s["cash"] + sum(p["shares"] * self.price(t, i) for t, p in s["positions"].items())
        s["equity"].append([self.dates[i].date().isoformat(), round(eq, 2), round(s["cash"], 2)])

    # ------------------------------------------------------------------
    def run(self, states, bench, start_i, end_i):
        """Process trading days start_i..end_i inclusive."""
        for i in range(start_i, end_i + 1):
            for s in states.values():
                self.accrue_interest(s, i)
                self.execute(s, i)
                self.mark(s, i)
                if not self.fast:
                    self.resolve_predictions(s, i)
                self.decide(s, i)
                s["last_date"] = self.dates[i].date().isoformat()
            if bench is not None:
                self.step_benchmark(bench, i)
