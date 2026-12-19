"""News watch: runs every 30 minutes while the ASX is open.

Only the "Balanced + news" models act on it. The other models see the same news
the following evening, through closing prices and announcements, so the arena
measures whether reacting during the day beats waiting for the close.

Headlines are read by free keyword rules. If an ANTHROPIC_API_KEY is set (as a
GitHub Actions secret), Claude reads them instead and the rules become a fallback.

    python -m arena.intraday           # only acts during ASX hours
    python -m arena.intraday --force   # run now regardless of the time
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import config, report
from .run import add_missing_models, load_states, save_states

log = logging.getLogger("arena.intraday")
SYD = ZoneInfo("Australia/Sydney")

# --------------------------------------------------------------------------
# keyword rules
# --------------------------------------------------------------------------
HALT_WORDS = ("trading halt", "suspension from quotation", "voluntary suspension")
BAD_WORDS = ("capital raising", "placement", "entitlement offer", "profit warning", "downgrade",
             "impairment", "write-down", "writedown", "below guidance", "lower guidance",
             "reduced guidance", "guidance downgrade", "material weakness", "class action",
             "administration", "receivership", "covenant", "loss of contract", "termination of",
             "going concern", "asic investigation", "regulatory action")
GOOD_WORDS = ("upgrade", "above guidance", "raises guidance", "increased guidance", "record result",
              "record profit", "takeover", "scheme implementation", "indicative proposal",
              "non-binding", "acquisition proposal", "contract award", "awarded contract", "buy-back",
              "buyback")
NEG_MARKET = ("slump", "plunge", "tumble", "sell-off", "selloff", "crash", "rout", "escalat", "strike",
              "attack", "missile", "invasion", "war ", "sanction", "recession", "tariff", "rate hike",
              "hikes rates", "raises rates", "raises interest", "lifts rates", "rate rise", "inflation surge",
              "hotter than expected", "default", "panic", "fears")
POS_MARKET = ("rally", "surge", "soar", "record high", "rate cut", "cuts rates", "stimulus", "ceasefire",
              "truce", "deal reached", "eases", "cooler than expected", "rebound")
SECTOR_HINTS = {  # keyword -> (sector words in Yahoo sector names, direction)
    "oil": ("Energy", +1), "iran": ("Energy", +1), "opec": ("Energy", +1),
    "iron ore": ("Basic Materials", 0), "china stimulus": ("Basic Materials", +1),
    "rate hike": ("Real Estate", -1), "raises rates": ("Real Estate", -1), "rate cut": ("Real Estate", +1),
    "gold": ("Basic Materials", 0), "tariff": ("Industrials", -1),
}


def classify_company(headline: str):
    h = headline.lower()
    if any(w in h for w in HALT_WORDS):
        return "halt", "Trading halt: the company has paused trading, usually before a capital raising or major news."
    for w in BAD_WORDS:
        if w in h:
            return "bad", f"Bad-news announcement ('{w}')."
    for w in GOOD_WORDS:
        if w in h:
            return "good", f"Good-news announcement ('{w}')."
    return "neutral", ""


def classify_headline(title: str):
    t = title.lower()
    neg = sum(w in t for w in NEG_MARKET)
    pos = sum(w in t for w in POS_MARKET)
    score = int(np.clip(pos - neg, -2, 2))
    sectors = []
    for k, (sec, d) in SECTOR_HINTS.items():
        if k in t and d:
            sectors.append({"sector": sec, "direction": d})
    return {"impact": score, "sectors": sectors, "reader": "keywords"}


# --------------------------------------------------------------------------
# optional: Claude reads the news
# --------------------------------------------------------------------------
def claude_read(company_items, headlines):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not (company_items or headlines):
        return None
    import requests
    payload = {
        "company_announcements": [{"i": i, "code": c["code"], "headline": c["headline"]} for i, c in enumerate(company_items)],
        "market_headlines": [{"i": i, "topic": h["topic"], "title": h["title"]} for i, h in enumerate(headlines)],
    }
    prompt = (
        "You read news for an educational ASX paper-trading simulator. For each company announcement, "
        "classify it as halt, bad, good or neutral for the share price over the next few weeks, with a "
        "one-sentence reason. For each market headline, rate its likely impact on the Australian share "
        "market today from -2 (strongly negative) to +2, list sectors (use Yahoo sector names: Energy, "
        "Basic Materials, Financial Services, Real Estate, Technology, Healthcare, Industrials, Consumer "
        "Cyclical, Consumer Defensive, Utilities, Communication Services) with direction -1 or +1, and give "
        "a one-sentence reason. Be conservative: most news is neutral.\n"
        "Reply with JSON only: {\"company\":[{\"i\":0,\"label\":\"bad\",\"reason\":\"...\"}],"
        "\"market\":[{\"i\":0,\"impact\":-1,\"sectors\":[{\"sector\":\"Energy\",\"direction\":1}],\"reason\":\"...\"}]}\n\n"
        + json.dumps(payload))
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": config.CLAUDE_MODEL, "max_tokens": 4000,
                  "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:
        log.warning("Claude news reading failed, using keyword rules: %s", e)
        return None


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------
def fetch_headlines(hours=3):
    import feedparser
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    out, seen = [], set()
    for topic, q in config.HEADLINE_TOPICS.items():
        url = f"https://news.google.com/rss/search?q={quote(q)}+when:1d&hl=en-AU&gl=AU&ceid=AU:en"
        try:
            feed = feedparser.parse(url)
        except Exception:
            continue
        for e in feed.entries[:12]:
            try:
                pub = datetime(*e.published_parsed[:6])
            except Exception:
                continue
            title = e.get("title", "")
            if pub < cutoff or title in seen:
                continue
            seen.add(title)
            out.append({"topic": topic, "title": title, "url": e.get("link", ""),
                        "source": (e.get("source") or {}).get("title", ""),
                        "time": pub.replace(tzinfo=ZoneInfo("UTC")).astimezone(SYD).strftime("%H:%M")})
    return out


def fetch_live_prices(tickers):
    """Latest (delayed) price and previous close, from Yahoo daily bars."""
    import yfinance as yf
    df = yf.download(sorted(set(tickers)), period="5d", interval="1d", auto_adjust=True,
                     group_by="column", progress=False, threads=True)
    if df is None or df.empty:
        return {}, None
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]]
    close.index = pd.to_datetime(close.index).tz_localize(None)
    today = datetime.now(SYD).date()
    if close.index[-1].date() != today:
        return {}, None   # Yahoo hasn't started today's bar yet
    out = {}
    for t in close.columns:
        s = close[t].dropna()
        if len(s) >= 2 and s.index[-1].date() == today:
            out[t] = {"price": float(s.iloc[-1]), "prev": float(s.iloc[-2]), "chg": float(s.iloc[-1] / s.iloc[-2] - 1)}
    return out, today


# --------------------------------------------------------------------------
# trading helpers (same record format as the evening engine)
# --------------------------------------------------------------------------
def _txn(s, side, t, name, shares, price, reason_type, summary, links, today):
    n = len(s["txns"]) + 1
    return {"id": f"{s['id']}-{n}", "date": today, "decided_on": today, "phase": "live", "side": side,
            "ticker": t, "code": t.replace(".AX", ""), "name": name, "shares": shares,
            "price": round(price, 4), "value": round(shares * price, 2), "fees": config.BROKERAGE,
            "reason_type": reason_type, "summary": summary, "checks": [], "links": links,
            "regime": "intraday news", "intraday": True}


def sell_now(s, t, price, reason_type, summary, links, today):
    pos = s["positions"].pop(t, None)
    if not pos:
        return None
    fill = price * (1 - config.INTRADAY_SLIPPAGE)
    proceeds = pos["shares"] * fill - config.BROKERAGE
    s["cash"] += proceeds
    s["fees_paid"] += config.BROKERAGE
    pnl = proceeds - pos["cost"]
    name = next((h["name"] for h in s.get("tracking", {}).get("holdings", []) if h["ticker"] == t), t[:-3])
    txn = {**_txn(s, "sell", t, name, pos["shares"], fill, reason_type, summary, links, today),
           "pnl": round(pnl, 2), "pnl_pct": round(pnl / pos["cost"], 4),
           "days_held": (date.fromisoformat(today) - date.fromisoformat(pos["entry_date"])).days,
           "entry_date": pos["entry_date"], "entry_price": pos["avg_price"], "buy_id": pos.get("buy_id")}
    s["txns"].append(txn)
    s["pending"] = [o for o in s["pending"] if o["ticker"] != t]
    for p in s["predictions"]:
        if p["id"] == pos.get("prediction_id") and p["status"] == "open":
            p["exit_reason"] = "news"
    return txn


def buy_now(s, t, name, price, target, summary, links, today, bench_price):
    fill = price * (1 + config.INTRADAY_SLIPPAGE)
    budget = min(target, s["cash"] - config.BROKERAGE)
    shares = int(budget // fill) if budget > 0 else 0
    if shares * fill < config.MIN_FIRST_PARCEL:
        return None
    cost = shares * fill + config.BROKERAGE
    s["cash"] -= cost
    s["fees_paid"] += config.BROKERAGE
    txn = _txn(s, "buy", t, name, shares, fill, "news", summary, links, today)
    s["txns"].append(txn)
    res = [p for p in s["predictions"] if p["status"] == "resolved"]
    conf = round((sum(p["correct"] for p in res) + 5.5) / (len(res) + 10), 3)
    pred = {"id": f"P-{txn['id']}", "model": s["id"], "role": s["role"], "profile": s["profile"], "ticker": t,
            "code": t[:-3], "name": name, "made_on": today, "phase": "live",
            "claim": f"{t[:-3]} beats the ASX 200 ETF over the next {config.PREDICTION_HORIZON} trading days (about 3 months)",
            "confidence": conf, "entry_price": round(fill, 4), "bench_entry": bench_price,
            "entry_idx_date": today, "regime": "intraday news", "status": "open", "exit_reason": None}
    s["predictions"].append(pred)
    s["positions"][t] = {"shares": shares, "avg_price": round(fill, 4), "cost": round(cost, 2), "entry_date": today,
                         "high": fill, "buy_id": txn["id"], "prediction_id": pred["id"], "event_low": None,
                         "thesis": summary}
    return txn


def add_trading_days(d: date, n):
    out = d
    while n > 0:
        out += timedelta(days=1)
        if out.weekday() < 5:
            n -= 1
    return out


# --------------------------------------------------------------------------
def react(states, prices, today, announcements, headlines, index_chg, bench_price, names):
    """Apply the news rules to every reactive model. Returns a list of actions."""
    actions = []
    neg_heads = [h for h in headlines if h["read"]["impact"] <= -1]
    strong_neg = [h for h in headlines if h["read"]["impact"] <= -2]
    shock = index_chg is not None and (index_chg <= config.MARKET_SHOCK_DROP or
                                       (index_chg <= -0.01 and (len(neg_heads) >= 2 or strong_neg)))
    neg_sectors = {}
    for h in headlines:
        for sct in h["read"].get("sectors", []):
            if sct["direction"] < 0 and h["read"]["impact"] <= -1:
                neg_sectors.setdefault(sct["sector"], h)
    pos_by_ticker = {}
    for a in announcements:
        pos_by_ticker.setdefault(a["ticker"], []).append(a)

    for mid, s in states.items():
        if s["profile"] not in config.REACTIVE_BASE:
            continue
        prof = config.profile_by_id(s["profile"])
        sectors = {h["ticker"]: h.get("sector") for h in s.get("tracking", {}).get("holdings", [])}
        # 1. company news on holdings
        for t in list(s["positions"]):
            for a in pos_by_ticker.get(t, []):
                link = [{"kind": "ASX announcement", "date": today, "title": a["headline"], "url": a["url"],
                         "price_sensitive": a.get("price_sensitive", False)}]
                if a["label"] == "halt":
                    if not any(o["ticker"] == t and o["side"] == "sell" for o in s["pending"]):
                        s["pending"].append({"side": "sell", "ticker": t, "decided_on": today, "reason_type": "news",
                                             "summary": f"{a['reason']} Shares can't be sold during a halt, so the model will sell when trading resumes. Announcement: \"{a['headline']}\".",
                                             "checks": [], "links": link, "regime": "intraday news"})
                        s.setdefault("blocked", {})[t] = add_trading_days(date.fromisoformat(today), config.BAD_NEWS_BLOCK_DAYS).isoformat()
                        actions.append({"model": mid, "action": "sell when trading resumes", "code": t[:-3], "why": a["headline"]})
                elif a["label"] == "bad" and t in prices:
                    tx = sell_now(s, t, prices[t]["price"], "news",
                                  f"{a['reason']} The news model sells straight away instead of waiting for the evening review. "
                                  f"Announcement: \"{a['headline']}\". Price at sale (about 20 minutes delayed): ${prices[t]['price']:.2f}, {prices[t]['chg'] * 100:+.1f}% today.",
                                  link, today)
                    if tx:
                        s.setdefault("blocked", {})[t] = add_trading_days(date.fromisoformat(today), config.BAD_NEWS_BLOCK_DAYS).isoformat()
                        actions.append({"model": mid, "action": "sold", "code": t[:-3], "why": a["headline"]})
        # 2. sector hit by market news, confirmed by the stock falling
        for t in list(s["positions"]):
            sec = sectors.get(t)
            if sec in neg_sectors and t in prices and prices[t]["chg"] <= -0.02:
                h = neg_sectors[sec]
                tx = sell_now(s, t, prices[t]["price"], "news",
                              f"Market news is negative for {sec} (\"{h['title']}\") and the stock is down {prices[t]['chg'] * 100:.1f}% today, confirming it. Reason read: {h['read'].get('reason', 'keyword rules')}.",
                              [{"kind": "News", "date": today, "title": h["title"], "url": h["url"], "source": h.get("source", "")}], today)
                if tx:
                    actions.append({"model": mid, "action": "sold", "code": t[:-3], "why": h["title"]})
        # 3. market shock: raise cash
        equity = s["cash"] + sum(p["shares"] * prices.get(t, {}).get("price", p["avg_price"]) for t, p in s["positions"].items())
        if shock and s.get("risk_off_until", "") < today:
            s["risk_off_until"] = add_trading_days(date.fromisoformat(today), config.RISK_OFF_DAYS).isoformat()
            invested = equity - s["cash"]
            limit = equity * prof.max_invested_downtrend
            why_heads = (neg_heads or strong_neg)[:3]
            links = [{"kind": "News", "date": today, "title": h["title"], "url": h["url"], "source": h.get("source", "")} for h in why_heads]
            for t in sorted(s["positions"], key=lambda x: prices.get(x, {}).get("chg", 0)):
                if invested <= limit or t not in prices:
                    break
                val = s["positions"][t]["shares"] * prices[t]["price"]
                tx = sell_now(s, t, prices[t]["price"], "news",
                              f"Market shock: the ASX 200 is {index_chg * 100:+.1f}% today"
                              + (f" with negative headlines (e.g. \"{why_heads[0]['title']}\")" if why_heads else "")
                              + f". The news model cuts to {prof.max_invested_downtrend:.0%} invested, selling the weakest holdings first, and stays cautious for {config.RISK_OFF_DAYS} trading days.",
                              links, today)
                if tx:
                    invested -= val
                    actions.append({"model": mid, "action": "sold (market shock)", "code": t[:-3], "why": f"ASX 200 {index_chg * 100:+.1f}%"})
        # 4. good news on a stock already on the watchlist
        risk_off = s.get("risk_off_until", "") >= today
        for w in s.get("tracking", {}).get("watchlist", []):
            t = w["code"] + ".AX"
            if risk_off or t in s["positions"] or len(s["positions"]) >= prof.max_positions:
                continue
            if s.get("blocked", {}).get(t, "") >= today:
                continue
            good = [a for a in pos_by_ticker.get(t, []) if a["label"] == "good"]
            if good and t in prices:
                a = good[0]
                target = equity * min(prof.max_weight, 1 / prof.max_positions)
                tx = buy_now(s, t, w["name"], prices[t]["price"], target,
                             f"Already on the watchlist (rank #{w['rank']}, passes every check), and it just announced good news: \"{a['headline']}\". {a['reason']} The news model buys now instead of waiting for the next review.",
                             [{"kind": "ASX announcement", "date": today, "title": a["headline"], "url": a["url"], "price_sensitive": a.get("price_sensitive", False)}],
                             today, bench_price)
                if tx:
                    actions.append({"model": mid, "action": "bought", "code": t[:-3], "why": a["headline"]})
    return actions, shock


# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = datetime.now(SYD)
    if not args.force and (now.weekday() >= 5 or not (now.replace(hour=10, minute=5) <= now <= now.replace(hour=16, minute=5))):
        log.info("ASX is closed (%s Sydney); nothing to do", now.strftime("%a %H:%M"))
        return 0
    meta, states, bench = load_states()
    if meta is None:
        log.info("No saved state yet; the evening run must happen first")
        return 0
    add_missing_models(states)
    today = now.date().isoformat()

    watched, names = set(), {}
    for s in states.values():
        watched |= set(s["positions"])
        for h in s.get("tracking", {}).get("holdings", []):
            names[h["ticker"]] = h["name"]
        for w in s.get("tracking", {}).get("watchlist", []):
            watched.add(w["code"] + ".AX")
            names[w["code"] + ".AX"] = w["name"]

    from . import data
    seen_p = config.HISTORY_DIR / "intraday_seen.json"
    seen = set(json.loads(seen_p.read_text())) if seen_p.exists() else set()
    hist = data.fetch_announcements(sorted(t[:-3] for t in watched))
    new = []
    for t in watched:
        for a in hist.get(t, []):
            if a["date"] == today and a["id"] not in seen:
                new.append({**a, "ticker": t, "code": t[:-3]})
                seen.add(a["id"])
    headlines = fetch_headlines()
    for h in headlines:
        h["read"] = classify_headline(h["title"])
    for a in new:
        a["label"], a["reason"] = classify_company(a["headline"])
        a["reader"] = "keywords"
    claude = claude_read(new, headlines)
    if claude:
        for c in claude.get("company", []):
            if 0 <= c.get("i", -1) < len(new) and c.get("label") in ("halt", "bad", "good", "neutral"):
                new[c["i"]].update(label=c["label"], reason=c.get("reason", ""), reader="Claude")
        for m in claude.get("market", []):
            if 0 <= m.get("i", -1) < len(headlines):
                headlines[m["i"]]["read"] = {"impact": int(np.clip(m.get("impact", 0), -2, 2)),
                                             "sectors": m.get("sectors", []), "reason": m.get("reason", ""),
                                             "reader": "Claude"}

    prices, pdate = {}, None
    try:
        prices, pdate = fetch_live_prices(list(watched) + [config.INDEX, config.BENCHMARK])
    except Exception as e:
        log.warning("Intraday prices failed: %s", e)
    index_chg = prices.get(config.INDEX, {}).get("chg")
    bench_price = prices.get(config.BENCHMARK, {}).get("price")
    if pdate is None:
        log.info("No intraday prices for today yet; recording news without trading on price")
    actions, shock = react(states, prices if pdate else {}, today, new, headlines,
                           index_chg if pdate else None, bench_price, names)

    save_states(meta, states, bench)
    seen_p.parent.mkdir(parents=True, exist_ok=True)
    seen_p.write_text(json.dumps(sorted(seen)[-5000:]))

    macro_p = config.SITE_DATA_DIR / "macro.json"
    macro = json.loads(macro_p.read_text()) if macro_p.exists() else {}
    nw = macro.get("news_watch", {})
    prev_actions = nw.get("actions", []) if nw.get("date") == today else []
    prev_anns = nw.get("announcements", []) if nw.get("date") == today else []
    macro["news_watch"] = {
        "date": today, "checked_at": now.strftime("%H:%M"), "reader": "Claude" if claude else "keyword rules",
        "index_change": index_chg, "shock": bool(shock),
        "headlines": sorted(headlines, key=lambda h: h["time"], reverse=True)[:40],
        "announcements": (prev_anns + [{k: a[k] for k in ("code", "headline", "url", "label", "reason", "reader", "price_sensitive")} for a in new])[-60:],
        "actions": prev_actions + [{**a, "time": now.strftime("%H:%M")} for a in actions],
    }
    summary_p = config.SITE_DATA_DIR / "summary.json"
    prev = json.loads(summary_p.read_text()) if summary_p.exists() else {}
    md = SimpleNamespace(source="live", fundamentals_asof=prev.get("fundamentals_asof", ""), macro=macro)
    report.build_site(states, bench, meta["live_start"], md, notes=prev.get("notes"))
    log.info("News watch %s: %d new announcements, %d headlines, %d actions, shock=%s",
             now.strftime("%H:%M"), len(new), len(headlines), len(actions), shock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
