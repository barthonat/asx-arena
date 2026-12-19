"""The four roles' rules. Every score comes with a list of plain-English checks,
so each decision can be explained later.

All features use only data up to the decision date (rolling windows look back,
ASIC short data is lagged 4 trading days to match its publication delay).
"""
from __future__ import annotations

import math
import numpy as np
import pandas as pd

from . import config
from .marketdata import MarketData

WHY = {
    "above_200": "Pros treat price above its 200-day average as the basic test of a long-term uptrend.",
    "ma50_200": "When the 50-day average is above the 200-day, the medium-term trend agrees with the long-term one.",
    "momentum": "Stocks that rose most over the past year (skipping the last month) have tended to keep outperforming: the momentum factor.",
    "near_high": "Leaders usually trade near their highs; stocks far below them are often in trouble.",
    "roe": "Return on equity shows how much profit a company makes from shareholders' money. Quality managers want it high and steady.",
    "debt": "Moderate debt lets a company survive bad years. Not applied to banks and insurers, whose balance sheets work differently.",
    "cash": "Profit backed by operating cash flow is more trustworthy. Weak cash conversion is an early warning sign.",
    "pe": "Paying less than similar companies for each dollar of earnings leaves room for error: the value check.",
    "yield": "Dividends are a large part of ASX returns. Franking credits add more but aren't shown here.",
    "event": "A big jump on heavy volume usually means real news, often results or guidance, that changed expectations.",
    "held": "If the price holds above the news-day low, buyers still believe the news.",
    "drift": "After good news, prices often keep drifting up as analysts upgrade forecasts.",
    "no_bad": "A later sharp drop on heavy volume suggests the good news has been overtaken.",
    "announcement": "Linking the move to an official ASX announcement confirms the news, rather than a rumour.",
    "short_level": "Short interest is the share of stock sold short. Above about 8%, managers such as Firetrail call it crowded.",
    "short_change": "Rising short interest means professional bears are building positions.",
    "rel_strength": "Beating the ASX 200 over three months confirms that buyers outnumber sellers.",
    "substantial": "A new 5% holder means a large investor has been buying.",
}


def _pct(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.1f}%"


def _num(x, nd=2):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def check(name, value, passed, key):
    return {"name": name, "value": value, "pass": passed, "why": WHY.get(key, "")}


class Features:
    """Pre-computed indicators for the whole price panel."""

    def __init__(self, md: MarketData):
        C, V, L = md.close, md.volume, md.low
        B = md.bench_close.reindex(C.index).ffill()
        self.md = md
        self.C, self.L = C, L
        self.B = B
        self.ma50 = C.rolling(50, min_periods=40).mean()
        self.ma200 = C.rolling(200, min_periods=160).mean()
        self.mom = C.shift(21) / C.shift(252) - 1
        self.ex63 = (C / C.shift(63) - 1).sub(B / B.shift(63) - 1, axis=0)
        self.high252 = C.rolling(252, min_periods=120).max()
        self.dist_high = 1 - C / self.high252
        vol50 = V.rolling(50, min_periods=20).mean()
        self.vol_ratio = V / vol50.shift(1)
        self.turnover = (C * V).rolling(50, min_periods=20).mean()
        self.count = C.notna().cumsum()
        r1 = C.pct_change(fill_method=None)
        self.ex1 = r1.sub(B.pct_change(fill_method=None), axis=0)
        pos = (self.ex1 >= 0.04) & (self.vol_ratio >= 2.5)
        neg = (self.ex1 <= -0.04) & (self.vol_ratio >= 2.5)
        idx = np.arange(len(C))[:, None]
        self.last_pos = pd.DataFrame(np.where(pos, idx, np.nan), index=C.index, columns=C.columns).ffill()
        self.last_neg = pd.DataFrame(np.where(neg, idx, np.nan), index=C.index, columns=C.columns).ffill()
        # shorts: align to trading days, then lag 4 days for publication delay
        if md.shorts is not None and len(md.shorts):
            s = md.shorts.reindex(columns=C.columns)
            s = s.reindex(C.index.union(s.index)).ffill(limit=15).reindex(C.index)
            self.shorts = s.shift(4)
        else:
            self.shorts = None
        # market regime
        I = md.index_close.reindex(C.index).ffill()
        self.index_up = I > I.rolling(200, min_periods=150).mean()
        ivol = I.pct_change(fill_method=None).rolling(63, min_periods=40).std()
        self.index_calm = ivol <= ivol.rolling(252, min_periods=120).median()
        # fundamentals (latest snapshot)
        self.fund = {}
        for t in C.columns:
            f = md.fundamentals.get(t) or {}
            sector = md.sectors.get(t) or f.get("sector") or "Unknown"
            fin = any(w in str(sector).lower() for w in ("financial", "bank", "insur"))
            ocf, ni = f.get("operatingCashflow"), f.get("netIncomeToCommon")
            conv = (ocf / ni) if (ocf is not None and ni and ni > 0) else None
            de = f.get("debtToEquity")
            self.fund[t] = {
                "roe": f.get("returnOnEquity"), "de": (de / 100.0) if de is not None else None,
                "conv": conv, "eps": f.get("trailingEps"), "div": f.get("dividendRate"),
                "sector": sector, "fin": fin, "eg": f.get("earningsGrowth"),
            }
        eps = pd.Series({t: (self.fund[t]["eps"] if (self.fund[t]["eps"] or 0) > 0 else np.nan) for t in C.columns})
        self.pe = C.div(eps, axis=1)
        sect = pd.Series({t: self.fund[t]["sector"] for t in C.columns})
        self.pe_sector_med = self.pe.T.groupby(sect).transform("median").T

    # ------------------------------------------------------------------
    def regime(self, i):
        up = bool(self.index_up.iloc[i]) if not pd.isna(self.index_up.iloc[i]) else True
        calm = bool(self.index_calm.iloc[i]) if not pd.isna(self.index_calm.iloc[i]) else True
        return ("Uptrend" if up else "Downtrend") + (", calm" if calm else ", volatile")

    def market_up(self, i):
        v = self.index_up.iloc[i]
        return True if pd.isna(v) else bool(v)

    def universe(self, i, top_n):
        cnt, to = self.count.iloc[i], self.turnover.iloc[i]
        ok = (cnt >= config.MIN_HISTORY) & (to >= config.MIN_TURNOVER) & self.C.iloc[i].notna()
        names = list(ok[ok].index)
        if top_n and len(names) > top_n:
            names = list(to[names].sort_values(ascending=False).index[:top_n])
        return names


def _rank(series: pd.Series, ascending=True):
    return series.rank(pct=True, ascending=ascending)


# ----------------------------------------------------------------------
# role scorers: return {ticker: {"score", "eligible", "checks", "facts"}}
# ----------------------------------------------------------------------
def score_trend(F: Features, i, uni):
    C = F.C.iloc[i][uni]
    mom = F.mom.iloc[i][uni]
    mom_pct = _rank(mom)
    out = {}
    for t in uni:
        c, m50, m200 = C[t], F.ma50.iloc[i][t], F.ma200.iloc[i][t]
        mp, dh = mom_pct.get(t, np.nan), F.dist_high.iloc[i][t]
        checks = [
            check("Price above 200-day average", f"${c:.2f} vs ${m200:.2f}", bool(c > m200), "above_200"),
            check("50-day average above 200-day", f"${m50:.2f} vs ${m200:.2f}", bool(m50 > m200), "ma50_200"),
            check("12-month momentum in top 30%", f"{_pct(mom[t])} (better than {mp * 100:.0f}% of stocks)" if not pd.isna(mp) else "n/a",
                  bool(mp >= 0.70) if not pd.isna(mp) else False, "momentum"),
            check("Within 15% of 52-week high", f"{_pct(dh)} below high", bool(dh <= 0.15) if not pd.isna(dh) else False, "near_high"),
        ]
        out[t] = {"score": float(mp) if not pd.isna(mp) else 0.0,
                  "eligible": all(x["pass"] for x in checks), "checks": checks}
    return out


def score_quality(F: Features, i, uni):
    C = F.C.iloc[i]
    rows = {}
    for t in uni:
        f = F.fund.get(t, {})
        eps = f.get("eps")
        pe = C[t] / eps if eps and eps > 0 else None
        div = f.get("div")
        rows[t] = {**f, "pe": pe, "yield": (div / C[t]) if div else 0.0}
    df = pd.DataFrame(rows).T
    pe = pd.to_numeric(df["pe"], errors="coerce")
    sector_med = pe.groupby(df["sector"]).transform("median")
    df["pe_rel"] = pe / sector_med
    parts = []
    for col, asc in (("roe", True), ("de", False), ("conv", True), ("pe_rel", False), ("yield", True)):
        parts.append(_rank(pd.to_numeric(df[col], errors="coerce"), ascending=asc))
    score = pd.concat(parts, axis=1).mean(axis=1, skipna=True)
    out = {}
    for t in uni:
        r = df.loc[t]
        if r["roe"] is None or pd.isna(r["roe"]) or pd.isna(pe.get(t)):
            out[t] = {"score": 0.0, "eligible": False,
                      "checks": [check("Fundamentals available", "missing from free data", False, "roe")]}
            continue
        fin = bool(r["fin"])
        checks = [check("Return on equity at least 12%", _pct(r["roe"]), bool(r["roe"] >= 0.12), "roe")]
        if fin:
            checks.append(check("Debt check", "not applied (financial company)", None, "debt"))
            checks.append(check("Cash conversion check", "not applied (financial company)", None, "cash"))
        else:
            de, conv = r["de"], r["conv"]
            checks.append(check("Debt below 1.5x equity", f"{_num(de)}x" if de is not None else "n/a",
                                bool(de is not None and not pd.isna(de) and de <= 1.5), "debt"))
            checks.append(check("Operating cash flow at least 80% of profit", f"{_num(conv)}x" if conv is not None else "n/a",
                                bool(conv is not None and not pd.isna(conv) and conv >= 0.8), "cash"))
        pr = r["pe_rel"]
        checks.append(check("P/E no more than 10% above sector median",
                            f"P/E {pe[t]:.1f} vs sector {sector_med[t]:.1f}", bool(pr <= 1.10), "pe"))
        checks.append(check("Dividend yield (cash, before franking)", _pct(r["yield"]), None, "yield"))
        out[t] = {"score": float(score.get(t, 0) or 0),
                  "eligible": all(x["pass"] is not False for x in checks),
                  "checks": checks, "facts": {"pe_rel": float(pr)}}
    return out


def _announcements_near(md, t, day, window=1):
    from datetime import timedelta
    d0 = (day - timedelta(days=window)).date().isoformat()
    d1 = (day + timedelta(days=window)).date().isoformat()
    return [a for a in md.announcements.get(t, []) if d0 <= a["date"] <= d1]


def score_earnings(F: Features, i, uni):
    md = F.md
    C, B = F.C, F.B
    out, drifts = {}, {}
    for t in uni:
        lp, ln = F.last_pos.iloc[i][t], F.last_neg.iloc[i][t]
        if pd.isna(lp) or i - lp > 60:
            out[t] = {"score": 0.0, "eligible": False,
                      "checks": [check("News-driven jump in the last 60 trading days", "none", False, "event")]}
            continue
        lp = int(lp)
        ev_day = C.index[lp]
        base = C[t].iloc[lp - 1]
        drift = C[t].iloc[i] / base - B.iloc[i] / B.iloc[lp - 1]
        ev_low = F.L[t].iloc[lp]
        anns = _announcements_near(md, t, ev_day)
        drifts[t] = drift
        checks = [
            check("News-driven jump in the last 60 trading days",
                  f"{ev_day.date()}: {_pct(F.ex1[t].iloc[lp])} vs market on {F.vol_ratio[t].iloc[lp]:.1f}x normal volume", True, "event"),
            check("Gain held above the news-day low", f"${C[t].iloc[i]:.2f} vs low ${ev_low:.2f}", bool(C[t].iloc[i] >= ev_low), "held"),
            check("Still beating the market since the news", _pct(drift), bool(drift > 0), "drift"),
            check("No later sharp drop on heavy volume", "none" if (pd.isna(ln) or ln < lp) else f"drop on {C.index[int(ln)].date()}",
                  bool(pd.isna(ln) or ln < lp), "no_bad"),
            check("Matching ASX announcement", anns[0]["headline"][:90] if anns else "none found in saved announcements",
                  None, "announcement"),
        ]
        out[t] = {"score": 0.0, "eligible": all(x["pass"] is not False for x in checks), "checks": checks,
                  "facts": {"event_idx": lp, "event_low": float(ev_low)}}
    if drifts:
        dr = _rank(pd.Series(drifts))
        for t, v in dr.items():
            rec = 1 - (i - out[t]["facts"]["event_idx"]) / 60
            out[t]["score"] = float(0.6 * v + 0.4 * rec)
    return out


def score_positioning(F: Features, i, uni):
    md = F.md
    ex = F.ex63.iloc[i][uni]
    have_shorts = F.shorts is not None and F.shorts.iloc[i][uni].notna().sum() > 10
    s_now = F.shorts.iloc[i][uni] if have_shorts else pd.Series(np.nan, index=uni)
    s_chg = (s_now - F.shorts.iloc[max(i - 10, 0)][uni]) if have_shorts else pd.Series(np.nan, index=uni)
    score = 0.4 * _rank(s_now, False).fillna(0.5) + 0.3 * _rank(s_chg, False).fillna(0.5) + 0.3 * _rank(ex).fillna(0)
    day = F.C.index[i]
    out = {}
    for t in uni:
        sp, sc = s_now[t], s_chg[t]
        checks = []
        if have_shorts:
            checks.append(check("Short interest at or below 5%", _pct(sp / 100) if not pd.isna(sp) else "not reported",
                                bool(not pd.isna(sp) and sp <= 5.0), "short_level"))
            checks.append(check("Short interest not rising (2 weeks)", f"{sc:+.2f} points" if not pd.isna(sc) else "n/a",
                                bool(not pd.isna(sc) and sc <= 0.5), "short_change"))
        else:
            checks.append(check("ASIC short data", "unavailable; using price confirmation only", None, "short_level"))
        checks.append(check("Beating the ASX 200 over 3 months", _pct(ex[t]), bool(ex[t] > 0) if not pd.isna(ex[t]) else False, "rel_strength"))
        checks.append(check("Price above 200-day average", f"${F.C[t].iloc[i]:.2f} vs ${F.ma200[t].iloc[i]:.2f}",
                            bool(F.C[t].iloc[i] > F.ma200[t].iloc[i]), "above_200"))
        from datetime import timedelta
        recent = [a for a in md.announcements.get(t, [])
                  if (day - timedelta(days=30)).date().isoformat() <= a["date"] <= day.date().isoformat()
                  and "becoming a substantial" in a["headline"].lower()]
        bonus = 0.1 if recent else 0.0
        checks.append(check("New substantial holder in last 30 days", recent[0]["headline"][:80] if recent else "none", None, "substantial"))
        out[t] = {"score": float(score[t] + bonus), "eligible": all(x["pass"] is not False for x in checks), "checks": checks,
                  "facts": {"short": None if pd.isna(sp) else float(sp)}}
    return out


SCORERS = {"trend": score_trend, "quality": score_quality, "earnings": score_earnings, "positioning": score_positioning}


# ----------------------------------------------------------------------
# thesis breaks, checked every day for each holding
# ----------------------------------------------------------------------
def thesis_break(role, F: Features, i, t, pos):
    C = F.C[t].iloc[i]
    if pd.isna(C):
        return None
    if role == "trend":
        m200 = F.ma200[t].iloc[i]
        if C < m200:
            return f"Trend broke: price ${C:.2f} closed below its 200-day average ${m200:.2f}."
    elif role == "quality":
        pe, med = F.pe[t].iloc[i], F.pe_sector_med[t].iloc[i]
        if not pd.isna(pe) and not pd.isna(med) and pe > 1.5 * med:
            return f"Valuation stretched: P/E {pe:.1f} is more than 1.5x the sector median {med:.1f}."
    elif role == "earnings":
        low = pos.get("event_low")
        if low and C < low:
            return f"News move reversed: price ${C:.2f} fell below the news-day low ${low:.2f}."
        ln = F.last_neg[t].iloc[i]
        if not pd.isna(ln) and int(ln) == i:
            return f"Sharp drop on heavy volume today ({F.ex1[t].iloc[i] * 100:.1f}% vs market): the news story has changed."
    elif role == "positioning":
        if F.shorts is not None:
            s = F.shorts[t].iloc[i]
            s0 = F.shorts[t].iloc[max(i - 10, 0)]
            if not pd.isna(s) and s > 8:
                return f"Short sellers piled in: short interest {s:.1f}% is above the 8% crowded level."
            if not pd.isna(s) and not pd.isna(s0) and s - s0 > 1.5:
                return f"Short interest jumped {s - s0:.1f} points in two weeks."
    return None
