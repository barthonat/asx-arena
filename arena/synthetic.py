"""A fake market for testing the engine and dashboard without internet access.
Its numbers mean nothing; it only has to look like real data."""
import numpy as np
import pandas as pd

from .marketdata import MarketData

SECTORS = ["Financial Services", "Basic Materials", "Healthcare", "Technology", "Energy",
           "Consumer Defensive", "Real Estate", "Industrials"]


def make(n_stocks=80, n_days=820, seed=7, end="2026-12-18"):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=end, periods=n_days)
    # market with a bear phase in the middle
    mkt_mu = np.where((np.arange(n_days) > 450) & (np.arange(n_days) < 560), -0.0012, 0.0004)
    mkt_r = mkt_mu + rng.normal(0, 0.009, n_days)
    sec_r = {s: rng.normal(0.0001, 0.006, n_days) for s in SECTORS}
    tick = [f"S{k:02d}.AX" for k in range(n_stocks)]
    sectors = {t: SECTORS[k % len(SECTORS)] for k, t in enumerate(tick)}
    closes, vols, opens, highs, lows = {}, {}, {}, {}, {}
    shorts = {}
    anns = {}
    for k, t in enumerate(tick):
        beta = rng.uniform(0.6, 1.4)
        drift = np.zeros(n_days)
        d = rng.normal(0, 0.0004)
        for i in range(n_days):
            d = 0.995 * d + rng.normal(0, 0.00004)
            drift[i] = d
        r = beta * mkt_r + sec_r[sectors[t]] + drift + rng.normal(0, 0.014, n_days)
        vol = rng.lognormal(13, 0.3, n_days)
        events = rng.random(n_days) < 0.006
        jumps = rng.normal(0.02, 0.07, n_days) * events
        r = r + jumps
        for i in np.where(events)[0]:
            vol[i] *= rng.uniform(3, 6)
            post = np.sign(jumps[i]) * 0.0015
            r[i + 1:i + 30] += post
            anns.setdefault(t, []).append({
                "id": f"{t}-{i}", "date": dates[i].date().isoformat(), "time": dates[i].isoformat(),
                "headline": "Half Year Results and Outlook" if rng.random() < 0.5 else "Trading Update",
                "price_sensitive": True, "types": ["Periodic Reports"],
                "url": f"https://www.marketindex.com.au/asx/{t[:3].lower()}"})
        p0 = rng.uniform(2, 80)
        c = p0 * np.exp(np.cumsum(r))
        if k < 4:  # a few late listings
            c[: rng.integers(100, 400)] = np.nan
        o = c * (1 + rng.normal(0, 0.004, n_days))
        closes[t], opens[t], vols[t] = c, o, vol
        highs[t] = np.fmax(c, o) * (1 + np.abs(rng.normal(0, 0.006, n_days)))
        lows[t] = np.fmin(c, o) * (1 - np.abs(rng.normal(0, 0.006, n_days)))
        s = np.clip(np.cumsum(rng.normal(0, 0.08, n_days)) + rng.uniform(0.2, 6), 0, 15)
        shorts[t] = s
    C = pd.DataFrame(closes, index=dates)
    bench = pd.Series(50 * np.exp(np.cumsum(mkt_r + 0.0001)), index=dates)
    fund = {}
    for t in tick:
        fund[t] = {"returnOnEquity": float(rng.uniform(-0.05, 0.35)), "debtToEquity": float(rng.uniform(5, 250)),
                   "operatingCashflow": float(rng.uniform(50, 500)), "netIncomeToCommon": float(rng.uniform(40, 450)),
                   "trailingEps": float(np.nanmean(C[t].values[-50:]) / rng.uniform(8, 35)),
                   "dividendRate": float(np.nanmean(C[t].values[-50:]) * rng.uniform(0, 0.06)), "sector": sectors[t]}
    sh = pd.DataFrame(shorts, index=dates).iloc[::1]
    md = MarketData(open=pd.DataFrame(opens, index=dates), close=C, high=pd.DataFrame(highs, index=dates),
                    low=pd.DataFrame(lows, index=dates), volume=pd.DataFrame(vols, index=dates),
                    bench_open=bench * (1 + rng.normal(0, 0.002, n_days)), bench_close=bench, index_close=bench * 160,
                    names={t: f"Synthetic Co {t[:3]}" for t in tick}, sectors=sectors, fundamentals=fund,
                    shorts=sh, announcements=anns, news={},
                    macro={"markets": [{"ticker": "^AXJO", "name": "S&P/ASX 200 (synthetic)", "last": float(bench.iloc[-1] * 160),
                                        "date": dates[-1].date().isoformat(), "chg_1d": float(bench.iloc[-1] / bench.iloc[-2] - 1),
                                        "chg_1m": float(bench.iloc[-1] / bench.iloc[-22] - 1), "chg_1y": float(bench.iloc[-1] / bench.iloc[-253] - 1),
                                        "above_200d": bool(bench.iloc[-1] > bench.tail(200).mean())}],
                           "rba_cash_rate": {"value": 4.85, "date": "2026-12-09", "previous": 4.60, "direction": "rising"},
                           "links": [{"title": "RBA media releases", "url": "https://www.rba.gov.au/media-releases/"}]},
                    source="synthetic", fundamentals_asof=dates[-1].date().isoformat(),
                    cash_rate=pd.Series([3.85, 4.10, 4.35], index=[dates[0], dates[len(dates) // 2], dates[-200]]))
    return md
