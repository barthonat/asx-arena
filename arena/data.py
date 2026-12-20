"""Free data fetchers. Every fetcher fails softly: a broken source is logged and
the models carry on with whatever is still available.

Sources (all free):
  - Yahoo Finance via yfinance: prices, basic fundamentals, macro markets
  - ASX announcements: the JSON feed behind asx.com.au's announcements page
  - ASIC: daily aggregated short position reports (published 4 trading days late)
  - Google News RSS: headlines per company
  - RBA: cash rate table
Everything fetched is saved to data/history and data/snapshots with the date it
was collected, so the project builds its own point-in-time history over time.
"""
from __future__ import annotations

import io
import json
import logging
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

from . import config
from .marketdata import MarketData

log = logging.getLogger("arena.data")
UA = {"User-Agent": "Mozilla/5.0 (personal research project; asx-arena)"}

# Fallback universe if the ASX 200 list can't be downloaded. Large, long-listed
# companies only; the real list is refreshed from Wikipedia on each run.
SEED_UNIVERSE = {
    "BHP": "BHP Group", "CBA": "Commonwealth Bank", "CSL": "CSL", "NAB": "National Australia Bank",
    "WBC": "Westpac", "ANZ": "ANZ Group", "WES": "Wesfarmers", "MQG": "Macquarie Group",
    "WDS": "Woodside Energy", "RIO": "Rio Tinto", "FMG": "Fortescue", "TLS": "Telstra",
    "WOW": "Woolworths", "GMG": "Goodman Group", "TCL": "Transurban", "ALL": "Aristocrat Leisure",
    "QBE": "QBE Insurance", "STO": "Santos", "COL": "Coles Group", "REA": "REA Group",
    "XRO": "Xero", "SUN": "Suncorp", "IAG": "Insurance Australia Group", "RMD": "ResMed",
    "NST": "Northern Star", "JHX": "James Hardie", "COH": "Cochlear", "SHL": "Sonic Healthcare",
    "ASX": "ASX Ltd", "BXB": "Brambles", "ORG": "Origin Energy", "AMC": "Amcor",
    "S32": "South32", "MIN": "Mineral Resources", "PLS": "Pilbara Minerals", "EVN": "Evolution Mining",
    "CPU": "Computershare", "TWE": "Treasury Wine", "QAN": "Qantas", "SCG": "Scentre Group",
    "SGP": "Stockland", "MGR": "Mirvac", "WTC": "WiseTech Global", "CAR": "CAR Group",
    "JBH": "JB Hi-Fi", "NXT": "NextDC", "APA": "APA Group", "AGL": "AGL Energy",
    "SEK": "Seek", "TPG": "TPG Telecom", "LYC": "Lynas", "IGO": "IGO", "WHC": "Whitehaven Coal",
    "BSL": "BlueScope", "ORI": "Orica", "SOL": "Soul Patts", "HVN": "Harvey Norman",
    "PME": "Pro Medicus", "TNE": "TechnologyOne", "BEN": "Bendigo and Adelaide Bank",
}


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _yf_cache(yf):
    """Give yfinance a private cache folder; its shared default can lock up
    ('database is locked') when many tickers download in parallel."""
    import tempfile
    try:
        yf.set_tz_cache_location(tempfile.mkdtemp(prefix="yf-cache-"))
    except Exception:
        pass


def _get(url, params=None, timeout=20, retries=2):
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200:
                return r
            log.warning("GET %s -> %s", url, r.status_code)
        except Exception as e:  # network errors
            log.warning("GET %s failed: %s", url, e)
        time.sleep(1.5 * (attempt + 1))
    return None


def _write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=str))


def _read_json(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


# ----------------------------------------------------------------------------
# universe
# ----------------------------------------------------------------------------
def fetch_universe() -> pd.DataFrame:
    """ASX 200 constituents: columns code, name, sector."""
    path = config.HISTORY_DIR / "universe.csv"
    r = _get("https://en.wikipedia.org/wiki/S%26P/ASX_200")
    if r is not None:
        try:
            for t in pd.read_html(io.StringIO(r.text)):
                cols = {c.lower(): c for c in map(str, t.columns)}
                code_col = next((cols[c] for c in cols if c in ("code", "asx code", "ticker")), None)
                name_col = next((cols[c] for c in cols if "company" in c or c == "name"), None)
                if code_col and name_col and len(t) >= 150:
                    sec_col = next((cols[c] for c in cols if "sector" in c), None)
                    df = pd.DataFrame({
                        "code": t[code_col].astype(str).str.strip().str.upper(),
                        "name": t[name_col].astype(str).str.strip(),
                        "sector": t[sec_col].astype(str) if sec_col else "",
                    })
                    df = df[df.code.str.fullmatch(r"[A-Z0-9]{3,4}")]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    df.to_csv(path, index=False)
                    log.info("Universe: %d stocks from Wikipedia", len(df))
                    return df
        except Exception as e:
            log.warning("Universe parse failed: %s", e)
    if path.exists():
        log.warning("Using saved universe list")
        return pd.read_csv(path).fillna("")
    log.warning("Using built-in fallback universe (%d stocks)", len(SEED_UNIVERSE))
    return pd.DataFrame({"code": list(SEED_UNIVERSE), "name": list(SEED_UNIVERSE.values()), "sector": ""})


# ----------------------------------------------------------------------------
# prices
# ----------------------------------------------------------------------------
def fetch_prices(tickers, period="3y"):
    import yfinance as yf
    _yf_cache(yf)
    df = yf.download(tickers, period=period, auto_adjust=True, group_by="column",
                     threads=True, progress=False)
    if df is None or df.empty:
        raise RuntimeError("Yahoo Finance returned no price data")
    out = {}
    for f in ["Open", "High", "Low", "Close", "Volume"]:
        x = df[f] if isinstance(df.columns, pd.MultiIndex) else df[[f]].rename(columns={f: tickers[0]})
        x.index = pd.to_datetime(x.index).tz_localize(None).normalize()
        out[f.lower()] = x.sort_index()
    return out


def record_close_history(close: pd.DataFrame):
    """Append the latest closes to a point-in-time file (never rewritten)."""
    path = config.HISTORY_DIR / "close_pit.csv"
    last = close.iloc[-1].dropna()
    row = pd.DataFrame({"date": close.index[-1].date().isoformat(), "collected": date.today().isoformat(),
                        "ticker": last.index, "close": last.values})
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        prev = pd.read_csv(path, usecols=["date"])
        if row.date.iloc[0] in set(prev.date):
            return
    row.to_csv(path, mode="a", header=not path.exists(), index=False)


# ----------------------------------------------------------------------------
# fundamentals (weekly)
# ----------------------------------------------------------------------------
FUND_FIELDS = ["returnOnEquity", "debtToEquity", "operatingCashflow", "netIncomeToCommon",
               "trailingEps", "dividendRate", "sector", "industry", "longName", "earningsGrowth",
               "revenueGrowth", "profitMargins", "marketCap"]


def fetch_fundamentals(tickers, max_age_days=7):
    import yfinance as yf
    _yf_cache(yf)
    path = config.HISTORY_DIR / "fundamentals_latest.json"
    saved = _read_json(path, {})
    asof = saved.get("_asof")
    if asof and (date.today() - date.fromisoformat(asof)).days < max_age_days:
        return saved
    data = {"_asof": date.today().isoformat()}
    failures = 0
    for i, t in enumerate(tickers):
        try:
            info = yf.Ticker(t).info or {}
            data[t] = {k: info.get(k) for k in FUND_FIELDS}
        except Exception as e:
            failures += 1
            data[t] = saved.get(t, {})
            if failures > 25:
                log.warning("Fundamentals: too many failures, keeping old values for the rest")
                for t2 in tickers[i + 1:]:
                    data[t2] = saved.get(t2, {})
                break
        time.sleep(0.4)
    _write_json(path, data)
    _write_json(config.SNAPSHOT_DIR / data["_asof"] / "fundamentals.json", data)
    return data


# ----------------------------------------------------------------------------
# ASIC short positions
# ----------------------------------------------------------------------------
def _parse_asic(raw: bytes):
    encs = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "latin-1")
    for enc in encs:
        try:
            text = raw.decode(enc)
        except Exception:
            continue
        for sep in ("\t", ","):
            try:
                df = pd.read_csv(io.StringIO(text), sep=sep)
            except Exception:
                continue
            cols = {c.lower().strip(): c for c in df.columns}
            code = next((cols[c] for c in cols if "code" in c), None)
            pct = next((cols[c] for c in cols if "%" in c), None)
            if code and pct and code != pct:
                s = pd.to_numeric(df[pct].astype(str).str.replace("%", ""), errors="coerce")
                out = pd.Series(s.values, index=df[code].astype(str).str.strip().str.upper() + ".AX").dropna()
                if len(out):
                    return out
    return None


def fetch_asic_day(d: date):
    ymd = d.strftime("%Y%m%d")
    for n in ("001", "002"):
        url = f"https://download.asic.gov.au/short-selling/RR{ymd}-{n}-SSDailyAggShortPos.csv"
        r = _get(url, retries=0, timeout=15)
        if r is not None:
            s = _parse_asic(r.content)
            if s is not None and len(s):
                return s
    return None


def update_shorts(trading_dates, backfill_weekly_days=0, keep=None, max_fetch=600):
    """Keep data/history/shorts.csv.gz up to date. Returns DataFrame date x ticker (%).
    backfill_weekly_days: also fetch one file a week over that many past trading days."""
    path = config.HISTORY_DIR / "shorts.csv.gz"
    old_path = config.HISTORY_DIR / "shorts.csv"
    if path.exists():
        hist = pd.read_csv(path, parse_dates=["date"])
    elif old_path.exists():
        hist = pd.read_csv(old_path, parse_dates=["date"])
    else:
        hist = pd.DataFrame(columns=["date", "ticker", "pct"])
    have = set(pd.to_datetime(hist["date"]).dt.date) if len(hist) else set()
    tds = [pd.Timestamp(x).date() for x in trading_dates]
    wanted = [d for d in tds[-15:] if d not in have]          # recent days (published ~4 days late)
    if backfill_weekly_days:
        wanted += [d for d in tds[-backfill_weekly_days::5] if d not in have]
    wanted = sorted(set(wanted))[-max_fetch:]
    new_rows, misses = [], 0
    for d in wanted:
        sr = fetch_asic_day(d)
        if sr is None:
            misses += 1
            if misses > 12 and not new_rows:
                log.warning("ASIC short data unavailable; positioning models use price data only")
                break
            continue
        if keep is not None:
            sr = sr[sr.index.isin(keep)]
        new_rows.append(pd.DataFrame({"date": pd.Timestamp(d), "ticker": sr.index, "pct": sr.values}))
        time.sleep(0.25)
    if new_rows:
        hist = pd.concat([hist] + new_rows, ignore_index=True)
        hist["date"] = pd.to_datetime(hist["date"])
        hist = hist.drop_duplicates(["date", "ticker"], keep="last").sort_values(["date", "ticker"])
        path.parent.mkdir(parents=True, exist_ok=True)
        hist.to_csv(path, index=False, compression="gzip")
        if old_path.exists():
            old_path.unlink()
        log.info("ASIC short data: %d new days (%d dates stored)", len(new_rows), hist["date"].nunique())
    if not len(hist):
        return pd.DataFrame()
    hist["date"] = pd.to_datetime(hist["date"])
    return hist.pivot_table(index="date", columns="ticker", values="pct").sort_index()


# ----------------------------------------------------------------------------
# ASX announcements
# ----------------------------------------------------------------------------
RESULT_WORDS = ("half year", "half-year", "preliminary final", "annual report", "full year",
                "quarterly activities", "quarterly cash", "trading update", "guidance",
                "results", "earnings")


def _ann_url(item, code):
    for k, v in item.items():
        if isinstance(v, str) and "url" in k.lower() and v.startswith("http"):
            return v
    return f"https://www.marketindex.com.au/asx/{code.lower()}"


def fetch_announcements(codes, sleep=0.35):
    """Latest announcements per company, merged into a cumulative history file."""
    path = config.HISTORY_DIR / "announcements.json"
    hist = _read_json(path, {})
    fetched_any = False
    for code in codes:
        r = _get(f"https://asx.api.markitdigital.com/asx-research/1.0/companies/{code.lower()}/announcements",
                 params={"count": 20}, retries=0, timeout=15)
        if r is None:
            continue
        try:
            items = r.json().get("data", {}).get("items", [])
        except Exception:
            continue
        fetched_any = True
        t = code + ".AX"
        existing = {a["id"]: a for a in hist.get(t, [])}
        for it in items:
            aid = str(it.get("documentKey") or it.get("id") or (it.get("date", "") + it.get("headline", "")))
            types = it.get("announcementTypes") or it.get("announcementType") or []
            if isinstance(types, str):
                types = [types]
            existing[aid] = {
                "id": aid,
                "date": str(it.get("date", ""))[:10],
                "time": str(it.get("date", "")),
                "headline": it.get("headline", ""),
                "price_sensitive": bool(it.get("isPriceSensitive")),
                "types": types,
                "url": _ann_url(it, code),
            }
        hist[t] = sorted(existing.values(), key=lambda a: a["time"], reverse=True)[:400]
        time.sleep(sleep)
    if fetched_any:
        _write_json(path, hist)
    else:
        log.warning("ASX announcements feed unavailable this run")
    return hist


def classify_announcement(a):
    h = (a.get("headline", "") + " " + " ".join(a.get("types", []))).lower()
    if "becoming a substantial" in h:
        return "substantial_in"
    if "ceasing to be a substantial" in h:
        return "substantial_out"
    if "change in substantial" in h or "change of interests of substantial" in h:
        return "substantial_change"
    if "director" in h and ("interest" in h or "3y" in h):
        return "director"
    if "trading halt" in h:
        return "halt"
    if any(w in h for w in ("placement", "entitlement", "capital raising", "share purchase plan")):
        return "raising"
    if any(w in h for w in RESULT_WORDS):
        return "results"
    return "other"


# ----------------------------------------------------------------------------
# news (Google News RSS)
# ----------------------------------------------------------------------------
def fetch_news(tickers, names, per_ticker=6):
    import feedparser
    path = config.HISTORY_DIR / "news.json"
    hist = _read_json(path, {})
    for t in tickers:
        q = quote(f'"{names.get(t, t)}" ASX')
        url = f"https://news.google.com/rss/search?q={q}+when:14d&hl=en-AU&gl=AU&ceid=AU:en"
        try:
            feed = feedparser.parse(url, agent=UA["User-Agent"])
        except Exception:
            continue
        items = []
        for e in feed.entries[:per_ticker]:
            try:
                pub = datetime(*e.published_parsed[:6]).date().isoformat()
            except Exception:
                pub = ""
            items.append({"date": pub, "title": e.get("title", ""), "url": e.get("link", ""),
                          "source": (e.get("source") or {}).get("title", "")})
        old = {x["url"]: x for x in hist.get(t, [])}
        for x in items:
            old[x["url"]] = x
        hist[t] = sorted(old.values(), key=lambda x: x["date"], reverse=True)[:60]
        time.sleep(0.5)
    _write_json(path, hist)
    return hist


# ----------------------------------------------------------------------------
# macro
# ----------------------------------------------------------------------------
MACRO_TICKERS = {
    "^AXJO": "S&P/ASX 200", "^GSPC": "S&P 500 (overnight)", "AUDUSD=X": "AUD/USD",
    "^TNX": "US 10-year yield", "GC=F": "Gold (US$/oz)", "CL=F": "Oil (US$/bbl)",
    "HG=F": "Copper (US$/lb)", "TIO=F": "Iron ore (US$/t)",
}
MACRO_LINKS = [
    {"title": "RBA media releases and rate decisions", "url": "https://www.rba.gov.au/media-releases/"},
    {"title": "ABS Consumer Price Index", "url": "https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/consumer-price-index-australia"},
    {"title": "ABS Labour Force", "url": "https://www.abs.gov.au/statistics/labour/employment-and-unemployment/labour-force-australia"},
    {"title": "ASX 200 index changes (Market Index)", "url": "https://www.marketindex.com.au/asx200/announcements"},
    {"title": "ASIC short position reports", "url": "https://www.asic.gov.au/regulatory-resources/markets/short-selling/short-position-reports-table/"},
]


def _parse_rba(raw: bytes):
    import csv
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    rows_raw = list(csv.reader(io.StringIO(text)))
    title = next((r for r in rows_raw if r and r[0].strip().strip('"').lower() == "title"), None)
    if not title:
        return None
    col = next((i for i, c in enumerate(title) if "cash rate target" in c.lower()), None)
    if col is None:
        return None
    rows = []
    for r in rows_raw:
        if len(r) <= col or not r[col].strip():
            continue
        for fmt in ("%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"):
            try:
                rows.append((datetime.strptime(r[0].strip(), fmt).date(), float(r[col])))
                break
            except ValueError:
                continue
    if not rows:
        return None
    rows.sort()
    last_d, last = rows[-1]
    changes = [(d, v) for (d, v), (_, pv) in zip(rows[1:], rows[:-1]) if v != pv]
    prev_change = changes[-1] if changes else (last_d, last)
    before = next((v for d, v in reversed(rows) if d < prev_change[0]), last)
    return {"value": last, "date": prev_change[0].isoformat(), "previous": before,
            "direction": "rising" if last > before else "falling" if last < before else "steady"}


def fetch_rba_cash_rate():
    # F1 is the daily table; F1.1 holds monthly averages (fallback only)
    r = _get("https://www.rba.gov.au/statistics/tables/csv/f1-data.csv", retries=1) or \
        _get("https://www.rba.gov.au/statistics/tables/csv/f1.1-data.csv", retries=1)
    if r is None:
        return None
    try:
        out = _parse_rba(r.content)
        if out is None:
            log.warning("RBA cash rate: could not parse file (starts %r)", r.content[:120])
        return out
    except Exception as e:
        log.warning("RBA parse failed: %s", e)
        return None


def fetch_cash_rate_history():
    """RBA cash rate target history as a Series (% a year), saved to data/history."""
    path = config.HISTORY_DIR / "cash_rate.csv"
    import csv
    rows = {}
    for url in ("https://www.rba.gov.au/statistics/tables/csv/f1.1-data.csv",
                "https://www.rba.gov.au/statistics/tables/csv/f1-data.csv"):
        r = _get(url, retries=1)
        if r is None:
            continue
        raw = r.content
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig", errors="replace")
        lines = list(csv.reader(io.StringIO(text)))
        title = next((l for l in lines if l and l[0].strip().lower() == "title"), None)
        if not title:
            continue
        col = next((k for k, c in enumerate(title) if "cash rate target" in c.lower()), None)
        if col is None:
            continue
        for l in lines:
            if len(l) > col and l[col].strip():
                for fmt in ("%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%d"):
                    try:
                        rows[datetime.strptime(l[0].strip(), fmt).date()] = float(l[col])
                        break
                    except ValueError:
                        continue
    if rows:
        sr = pd.Series(rows).sort_index()
        sr.index = pd.to_datetime(sr.index)
        sr = sr[sr != sr.shift()]                  # keep change points only
        path.parent.mkdir(parents=True, exist_ok=True)
        sr.rename("cash_rate").to_csv(path, index_label="date")
        return sr
    if path.exists():
        d = pd.read_csv(path, parse_dates=["date"]).set_index("date")["cash_rate"]
        return d
    log.warning("No RBA cash rate history; cash earns no interest this run")
    return pd.Series(dtype=float)


def fetch_macro():
    import yfinance as yf
    _yf_cache(yf)
    out = {"markets": [], "links": MACRO_LINKS}
    for tk, label in MACRO_TICKERS.items():
        try:
            h = yf.Ticker(tk).history(period="1y", auto_adjust=False)["Close"].dropna()
            if len(h) < 30:
                continue
            last = float(h.iloc[-1])
            out["markets"].append({
                "ticker": tk, "name": label, "last": round(last, 4),
                "date": h.index[-1].date().isoformat(),
                "chg_1d": float(h.iloc[-1] / h.iloc[-2] - 1),
                "chg_1m": float(h.iloc[-1] / h.iloc[-22] - 1) if len(h) > 22 else None,
                "chg_1y": float(h.iloc[-1] / h.iloc[0] - 1),
                "above_200d": bool(last > h.tail(200).mean()) if len(h) >= 200 else None,
                "spark": [round(float(v), 4) for v in h.tail(63).values],
                "spark_from": h.tail(63).index[0].date().isoformat(),
                "status": "close", "as_of": h.index[-1].date().isoformat(),
            })
        except Exception as e:
            log.warning("Macro %s failed: %s", tk, e)
    out["rba_cash_rate"] = fetch_rba_cash_rate()
    return out


# ----------------------------------------------------------------------------
# assemble
# ----------------------------------------------------------------------------
def build_market_data(first_run: bool, period="3y", shorts_backfill_days=None,
                      with_announcements=True, with_macro=True) -> MarketData:
    uni = fetch_universe()
    tickers = [c + ".AX" for c in uni.code]
    names = {c + ".AX": n for c, n in zip(uni.code, uni.name)}
    log.info("Downloading %s of prices for %d stocks", period, len(tickers))
    px = fetch_prices(tickers + [config.BENCHMARK, config.INDEX], period=period)
    close = px["close"]
    good = [t for t in tickers if t in close.columns and close[t].notna().sum() > 60]
    record_close_history(close[good])

    fund = fetch_fundamentals(good)
    sectors = {}
    for t in good:
        f = fund.get(t) or {}
        sectors[t] = f.get("sector") or (uni.set_index("code").sector.get(t[:-3], "") or "Unknown")
        if f.get("longName"):
            names[t] = f["longName"]

    if shorts_backfill_days is None:
        shorts_backfill_days = config.REPLAY_DAYS + 30 if first_run else 0
    shorts = update_shorts(close.index, backfill_weekly_days=shorts_backfill_days, keep=set(good))
    ann = fetch_announcements([t[:-3] for t in good]) if with_announcements else _read_json(config.HISTORY_DIR / "announcements.json", {})
    macro = fetch_macro() if with_macro else {}
    cash_rate = fetch_cash_rate_history()

    md = MarketData(
        open=px["open"][good], close=close[good], high=px["high"][good], low=px["low"][good],
        volume=px["volume"][good],
        bench_open=px["open"][config.BENCHMARK], bench_close=close[config.BENCHMARK],
        index_close=close[config.INDEX].ffill() if config.INDEX in close else close[config.BENCHMARK],
        names=names, sectors=sectors,
        fundamentals={k: v for k, v in fund.items() if not k.startswith("_")},
        shorts=shorts, announcements=ann, news={}, macro=macro, source="live",
        fundamentals_asof=fund.get("_asof", ""), cash_rate=cash_rate,
    )
    return md


def attach_news(md: MarketData, tickers):
    md.news = fetch_news(sorted(set(tickers)), md.names)


def save_snapshot(md: MarketData, day: str):
    snap = config.SNAPSHOT_DIR / day
    _write_json(snap / "macro.json", md.macro)
    recent = {t: [a for a in v if a["date"] >= (date.fromisoformat(day) - timedelta(days=7)).isoformat()]
              for t, v in md.announcements.items()}
    _write_json(snap / "announcements.json", {t: v for t, v in recent.items() if v})
    if md.news:
        _write_json(snap / "news.json", md.news)
