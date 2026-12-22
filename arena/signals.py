"""The four roles' rules, written so they can be (a) explained in plain English
and (b) computed fast enough to test many rule settings over many years.

Each role has:
  vector(F, i, idx, P) -> score array, check matrix (1 pass / 0 fail / NaN not applied)
  describe(F, i, j, P)  -> human-readable value for each check of one stock
  thesis_break(...)     -> reason string if a holding should be sold today

P is the role's settings (see DEFAULTS). Training tunes these settings.
All features only use data up to the decision day; ASIC short data is lagged
4 trading days to match its publication delay.
"""
from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
import pandas as pd

from . import config
from .marketdata import MarketData

# ----------------------------------------------------------------------------
# tunable settings and their defaults
# ----------------------------------------------------------------------------
COMMON_DEFAULTS = {"stop_mult": 1.0, "review_mult": 1, "confirm_exits": True, "min_hold": 10}
DEFAULTS = {
    "trend": {"mom_top": 0.70, "near_high": 0.15, "exit_ma": 200},
    "quality": {"roe_min": 0.12, "de_max": 1.5, "conv_min": 0.8, "pe_rel_max": 1.10, "pe_exit": 1.5,
                "yield_max": 0.15, "pe_min": 3.0, "fall_max": 0.5},
    "earnings": {"jump": 0.04, "vol_mult": 2.5, "window": 60, "confirm_days": 2, "low_buffer": 0.05},
    "positioning": {"short_max": 5.0, "short_rise": 0.5, "crowded": 8.0, "jump_exit": 1.5},
}


def params_for(role, overrides=None):
    p = {**COMMON_DEFAULTS, **DEFAULTS[role]}
    p.update(overrides or {})
    return p


WHY = {
    "above_200": "Pros treat price above its 200-day average as the basic test of a long-term uptrend.",
    "ma50_200": "When the 50-day average is above the 200-day, the medium-term trend agrees with the long-term one.",
    "momentum": "Stocks that rose most over the past year (skipping the last month) have tended to keep outperforming: the momentum factor.",
    "near_high": "Leaders usually trade near their highs; stocks far below them are often in trouble.",
    "trap": "A dividend or earnings number that looks far too good usually means the share price has crashed and the figures are out of date. Professionals call this a value trap.",
    "knife": "A share price that has more than halved in a year usually means investors expect profits to shrink, so last year's cheap-looking figures can't be trusted. 'Don't catch a falling knife.'",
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


def _rank(a):
    """Percentile rank (0-1] of each value; NaN stays NaN."""
    a = np.asarray(a, dtype=float)
    out = np.full(a.shape, np.nan)
    ok = ~np.isnan(a)
    if ok.sum():
        out[ok] = pd.Series(a[ok]).rank(pct=True).values
    return out


class Features:
    """Indicators for the whole price panel, stored as numpy arrays (dates x tickers)."""

    def __init__(self, md: MarketData):
        C = md.close
        self.md = md
        self.tickers = list(C.columns)
        self.col = {t: j for j, t in enumerate(self.tickers)}
        self.dates = C.index
        B = md.bench_close.reindex(C.index).ffill()
        V, L = md.volume, md.low
        self.C = C.values
        self.Cf = C.ffill().values                # last known price (for valuations)
        self.O = md.open.values
        self.L = L.values
        self.B = B.values
        self.BO = md.bench_open.reindex(C.index).values
        self.ma50 = C.rolling(50, min_periods=40).mean().values
        self.ma200 = C.rolling(200, min_periods=160).mean().values
        self.mom = (C.shift(21) / C.shift(252) - 1).values
        self.ex63 = ((C / C.shift(63) - 1).sub(B / B.shift(63) - 1, axis=0)).values
        self.high252 = C.rolling(252, min_periods=120).max().values
        with np.errstate(invalid="ignore", divide="ignore"):
            self.dist_high = 1 - self.C / self.high252
        vol50 = V.rolling(50, min_periods=20).mean()
        self.vol_ratio = (V / vol50.shift(1)).values
        self.turnover = (C * V).rolling(50, min_periods=20).mean().values
        self.count = C.notna().cumsum().values
        r1 = C.pct_change(fill_method=None)
        self.ex1 = r1.sub(B.pct_change(fill_method=None), axis=0).values
        self._events = {}
        if md.shorts is not None and len(md.shorts):
            s = md.shorts.reindex(columns=C.columns)
            s = s.reindex(C.index.union(s.index)).ffill(limit=15).reindex(C.index)
            self.shorts = s.shift(4).values
        else:
            self.shorts = None
        I = md.index_close.reindex(C.index).ffill()
        self.index_up = (I > I.rolling(200, min_periods=150).mean()).values
        ivol = I.pct_change(fill_method=None).rolling(63, min_periods=40).std()
        self.index_calm = (ivol <= ivol.rolling(252, min_periods=120).median()).values
        n = len(self.tickers)
        self.roe, self.de, self.conv, self.eps = (np.full(n, np.nan) for _ in range(4))
        self.div = np.zeros(n)
        self.fin = np.zeros(n, bool)
        sec = []
        for j, t in enumerate(self.tickers):
            f = md.fundamentals.get(t) or {}
            s_ = md.sectors.get(t) or f.get("sector") or "Unknown"
            sec.append(s_)
            self.fin[j] = any(w in str(s_).lower() for w in ("financial", "bank", "insur"))
            ocf, ni = f.get("operatingCashflow"), f.get("netIncomeToCommon")
            if f.get("returnOnEquity") is not None:
                self.roe[j] = f["returnOnEquity"]
            if f.get("debtToEquity") is not None:
                self.de[j] = f["debtToEquity"] / 100.0
            if ocf is not None and ni and ni > 0:
                self.conv[j] = ocf / ni
            if (f.get("trailingEps") or 0) > 0:
                self.eps[j] = f["trailingEps"]
            self.div[j] = f.get("dividendRate") or 0.0
        self.sector = np.array(sec, dtype=object)
        with np.errstate(invalid="ignore", divide="ignore"):
            self.pe = self.Cf / self.eps
        sect = pd.Series(self.sector, index=self.tickers)
        self.pe_sector_med = pd.DataFrame(self.pe, index=C.index, columns=self.tickers).T.groupby(sect).transform("median").T.values

    def events(self, jump, vol_mult):
        """Index of the last positive / negative news-style jump, per day and stock."""
        key = (round(jump, 4), round(vol_mult, 3))
        if key not in self._events:
            with np.errstate(invalid="ignore"):
                pos = (self.ex1 >= jump) & (self.vol_ratio >= vol_mult)
                neg = (self.ex1 <= -jump) & (self.vol_ratio >= vol_mult)
            idx = np.arange(len(self.dates))[:, None].astype(float)
            lp = pd.DataFrame(np.where(pos, idx, np.nan)).ffill().values
            ln = pd.DataFrame(np.where(neg, idx, np.nan)).ffill().values
            self._events[key] = (lp, ln)
        return self._events[key]

    def regime(self, i):
        up = True if pd.isna(self.index_up[i]) else bool(self.index_up[i])
        calm = True if pd.isna(self.index_calm[i]) else bool(self.index_calm[i])
        return ("Uptrend" if up else "Downtrend") + (", calm" if calm else ", volatile")

    def market_up(self, i):
        v = self.index_up[i]
        return True if pd.isna(v) else bool(v)

    def universe(self, i, top_n):
        """Column indexes of tradeable stocks on day i, most-traded first."""
        to = np.nan_to_num(self.turnover[i])
        ok = (self.count[i] >= config.MIN_HISTORY) & (to >= config.MIN_TURNOVER) & ~np.isnan(self.C[i])
        idx = np.where(ok)[0]
        idx = idx[np.argsort(-to[idx], kind="stable")]
        return idx[:top_n] if top_n else idx


# ----------------------------------------------------------------------------
# role rules
# ----------------------------------------------------------------------------
NA = np.nan


def _ge(a, b):
    with np.errstate(invalid="ignore"):
        return np.where(np.isnan(a), 0.0, a >= b)


def _le(a, b):
    with np.errstate(invalid="ignore"):
        return np.where(np.isnan(a), 0.0, a <= b)


def _trend(F, i, idx, P):
    c, m50, m200 = F.C[i, idx], F.ma50[i, idx], F.ma200[i, idx]
    mp = _rank(F.mom[i, idx])
    with np.errstate(invalid="ignore"):
        checks = np.vstack([c > m200, m50 > m200, _ge(mp, P["mom_top"]), _le(F.dist_high[i, idx], P["near_high"])]).T.astype(float)
    return np.nan_to_num(mp), checks, {"mp": mp}


def _trend_desc(F, i, j, P, ex):
    mp = ex["mp"][ex["k"]]
    return [
        ("Price above 200-day average", f"${F.C[i, j]:.2f} vs ${F.ma200[i, j]:.2f}", "above_200"),
        ("50-day average above 200-day", f"${F.ma50[i, j]:.2f} vs ${F.ma200[i, j]:.2f}", "ma50_200"),
        (f"12-month momentum in top {100 - P['mom_top'] * 100:.0f}%",
         f"{_pct(F.mom[i, j])} (better than {mp * 100:.0f}% of stocks)" if not np.isnan(mp) else "n/a", "momentum"),
        (f"Within {P['near_high']:.0%} of 52-week high", f"{_pct(F.dist_high[i, j])} below high", "near_high"),
    ]


def _quality(F, i, idx, P):
    pe = F.pe[i, idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        pe_rel = pe / F.pe_sector_med[i, idx]
        yld = F.div[idx] / F.Cf[i, idx]
    roe, de, conv, fin = F.roe[idx], F.de[idx], F.conv[idx], F.fin[idx]
    have = ~np.isnan(roe) & ~np.isnan(pe)
    i1 = max(i - 252, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        chg1y = F.Cf[i, idx] / F.Cf[i1, idx] - 1
    not_trap = (np.nan_to_num(yld, nan=0.0) <= P.get("yield_max", 0.15)) & (np.nan_to_num(pe, nan=99.0) >= P.get("pe_min", 3.0))
    not_knife = np.isnan(chg1y) | (chg1y > -P.get("fall_max", 0.5))
    checks = np.vstack([
        np.where(have, _ge(roe, P["roe_min"]), 0.0),
        np.where(fin, NA, _le(de, P["de_max"])),
        np.where(fin, NA, _ge(conv, P["conv_min"])),
        np.where(have, _le(pe_rel, P["pe_rel_max"]), 0.0),
        np.where(have, not_trap, 0.0),
        not_knife.astype(float),
        np.full(len(idx), NA),
    ]).T.astype(float)
    parts = np.vstack([_rank(roe), _rank(-de), _rank(conv), _rank(-pe_rel), _rank(yld)])
    with np.errstate(invalid="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            m = np.nanmean(parts, axis=0)
    score = np.where(have, np.nan_to_num(m), 0.0)
    return score, checks, {"yield": yld, "have": have, "chg1y": chg1y}


def _quality_desc(F, i, j, P, ex):
    k = ex["k"]
    if not ex["have"][k]:
        return [("Fundamentals available", "missing from free data", "roe")] + [("", "", "")] * 6
    fin = F.fin[j]
    return [
        (f"Return on equity at least {P['roe_min']:.0%}", _pct(F.roe[j]), "roe"),
        ("Debt check" if fin else f"Debt below {P['de_max']:.1f}x equity",
         "not applied (financial company)" if fin else (f"{F.de[j]:.2f}x" if not np.isnan(F.de[j]) else "n/a"), "debt"),
        ("Cash conversion check" if fin else f"Operating cash flow at least {P['conv_min']:.0%} of profit",
         "not applied (financial company)" if fin else (f"{F.conv[j]:.2f}x" if not np.isnan(F.conv[j]) else "n/a"), "cash"),
        (f"P/E no more than {P['pe_rel_max'] - 1:.0%} above sector median", f"P/E {F.pe[i, j]:.1f} vs sector {F.pe_sector_med[i, j]:.1f}", "pe"),
        (f"Not too good to be true (dividend under {P.get('yield_max', 0.15):.0%}, P/E at least {P.get('pe_min', 3):.0f})",
         f"dividend {_pct(ex['yield'][k])}, P/E {F.pe[i, j]:.1f}", "trap"),
        (f"Price not down more than {P.get('fall_max', 0.5):.0%} in a year",
         _pct(ex["chg1y"][k]) + " over 12 months" if not np.isnan(ex["chg1y"][k]) else "not enough history", "knife"),
        ("Dividend yield (cash, before franking)", _pct(ex["yield"][k]), "yield"),
    ]


def _earnings(F, i, idx, P):
    lp_all, ln_all = F.events(P["jump"], P["vol_mult"])
    lp, ln = lp_all[i, idx], ln_all[i, idx]
    recent = ~np.isnan(lp) & ((i - np.nan_to_num(lp, nan=-1e9)) <= P["window"])
    lpi = np.where(recent, np.nan_to_num(lp), i).astype(int)
    prev = np.maximum(lpi - 1, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        drift = F.C[i, idx] / F.C[prev, idx] - F.B[i] / F.B[prev]
        ev_low = F.L[lpi, idx]
        held = F.C[i, idx] >= ev_low
    conf = int(P.get("confirm_days", 0) or 0)
    if conf > 0:
        # wait for proof: the jump must be at least `conf` days old and every close since must have held above the low
        recent = recent & ((i - lpi) >= conf)
        for k in np.where(recent)[0]:
            held[k] = bool(np.nanmin(F.C[lpi[k]:i + 1, idx[k]]) >= ev_low[k])
    with np.errstate(invalid="ignore", divide="ignore"):
        no_bad = np.isnan(ln) | (ln < lp)
        checks = np.vstack([recent, np.where(recent, held, 0), np.where(recent, np.nan_to_num(drift) > 0, 0),
                            np.where(recent, no_bad, 0), np.full(len(idx), NA)]).T.astype(float)
    rec = 1 - (i - lpi) / P["window"]
    score = np.where(recent, 0.6 * np.nan_to_num(_rank(np.where(recent, drift, np.nan))) + 0.4 * rec, 0.0)
    return score, checks, {"lp": lpi, "recent": recent, "drift": drift, "ev_low": ev_low, "ln": ln, "lpraw": lp}


def _earnings_desc(F, i, j, P, ex):
    k = ex["k"]
    if not ex["recent"][k]:
        return [(f"News-driven jump in the last {P['window']} trading days", "none", "event")] + [("", "", "")] * 4
    lp = int(ex["lp"][k])
    ev_day = F.dates[lp]
    ln = ex["ln"][k]
    t = F.tickers[j]
    d0, d1 = (ev_day - timedelta(days=1)).date().isoformat(), (ev_day + timedelta(days=1)).date().isoformat()
    anns = [a for a in F.md.announcements.get(t, []) if d0 <= a["date"] <= d1]
    return [
        (f"News-driven jump in the last {P['window']} trading days",
         f"{ev_day.date()}: {_pct(F.ex1[lp, j])} vs market on {F.vol_ratio[lp, j]:.1f}x normal volume", "event"),
        ("Gain held above the news-day low" + (f" for {P['confirm_days']}+ days" if P.get("confirm_days") else ""), f"${F.C[i, j]:.2f} vs low ${ex['ev_low'][k]:.2f}", "held"),
        ("Still beating the market since the news", _pct(ex["drift"][k]), "drift"),
        ("No later sharp drop on heavy volume", "none" if (np.isnan(ln) or ln < ex["lpraw"][k]) else f"drop on {F.dates[int(ln)].date()}", "no_bad"),
        ("Matching ASX announcement", anns[0]["headline"][:90] if anns else "none found in saved announcements", "announcement"),
    ]


def _positioning(F, i, idx, P):
    ex = F.ex63[i, idx]
    have = F.shorts is not None and int(np.sum(~np.isnan(F.shorts[i, idx]))) > 10
    if have:
        s_now = F.shorts[i, idx]
        s_chg = s_now - F.shorts[max(i - 10, 0), idx]
        c1, c2 = _le(s_now, P["short_max"]), _le(s_chg, P["short_rise"])
        score = 0.4 * np.nan_to_num(_rank(-s_now), nan=0.5) + 0.3 * np.nan_to_num(_rank(-s_chg), nan=0.5) + 0.3 * np.nan_to_num(_rank(ex))
    else:
        s_now = s_chg = np.full(len(idx), np.nan)
        c1 = c2 = np.full(len(idx), NA)
        score = np.nan_to_num(_rank(ex))
    with np.errstate(invalid="ignore"):
        checks = np.vstack([c1, c2, np.nan_to_num(ex, nan=-1) > 0, F.C[i, idx] > F.ma200[i, idx], np.full(len(idx), NA)]).T.astype(float)
    return score, checks, {"s_now": s_now, "s_chg": s_chg, "ex": ex, "have": have}


def _positioning_desc(F, i, j, P, ex):
    k = ex["k"]
    sp, sc = ex["s_now"][k], ex["s_chg"][k]
    day = F.dates[i]
    recent = [a for a in F.md.announcements.get(F.tickers[j], [])
              if (day - timedelta(days=30)).date().isoformat() <= a["date"] <= day.date().isoformat()
              and "becoming a substantial" in a["headline"].lower()]
    return [
        (f"Short interest at or below {P['short_max']:.0f}%" if ex["have"] else "ASIC short data",
         (_pct(sp / 100) if not np.isnan(sp) else "not reported") if ex["have"] else "unavailable; using price confirmation only", "short_level"),
        ("Short interest not rising (2 weeks)", f"{sc:+.2f} points" if not np.isnan(sc) else "n/a", "short_change"),
        ("Beating the ASX 200 over 3 months", _pct(ex["ex"][k]), "rel_strength"),
        ("Price above 200-day average", f"${F.C[i, j]:.2f} vs ${F.ma200[i, j]:.2f}", "above_200"),
        ("New substantial holder in last 30 days", recent[0]["headline"][:80] if recent else "none", "substantial"),
    ]


ROLE_FUNCS = {"trend": (_trend, _trend_desc), "quality": (_quality, _quality_desc),
              "earnings": (_earnings, _earnings_desc), "positioning": (_positioning, _positioning_desc)}


class Scores:
    """One role scored on one day: fast arrays, with explanations built on demand."""

    def __init__(self, F, role, i, idx, P):
        self.F, self.role, self.i, self.idx, self.P = F, role, i, idx, P
        self.score, self.checks, self.extra = ROLE_FUNCS[role][0](F, i, idx, P)
        self.eligible = np.all(np.isnan(self.checks) | (self.checks == 1), axis=1)
        self.pos = {int(j): k for k, j in enumerate(idx)}

    def is_eligible(self, j):
        return j in self.pos and bool(self.eligible[self.pos[j]])

    def score_of(self, j):
        return float(self.score[self.pos[j]]) if j in self.pos else 0.0

    def ranked(self):
        e = np.where(self.eligible)[0]
        return [int(self.idx[k]) for k in e[np.argsort(-self.score[e], kind="stable")]]

    def failed(self, j):
        k = self.pos.get(j)
        return None if k is None else int(np.sum(self.checks[k] == 0))

    def checks_of(self, j):
        if j not in self.pos:
            return []
        k = self.pos[j]
        desc = ROLE_FUNCS[self.role][1](self.F, self.i, j, self.P, {**self.extra, "k": k})
        out = []
        for (name, value, key), v in zip(desc, self.checks[k]):
            if name:
                out.append({"name": name, "value": value, "pass": None if np.isnan(v) else bool(v), "why": WHY.get(key, "")})
        return out

    def facts(self, j):
        k = self.pos.get(j)
        if k is None or self.role != "earnings" or not self.extra["recent"][k]:
            return {}
        return {"event_low": float(self.extra["ev_low"][k])}


# ----------------------------------------------------------------------------
# thesis breaks, checked every day for each holding
# ----------------------------------------------------------------------------
def thesis_break(role, F: Features, i, j, pos, P):
    c = F.C[i, j]
    if np.isnan(c):
        return None
    if role == "trend":
        n = P.get("exit_ma", 200)
        ma = F.ma200[i, j] if n == 200 else F.ma50[i, j]
        if not np.isnan(ma) and c < ma:
            return f"Trend broke: price ${c:.2f} closed below its {n}-day average ${ma:.2f}."
    elif role == "quality":
        pe, med = F.pe[i, j], F.pe_sector_med[i, j]
        if not np.isnan(pe) and not np.isnan(med) and pe > P["pe_exit"] * med:
            return f"Valuation stretched: P/E {pe:.1f} is more than {P['pe_exit']:.1f}x the sector median {med:.1f}."
    elif role == "earnings":
        low = pos.get("event_low")
        buf = P.get("low_buffer", 0) or 0
        if low and c < low * (1 - buf):
            return (f"News move reversed: price ${c:.2f} fell below the news-day low ${low:.2f}"
                    + (f" by more than {buf:.0%}." if buf else "."))
        _, ln = F.events(P["jump"], P["vol_mult"])
        if not np.isnan(ln[i, j]) and int(ln[i, j]) == i:
            return f"Sharp drop on heavy volume today ({F.ex1[i, j] * 100:.1f}% vs market): the news story has changed."
    elif role == "positioning" and F.shorts is not None:
        s, s0 = F.shorts[i, j], F.shorts[max(i - 10, 0), j]
        if not np.isnan(s) and s > P["crowded"]:
            return f"Short sellers piled in: short interest {s:.1f}% is above the {P['crowded']:.0f}% crowded level."
        if not np.isnan(s) and not np.isnan(s0) and s - s0 > P["jump_exit"]:
            return f"Short interest jumped {s - s0:.1f} points in two weeks."
    return None
