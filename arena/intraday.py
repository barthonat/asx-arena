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
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import config, report
from .run import add_missing_models, load_states, save_states
from .data import _yf_cache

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


WORD_WHY = {
    "slump": "prices falling sharply", "plunge": "prices falling sharply", "tumble": "prices falling sharply",
    "sell-off": "investors selling in a hurry", "selloff": "investors selling in a hurry", "crash": "a sudden collapse in prices",
    "rout": "a heavy fall in prices", "escalat": "a conflict or problem getting worse", "strike": "military strikes or industrial action",
    "attack": "an attack, which raises uncertainty", "missile": "military activity, which raises uncertainty", "invasion": "a war risk",
    "war ": "a war risk", "sanction": "sanctions that can disrupt trade", "recession": "a shrinking economy, which hurts company profits",
    "tariff": "tariffs, which make trade dearer and can slow growth", "rate hike": "higher interest rates, which make borrowing dearer",
    "hikes rates": "higher interest rates", "raises rates": "higher interest rates", "raises interest": "higher interest rates",
    "lifts rates": "higher interest rates", "rate rise": "higher interest rates", "inflation surge": "rising prices, which can bring rate rises",
    "hotter than expected": "a figure worse than forecast, often inflation", "default": "a borrower failing to repay",
    "panic": "fear among investors", "fears": "worry among investors",
    "rally": "prices rising broadly", "surge": "a sharp rise", "soar": "a sharp rise", "record high": "prices at a record",
    "rate cut": "lower interest rates, which make borrowing cheaper", "cuts rates": "lower interest rates",
    "stimulus": "government or central-bank support for the economy", "ceasefire": "fighting easing, which lowers uncertainty",
    "truce": "fighting easing", "deal reached": "an agreement that removes uncertainty", "eases": "pressure easing",
    "cooler than expected": "a figure better than forecast, often inflation", "rebound": "prices recovering",
}
SECTOR_WHY = {
    ("Energy", 1): "Oil news can move oil and gas companies (e.g. Woodside, Santos): up if supply looks tighter, down if more oil is coming.",
    ("Basic Materials", 1): "Miners can gain when China supports its economy, because it buys most of Australia's iron ore.",
    ("Real Estate", -1): "Property companies are hurt by higher rates: dearer loans and lower property values.",
    ("Real Estate", 1): "Property companies benefit from lower rates.",
    ("Industrials", -1): "Companies that make or move goods can lose out from tariffs.",
}


def classify_headline(title: str):
    """Keyword reading of a market headline: a score from -2 to +2, sectors it may
    move, and a plain-English explanation of why."""
    t = title.lower()
    negs = [w for w in NEG_MARKET if w in t]
    poss = [w for w in POS_MARKET if w in t]
    score = int(np.clip(len(poss) - len(negs), -2, 2))
    sectors = []
    for k, (sec, d) in SECTOR_HINTS.items():
        if k in t and d and not any(x["sector"] == sec for x in sectors):
            sectors.append({"sector": sec, "direction": d})
    parts = []
    if negs:
        parts.append("Negative words: " + "; ".join(f"“{w.strip()}” ({WORD_WHY.get(w, 'bad news')})" for w in negs) + ".")
    if poss:
        parts.append("Positive words: " + "; ".join(f"“{w.strip()}” ({WORD_WHY.get(w, 'good news')})" for w in poss) + ".")
    if score < 0:
        parts.append("Uncertainty usually makes investors sell shares and buy safer assets, so the market may dip.")
    elif score > 0:
        parts.append("Good news tends to lift confidence, so investors may buy shares.")
    elif negs and poss:
        parts.append("Good and bad signals cancel out.")
    for x in sectors:
        why = SECTOR_WHY.get((x["sector"], x["direction"]))
        if why:
            parts.append(why)
    if not parts:
        parts.append("No market-moving words found, so the keyword reader expects little effect on the ASX.")
    parts.append("Read by simple keyword rules, which can miss context.")
    from . import themes
    return {"impact": score, "sectors": sectors, "reader": "keywords", "why": " ".join(parts),
            "themes": themes.match(title)}


# --------------------------------------------------------------------------
# optional: Claude reads the news
# --------------------------------------------------------------------------
def themes_match(title):
    from . import themes
    return themes.match(title)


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
        "a one-sentence reason, plus \"explain\": 2 to 4 plain-English sentences for a beginner investor on what "
        "this event could do in the world (supply, prices, trade, interest rates) and how that flows through to "
        "Australian shares, naming one or two ASX companies or sectors likely to gain or lose. "
        "Be conservative: most news is neutral.\n"
        "Reply with JSON only: {\"company\":[{\"i\":0,\"label\":\"bad\",\"reason\":\"...\"}],"
        "\"market\":[{\"i\":0,\"impact\":-1,\"sectors\":[{\"sector\":\"Energy\",\"direction\":1}],\"reason\":\"...\",\"explain\":\"...\"}]}\n\n"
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
def _image_of(e):
    """An https image for a feed item: media tags, enclosure, or the first <img> in its content."""
    for key in ("media_content", "media_thumbnail"):
        for m in e.get(key) or []:
            u = m.get("url", "")
            if u.startswith("https://"):
                return u
    for l in e.get("links") or []:
        if l.get("rel") == "enclosure" and str(l.get("type", "")).startswith("image") and l.get("href", "").startswith("https://"):
            return l["href"]
    html = " ".join(c.get("value", "") for c in (e.get("content") or [])) + " " + e.get("summary", "")
    m = re.search(r'<img[^>]+src=["\'](https://[^"\']+)["\']', html)
    return m.group(1) if m else None


def _item(e, topic, source, pub):
    local = pub.replace(tzinfo=ZoneInfo("UTC")).astimezone(SYD)
    title = re.sub(r"<[^>]+>", "", e.get("title", "")).strip()
    return {"topic": topic, "title": title, "url": e.get("link", ""), "source": source,
            "time": local.strftime("%H:%M"), "date": local.date().isoformat(),
            "published": local.isoformat(timespec="minutes"), "image": _image_of(e)}


def fetch_headlines(hours=3, feed_hours=24):
    """Market headlines: Google News topic searches (last `hours`) plus publisher
    feeds with images (last `feed_hours`). Each item has a Sydney date and time."""
    import feedparser
    now = datetime.utcnow()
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
            it = _item(e, topic, (e.get("source") or {}).get("title", ""), pub)
            if pub < now - timedelta(hours=hours) or it["title"] in seen:
                continue
            seen.add(it["title"])
            out.append(it)
    for f in config.NEWS_FEEDS:
        try:
            feed = feedparser.parse(f["url"])
        except Exception:
            continue
        for e in feed.entries[:20]:
            try:
                pub = datetime(*e.published_parsed[:6])
            except Exception:
                continue
            it = _item(e, f["topic"], f["name"], pub)
            if pub < now - timedelta(hours=feed_hours) or it["title"] in seen:
                continue
            seen.add(it["title"])
            out.append(it)
    return out


def backfill_news(days=30):
    """Fill the news archive for past days with Google News searches limited to each date.
    Publisher photos aren't available this far back, so these have no images."""
    import feedparser
    today = datetime.now(SYD).date()
    filled = 0
    for k in range(1, days + 1):
        d = today - timedelta(days=k)
        if (config.SITE_DATA_DIR / "news" / f"{d}.json").exists() and k > 1:
            continue
        items, seen = [], set()
        for topic, q in config.HEADLINE_TOPICS.items():
            qq = f"{q} after:{d - timedelta(days=1)} before:{d + timedelta(days=1)}"
            url = f"https://news.google.com/rss/search?q={quote(qq)}&hl=en-AU&gl=AU&ceid=AU:en"
            try:
                feed = feedparser.parse(url)
            except Exception:
                continue
            for e in feed.entries[:15]:
                try:
                    pub = datetime(*e.published_parsed[:6])
                except Exception:
                    continue
                it = _item(e, topic, (e.get("source") or {}).get("title", ""), pub)
                if it["date"] != d.isoformat() or it["title"] in seen:
                    continue
                seen.add(it["title"])
                items.append(it)
            time.sleep(1)
        if items:
            archive_news(d.isoformat(), items)
            filled += 1
        log.info("Backfilled %s: %d headlines", d, len(items))
    return filled


def archive_news(day, headlines, announcements=None, actions=None, index_change=None):
    """Save the day's news to site/data/news/<date>.json (merging with what is
    already there) and keep an index of available days."""
    d = config.SITE_DATA_DIR / "news"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{day}.json"
    old = json.loads(p.read_text()) if p.exists() else {}
    heads = {h["title"]: h for h in old.get("headlines", [])}
    for h in headlines:
        heads[h["title"]] = {**heads.get(h["title"], {}), **h}
    for h in heads.values():
        if not h.get("read") or h["read"].get("reader") == "keywords":
            h["read"] = classify_headline(h["title"])
    rec = {"date": day,
           "headlines": sorted(heads.values(), key=lambda h: h.get("published", h.get("time", "")), reverse=True)[:150],
           "announcements": announcements if announcements is not None else old.get("announcements", []),
           "actions": actions if actions is not None else old.get("actions", []),
           "index_change": index_change if index_change is not None else old.get("index_change")}
    p.write_text(json.dumps(rec))
    days = sorted({x.stem for x in d.glob("20*.json")}, reverse=True)
    for x in days[config.NEWS_ARCHIVE_DAYS:]:
        (d / f"{x}.json").unlink(missing_ok=True)
    (d / "index.json").write_text(json.dumps({"days": days[:config.NEWS_ARCHIVE_DAYS]}))
    from . import themes
    themes.write(config.SITE_DATA_DIR)


def fetch_live_prices(tickers):
    """Latest (delayed) price and previous close, from Yahoo daily bars."""
    import yfinance as yf
    _yf_cache(yf)
    df = yf.download(sorted(set(tickers)), period="5d", interval="1d", auto_adjust=True,
                     group_by="column", progress=False, threads=True)
    if df is None or df.empty:
        return {}, None
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]]
    opn = df["Open"] if isinstance(df.columns, pd.MultiIndex) else df[["Open"]]
    close.index = pd.to_datetime(close.index).tz_localize(None)
    opn.index = close.index
    today = datetime.now(SYD).date()
    if close.index[-1].date() != today:
        return {}, None   # Yahoo hasn't started today's bar yet
    out = {}
    for t in close.columns:
        s = close[t].dropna()
        if len(s) >= 2 and s.index[-1].date() == today:
            o = opn[t].get(s.index[-1]) if t in opn.columns else None
            out[t] = {"price": float(s.iloc[-1]), "prev": float(s.iloc[-2]), "chg": float(s.iloc[-1] / s.iloc[-2] - 1),
                      "open": float(o) if o is not None and not pd.isna(o) and o > 0 else None}
    return out, today


LIVE_IN_SYDNEY = {"^AXJO", "AUDUSD=X", "GC=F", "CL=F", "HG=F", "TIO=F"}   # trade during Sydney hours


def refresh_market_tiles(markets):
    """During trading, update the market backdrop tiles with delayed prices.
    Each tile gets `status`: "delayed" (moving today) or "close" (last close),
    and `as_of` (Sydney time of the price)."""
    import yfinance as yf
    _yf_cache(yf)
    tks = [m["ticker"] for m in markets if m.get("ticker")]
    if not tks:
        return markets
    df = yf.download(tks, period="5d", interval="1d", auto_adjust=False, group_by="column", progress=False, threads=True)
    if df is None or df.empty:
        return markets
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df[["Close"]].rename(columns={"Close": tks[0]})
    now = datetime.now(SYD)
    for m in markets:
        if m.get("ticker") not in close.columns:
            continue
        sr = close[m["ticker"]].dropna()
        if len(sr) < 2:
            continue
        d = pd.Timestamp(sr.index[-1]).date().isoformat()
        moving = d == now.date().isoformat() and m.get("ticker") in LIVE_IN_SYDNEY
        m.update(last=round(float(sr.iloc[-1]), 4), chg_1d=float(sr.iloc[-1] / sr.iloc[-2] - 1), date=d,
                 status="delayed" if moving else "close",
                 as_of=now.isoformat(timespec="minutes") if moving else m.get("as_of"))
    return markets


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
        if out.weekday() < 5 and out.isoformat() not in config.ASX_HOLIDAYS:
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
class Watch:
    """Keeps state in memory for a whole trading session and polls on a timer:
    announcements every 2 minutes, prices every 5, headlines every 10, and
    publishes the dashboard every 15 minutes or straight after a trade."""

    ANN_EVERY, PRICE_EVERY, HEAD_EVERY, PUBLISH_EVERY = 120, 300, 600, 900

    def __init__(self):
        from . import data
        self.data = data
        self.meta, self.states, self.bench = load_states()
        if self.meta is None:
            raise SystemExit("No saved state yet; the evening run must happen first")
        add_missing_models(self.states)
        self.fmeta, self.fstates, self.fbench = load_states(config.FRESH_STATE_DIR)
        self.today = datetime.now(SYD).date().isoformat()
        self.seen_p = config.HISTORY_DIR / "intraday_seen.json"
        seen = json.loads(self.seen_p.read_text()) if self.seen_p.exists() else []
        self.seen = set(seen)
        macro_p = config.SITE_DATA_DIR / "macro.json"
        self.macro = json.loads(macro_p.read_text()) if macro_p.exists() else {}
        nw = self.macro.get("news_watch", {})
        same_day = nw.get("date") == self.today
        self.actions = nw.get("actions", []) if same_day else []
        self.anns_today = nw.get("announcements", []) if same_day else []
        self.open_fills = nw.get("open_fills", []) if same_day else []
        self.headlines = nw.get("headlines", []) if same_day else []
        self.day_headlines = list(self.headlines)
        self.prices, self.pdate = {}, None
        self.claude_used = False
        self.ann_fail = 0
        self.last = {"ann": 0.0, "price": 0.0, "head": 0.0, "publish": 0.0, "ann_all": 0.0}

    # which stocks to watch
    def watch_sets(self):
        priority, everything, names = set(), set(), {}
        for s in list(self.states.values()) + list((self.fstates or {}).values()):
            react_model = s["profile"] in config.REACTIVE_BASE
            for t in list(s["positions"]) + [o["ticker"] for o in s.get("pending", [])]:
                everything.add(t)
                if react_model:
                    priority.add(t)
            for h in s.get("tracking", {}).get("holdings", []):
                names[h["ticker"]] = h["name"]
            for w in s.get("tracking", {}).get("watchlist", []):
                t = w["code"] + ".AX"
                names[t] = w["name"]
                everything.add(t)
                if react_model:
                    priority.add(t)
        return priority, everything, names

    def poll_announcements(self, tickers):
        hist = self.data.fetch_announcements(sorted(t[:-3] for t in tickers), sleep=0.5)
        new = []
        for t in tickers:
            for a in hist.get(t, []):
                if a["date"] == self.today and a["id"] not in self.seen:
                    self.seen.add(a["id"])
                    label, reason = classify_company(a["headline"])
                    new.append({**a, "ticker": t, "code": t[:-3], "label": label, "reason": reason, "reader": "keywords"})
        return new

    def update_open_fills(self):
        """This morning's planned trades, priced at today's opening price (delayed data).
        The evening run records the official fill; this shows it during the day."""
        if not self.pdate or str(self.pdate) != self.today:
            return False
        now = datetime.now(SYD)
        if now.hour == 10 and now.minute < 12:
            return False   # the ASX opens in groups until about 10:10
        before = len(self.open_fills)
        done = {(f["mode"], f["model"], f["code"], f["side"]) for f in self.open_fills}
        names = {}
        for mode, states in (("record", self.states), ("fresh", self.fstates or {})):
            for mid, st in states.items():
                for o in st.get("pending", []):
                    key = (mode, mid, o["ticker"].replace(".AX", ""), o["side"])
                    px = self.prices.get(o["ticker"], {}).get("open")
                    if key in done or not px:
                        continue
                    buy = o["side"] == "buy"
                    cap, prev = config.GAP_SKIP.get(st.get("role")), self.prices.get(o["ticker"], {}).get("prev")
                    if buy and cap is not None and prev and px > prev * (1 + cap):
                        self.open_fills.append({"mode": mode, "model": mid, "side": "buy", "code": key[2], "skipped": True,
                                                "open": round(px, 4), "prev_close": round(prev, 4), "gap": round(px / prev - 1, 4),
                                                "shares": 0, "value": 0, "total": 0, "fill_price": None,
                                                "seen_at": now.strftime("%H:%M")})
                        continue
                    fill = px * (1 + config.SLIPPAGE) if buy else px * (1 - config.SLIPPAGE)
                    if buy:
                        shares = int(min(o.get("target_value", 0), max(st["cash"] - config.BROKERAGE, 0)) // fill)
                    else:
                        shares = st["positions"].get(o["ticker"], {}).get("shares", 0)
                    if shares <= 0:
                        continue
                    value = shares * fill
                    self.open_fills.append({"mode": mode, "model": mid, "side": o["side"], "code": key[2],
                                            "open": round(px, 4), "fill_price": round(fill, 4), "shares": shares,
                                            "value": round(value, 2),
                                            "total": round(value + config.BROKERAGE if buy else value - config.BROKERAGE, 2),
                                            "seen_at": now.strftime("%H:%M")})
        return len(self.open_fills) > before

    def poll_headlines(self):
        known = {h["title"] for h in self.headlines}
        fresh = [h for h in fetch_headlines() if h["title"] not in known]
        for h in fresh:
            h["read"] = classify_headline(h["title"])
        return fresh

    def poll_prices(self, tickers):
        try:
            p, d = fetch_live_prices(list(tickers) + [config.INDEX, config.BENCHMARK])
            if d:
                self.prices, self.pdate = p, d
        except Exception as e:
            log.warning("Intraday prices failed: %s", e)

    def tick(self, now_ts, force_all=False):
        """One pass of the loop. Returns True if anything new happened."""
        priority, everything, names = self.watch_sets()
        new_anns, new_heads, changed = [], [], False
        if force_all or now_ts - self.last["ann"] >= self.ANN_EVERY * (2 if self.ann_fail >= 5 else 1):
            self.last["ann"] = now_ts
            scope = everything if (force_all or now_ts - self.last["ann_all"] >= 600) else priority
            if scope is everything:
                self.last["ann_all"] = now_ts
            try:
                new_anns = self.poll_announcements(scope)
                self.ann_fail = 0
            except Exception as e:
                self.ann_fail += 1
                log.warning("Announcements poll failed (%d in a row): %s", self.ann_fail, e)
        if force_all or now_ts - self.last["head"] >= self.HEAD_EVERY:
            self.last["head"] = now_ts
            new_heads = self.poll_headlines()
            try:
                refresh_market_tiles(self.macro.get("markets", []))
            except Exception as e:
                log.warning("Market tiles refresh failed: %s", e)
        price_due = force_all or now_ts - self.last["price"] >= self.PRICE_EVERY
        if price_due:
            self.last["price"] = now_ts
            self.poll_prices(everything)
            if self.update_open_fills():
                changed = True
        if new_anns or new_heads:
            claude = claude_read(new_anns, new_heads)   # only called when something is new
            if claude:
                self.claude_used = True
                for c in claude.get("company", []):
                    if 0 <= c.get("i", -1) < len(new_anns) and c.get("label") in ("halt", "bad", "good", "neutral"):
                        new_anns[c["i"]].update(label=c["label"], reason=c.get("reason", ""), reader="Claude")
                for m in claude.get("market", []):
                    if 0 <= m.get("i", -1) < len(new_heads):
                        new_heads[m["i"]]["read"] = {"impact": int(np.clip(m.get("impact", 0), -2, 2)),
                                                     "sectors": m.get("sectors", []),
                                                     "reason": m.get("reason", ""), "explain": str(m.get("explain", ""))[:900],
                                                     "themes": themes_match(new_heads[m["i"]]["title"]),
                                                     "reader": "Claude"}
            self.day_headlines = new_heads + [h for h in self.day_headlines if h["title"] not in {n["title"] for n in new_heads}]
            self.headlines = (new_heads + self.headlines)
            cutoff = (datetime.now(SYD) - timedelta(hours=3)).strftime("%H:%M")
            self.headlines = [h for h in self.headlines if h.get("time", "99") >= cutoff][:60]
            self.anns_today = (self.anns_today + [{k: a.get(k) for k in ("code", "headline", "url", "label", "reason", "reader", "price_sensitive")} for a in new_anns])[-80:]
            changed = True
        if new_anns or new_heads or price_due:
            live = self.pdate is not None
            idx = self.prices.get(config.INDEX, {}).get("chg") if live else None
            acts, self.shock = react(self.states, self.prices if live else {}, self.today, new_anns,
                                     self.headlines, idx, self.prices.get(config.BENCHMARK, {}).get("price"), names)
            if self.fstates:
                facts, _ = react(self.fstates, self.prices if live else {}, self.today, new_anns,
                                 self.headlines, idx, self.prices.get(config.BENCHMARK, {}).get("price"), names)
                acts = acts + [{**a, "mode": "fresh"} for a in facts]
            if acts:
                stamp = datetime.now(SYD).strftime("%H:%M")
                self.actions += [{**a, "time": stamp} for a in acts]
                changed = True
                log.info("Reacted: %s", acts)
            return changed, bool(acts)
        return changed, False

    def model_today(self, states=None, mode="record"):
        out = {}
        for mid, s in (states if states is not None else self.states).items():
            eq = s["cash"]
            sold = set()
            # this morning's fills: not in the saved state until tonight, so apply them here
            for f in self.open_fills:
                if f.get("mode") != mode or f["model"] != mid or f.get("skipped"):
                    continue
                t = f["code"] + ".AX"
                last = self.prices.get(t, {}).get("price") or f["fill_price"]
                f["last"], f["last_at"] = round(last, 4), datetime.now(SYD).strftime("%H:%M")
                if f["side"] == "buy":
                    eq += f["shares"] * last - f["total"]
                    f["now_value"] = round(f["shares"] * last, 2)
                    f["gain"] = round(f["shares"] * last - config.BROKERAGE - f["total"], 2)   # after $2 to buy and $2 to sell
                else:
                    eq += f["total"]
                    sold.add(t)
            for t, p in s["positions"].items():
                if t in sold:
                    continue
                last = self.prices.get(t, {}).get("price")
                if last is None:
                    last = next((h["last"] for h in s.get("tracking", {}).get("holdings", []) if h["ticker"] == t), p["avg_price"])
                eq += p["shares"] * last
            prev = s["equity"][-1][1] if s["equity"] else config.START_CASH
            out[mid] = {"equity": round(eq, 2), "chg": eq / prev - 1}
        return out

    def persist(self):
        save_states(self.meta, self.states, self.bench)
        self.seen_p.parent.mkdir(parents=True, exist_ok=True)
        self.seen_p.write_text(json.dumps(sorted(self.seen)[-8000:]))
        now = datetime.now(SYD)
        prev_nw = self.macro.get("news_watch") or {}
        keep = prev_nw.get("date") == self.today and not self.pdate   # no prices this pass: keep the day's last values
        self.macro["news_watch"] = {
            "date": self.today, "checked_at": now.strftime("%H:%M"),
            "reader": "Claude" if (self.claude_used or os.environ.get("ANTHROPIC_API_KEY")) else "keyword rules",
            "index_change": self.prices.get(config.INDEX, {}).get("chg") if self.pdate else None,
            "prices_as_of": now.strftime("%H:%M") + " (about 20 minutes delayed)" if self.pdate else (prev_nw.get("prices_as_of") if keep else None),
            "shock": bool(getattr(self, "shock", False)),
            "headlines": sorted(self.day_headlines, key=lambda h: h.get("published", h.get("time", "")), reverse=True)[:80],
            "announcements": self.anns_today, "actions": self.actions,
            "model_today": self.model_today() if self.pdate else (prev_nw.get("model_today", {}) if keep else {}),
            "model_today_fresh": self.model_today(self.fstates, "fresh") if (self.pdate and self.fstates) else (prev_nw.get("model_today_fresh", {}) if keep else {}),
            "open_fills": self.open_fills,
            "intervals": {"announcements_min": self.ANN_EVERY // 60, "prices_min": self.PRICE_EVERY // 60,
                          "headlines_min": self.HEAD_EVERY // 60},
        }
        archive_news(self.today, self.day_headlines, self.anns_today, self.actions,
                     self.macro["news_watch"]["index_change"])
        summary_p = config.SITE_DATA_DIR / "summary.json"
        prev = json.loads(summary_p.read_text()) if summary_p.exists() else {}
        md = SimpleNamespace(source="live", fundamentals_asof=prev.get("fundamentals_asof", ""), macro=self.macro)
        report.build_site(self.states, self.bench, self.meta["live_start"], md, notes=prev.get("notes"))
        if self.fstates:
            save_states(self.fmeta, self.fstates, self.fbench, config.FRESH_STATE_DIR)
            fprev_p = config.SITE_DATA_DIR / "fresh" / "summary.json"
            fprev = json.loads(fprev_p.read_text()) if fprev_p.exists() else {}
            report.build_site(self.fstates, self.fbench, self.fmeta["live_start"], md,
                              out_dir=config.SITE_DATA_DIR / "fresh", notes=fprev.get("notes"), write_macro=False)


def publish(message):
    """Commit and push, then ask GitHub to redeploy the page (Actions only)."""
    import subprocess
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    run = lambda *a: subprocess.run(list(a), capture_output=True, text=True)
    run("git", "add", "data", "site/data")
    if run("git", "diff", "--cached", "--quiet").returncode == 0:
        return
    run("git", "commit", "-m", message)
    for _ in range(3):
        if run("git", "pull", "--rebase", "-X", "theirs").returncode == 0 and run("git", "push").returncode == 0:
            break
        time.sleep(5)
    try:
        import requests
        repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
        requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/publish.yml/dispatches",
                      headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
                      json={"ref": "main"}, timeout=20)
    except Exception as e:
        log.warning("Could not trigger page publish: %s", e)


def market_open(now):
    d = now.date().isoformat()
    if now.weekday() >= 5 or d in config.ASX_HOLIDAYS:
        return False
    end = now.replace(hour=14, minute=10) if d in config.ASX_EARLY_CLOSE else now.replace(hour=16, minute=5)
    return now.replace(hour=10, minute=0) <= now <= end


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="run even if the ASX is closed")
    ap.add_argument("--once", action="store_true", help="one pass instead of looping through the session")
    ap.add_argument("--headlines", action="store_true", help="only save the latest headlines, then stop")
    ap.add_argument("--tiles", action="store_true", help="only refresh the market tiles, then stop")
    ap.add_argument("--backfill", type=int, default=0, help="fill the news archive for this many past days, then stop")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.headlines:   # out-of-hours headline check (the news watch covers trading hours)
        now = datetime.now(SYD)
        if market_open(now) and not args.force:
            log.info("Market open: the news watch is collecting headlines.")
            return 0
        heads = fetch_headlines(hours=6)
        by_day = {}
        for h in heads:
            by_day.setdefault(h.get("date") or now.date().isoformat(), []).append(h)
        for day, hs in sorted(by_day.items()):
            archive_news(day, hs)
        log.info("Saved %d headlines", len(heads))
        publish(f"Headlines {now:%Y-%m-%d %H:%M}")
        return 0
    if args.tiles:   # pre-open: pick up last night's US closes for the market tiles
        p = config.SITE_DATA_DIR / "macro.json"
        macro = json.loads(p.read_text()) if p.exists() else {}
        refresh_market_tiles(macro.get("markets", []))
        p.write_text(json.dumps(macro, default=str))
        try:   # overnight and early-morning headlines for today's news page
            archive_news(datetime.now(SYD).date().isoformat(), fetch_headlines(hours=12))
        except Exception as e:
            log.warning("Morning headlines failed: %s", e)
        publish(f"Market tiles {datetime.now(SYD):%Y-%m-%d %H:%M}")
        return 0
    if args.backfill:
        backfill_news(args.backfill)
        publish(f"News archive backfill ({args.backfill} days)")
        return 0
    now = datetime.now(SYD)
    if not args.force and not market_open(now):
        log.info("ASX is closed (%s Sydney); nothing to do", now.strftime("%a %H:%M"))
        return 0
    try:
        w = Watch()
    except SystemExit as e:
        log.info(str(e))
        return 0
    if args.once:
        w.tick(time.time(), force_all=True)
        w.persist()
        publish(f"News watch {datetime.now(SYD):%Y-%m-%d %H:%M}")
        return 0
    # loop until the end of this half-session (13:00 or 16:05 Sydney time)
    end = (now.replace(hour=13, minute=0, second=0) if now < now.replace(hour=12, minute=55)
           else now.replace(hour=16, minute=5, second=0))
    if now.date().isoformat() in config.ASX_EARLY_CLOSE:
        end = min(end, now.replace(hour=14, minute=10, second=0))
    log.info("News watch running until %s Sydney time", end.strftime("%H:%M"))
    first = True
    while datetime.now(SYD) < end:
        try:
            changed, traded = w.tick(time.time(), force_all=first)
            first = False
            due = time.time() - w.last["publish"] >= w.PUBLISH_EVERY
            if traded or (changed and due) or due:
                w.persist()
                publish(f"News watch {datetime.now(SYD):%Y-%m-%d %H:%M}" + (" (trade)" if traded else ""))
                w.last["publish"] = time.time()
        except Exception as e:
            log.exception("News watch pass failed, continuing: %s", e)
        time.sleep(30)
    w.persist()
    publish(f"News watch {datetime.now(SYD):%Y-%m-%d %H:%M} (session end)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
