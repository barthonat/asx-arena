"""Offline checks: parsers handle the formats the real sources use, and a full
synthetic run produces a dashboard. Run: python -m pytest -q tests"""
import types
import numpy as np
import pandas as pd

from arena import data


def test_asic_utf16_tab():
    txt = ("Product\tProduct Code\tReported Short Positions\tTotal Product in Issue\t"
           "% of Total Product in Issue Reported as Short Positions\n"
           "BHP GROUP LIMITED\tBHP\t12345678\t5070000000\t0.24\n"
           "PILBARA MIN LIMITED\tPLS\t400000000\t3000000000\t13.33\n")
    s = data._parse_asic(txt.encode("utf-16"))
    assert s["BHP.AX"] == 0.24 and s["PLS.AX"] == 13.33


def test_asic_utf8_comma():
    txt = 'Product,Product Code,Reported Short Positions,Total Product in Issue,% of Total Product in Issue Reported as Short Positions\nCSL LTD,CSL,100,484000000,0.5\n'
    assert data._parse_asic(txt.encode("utf-8"))["CSL.AX"] == 0.5


def test_fetch_prices_multiindex(monkeypatch):
    idx = pd.date_range("2026-01-01", periods=5, tz="Australia/Sydney")
    cols = pd.MultiIndex.from_product([["Open", "High", "Low", "Close", "Volume"], ["BHP.AX", "CBA.AX"]],
                                      names=["Price", "Ticker"])
    df = pd.DataFrame(np.arange(50, dtype=float).reshape(5, 10), index=idx, columns=cols)
    fake = types.SimpleNamespace(download=lambda *a, **k: df)
    import sys
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    out = data.fetch_prices(["BHP.AX", "CBA.AX"])
    assert list(out["close"].columns) == ["BHP.AX", "CBA.AX"]
    assert out["close"].index.tz is None


def test_rba_parse(monkeypatch):
    csv = ("F1.1 INTEREST RATES AND YIELDS\nTitle,Cash Rate Target,Interbank Overnight Cash Rate\n"
           "Description,x,y\nFrequency,Daily,Daily\nSeries ID,FIRMMCRTD,FIRMMCRID\n"
           "05-Nov-2026,4.60,4.60\n10-Nov-2026,4.85,4.85\n02-Dec-2026,4.85,4.85\n")
    monkeypatch.setattr(data, "_get", lambda *a, **k: types.SimpleNamespace(content=csv.encode("latin-1")))
    r = data.fetch_rba_cash_rate()
    assert r["value"] == 4.85 and r["previous"] == 4.60 and r["direction"] == "rising"
    assert data._parse_rba(csv.encode("utf-16"))["value"] == 4.85


def test_classify():
    assert data.classify_announcement({"headline": "Becoming a substantial holder", "types": []}) == "substantial_in"
    assert data.classify_announcement({"headline": "Half Year Accounts", "types": []}) == "results"
    assert data.classify_announcement({"headline": "Trading Halt", "types": []}) == "halt"


def test_synthetic_end_to_end(tmp_path, monkeypatch):
    from arena import config, run
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "SITE_DATA_DIR", tmp_path / "site")
    assert run.main(["--synthetic", "--synthetic-days", "560"]) == 0
    import json
    s = json.loads((tmp_path / "site" / "summary.json").read_text())
    h = json.loads((tmp_path / "site" / "health.json").read_text())
    assert len(h["models"]) == len(config.MODEL_IDS) and h["rules"]
    assert len(s["models"]) == len(config.MODEL_IDS)
    for m in s["models"]:
        d = json.loads((tmp_path / "site" / "models" / f"{m['id']}.json").read_text())
        for t in d["txns"]:
            assert t["summary"] and t["links"], "every transaction needs a reason and links"
            assert t["decided_on"] < t["date"], "orders must fill after the decision day"
        assert d["cash"] >= -1e-6, "cash can never go negative"


def test_news_rules():
    from arena import intraday
    assert intraday.classify_company("Trading Halt")[0] == "halt"
    assert intraday.classify_company("Proposed Placement and Share Purchase Plan")[0] == "bad"
    assert intraday.classify_company("FY27 Guidance Upgrade")[0] == "good"
    assert intraday.classify_company("Appendix 2A")[0] == "neutral"
    assert intraday.classify_headline("Stocks tumble as Iran conflict escalates")["impact"] < 0


def _state(pid="reactive"):
    from arena.engine import new_state
    s = new_state(f"trend-{pid}")
    s["cash"] = 5000.0
    for t, px in (("AAA.AX", 10.0), ("BBB.AX", 20.0), ("CCC.AX", 5.0)):
        s["positions"][t] = {"shares": 100, "avg_price": px, "cost": px * 100 + 2, "entry_date": "2026-12-01",
                             "high": px, "buy_id": "x", "prediction_id": None, "event_low": None, "thesis": "t"}
    s["tracking"] = {"holdings": [{"ticker": t, "name": t, "sector": "Energy"} for t in s["positions"]],
                     "watchlist": [{"code": "DDD", "name": "DDD Ltd", "rank": 1}]}
    return s


def test_react_bad_news_halt_shock_and_good_news():
    from arena import intraday
    states = {"trend-reactive": _state(), "trend-balanced": _state("balanced")}
    prices = {"AAA.AX": {"price": 9.0, "chg": -0.03}, "BBB.AX": {"price": 19.0, "chg": -0.01},
              "CCC.AX": {"price": 5.0, "chg": -0.005}, "DDD.AX": {"price": 8.0, "chg": 0.05}}
    anns = [{"ticker": "AAA.AX", "headline": "Capital Raising", "url": "https://x", "label": "bad", "reason": "Bad."},
            {"ticker": "BBB.AX", "headline": "Trading Halt", "url": "https://x", "label": "halt", "reason": "Halt."},
            {"ticker": "DDD.AX", "headline": "Guidance upgrade", "url": "https://x", "label": "good", "reason": "Good."}]
    acts, shock = intraday.react(states, prices, "2026-12-22", anns, [], 0.001, 50.0, {})
    r, b = states["trend-reactive"], states["trend-balanced"]
    assert "AAA.AX" not in r["positions"] and r["blocked"]["AAA.AX"] > "2026-12-22"
    assert any(o["ticker"] == "BBB.AX" and o["side"] == "sell" for o in r["pending"])
    assert "DDD.AX" in r["positions"]
    assert len(b["positions"]) == 3 and not b["txns"], "non-news models must not react"
    assert not shock
    # market shock raises cash
    states = {"trend-reactive": _state()}
    heads = [{"title": "Stocks plunge", "url": "https://y", "read": {"impact": -2, "sectors": []}}]
    acts, shock = intraday.react(states, {k: {**v, "chg": -0.025} for k, v in prices.items()},
                                 "2026-12-22", [], heads, -0.025, 50.0, {})
    s = states["trend-reactive"]
    assert shock and s["risk_off_until"] > "2026-12-22"


def test_training_walk_forward(tmp_path, monkeypatch):
    import json
    from arena import config, train, params as pstore, synthetic
    monkeypatch.setattr(config, "SITE_DATA_DIR", tmp_path / "site")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pstore, "STORE", tmp_path / "data" / "params" / "current.json")
    monkeypatch.setattr(pstore, "CHANGELOG", tmp_path / "data" / "params" / "changelog.json")
    monkeypatch.setattr(synthetic, "make", (lambda orig: (lambda n_days=1500, **k: orig(n_stocks=40, n_days=1500)))(synthetic.make))
    assert train.main(["--synthetic", "--adopt"]) == 0
    r = json.loads((tmp_path / "site" / "training.json").read_text())
    h = json.loads((tmp_path / "site" / "history.json").read_text())
    assert len(h["models"]) == len(config.MODEL_IDS) and len(h["index"]) == len(h["dates"])
    assert r["test_years"] and len(r["models"]) == 12
    for m in r["models"]:
        for y in m["years"]:
            lo = int(y["train_window"].split("-")[1])
            assert lo < y["year"], "a test year must never be inside its own training window"
        if m["role"] == "quality":
            assert not m["recommend"], "quality can't be trained on free data"


def test_cash_earns_interest():
    from arena import synthetic, config
    from arena.engine import Arena, new_state, new_benchmark
    md = synthetic.make(n_stocks=20, n_days=500)
    a = Arena(md, "2099-01-01", fast=True)
    s = {"quality-conservative": new_state("quality-conservative")}
    a.run(s, new_benchmark(), 300, 499)
    assert s["quality-conservative"]["interest_earned"] > 0


def test_news_archive(tmp_path, monkeypatch):
    import json
    from arena import config, intraday
    monkeypatch.setattr(config, "SITE_DATA_DIR", tmp_path)
    h1 = {"title": "A", "published": "2026-12-21T10:05+11:00", "time": "10:05", "date": "2026-12-21", "image": None}
    h2 = {"title": "B", "published": "2026-12-21T11:00+11:00", "time": "11:00", "date": "2026-12-21", "image": "https://x/y.jpg"}
    intraday.archive_news("2026-12-21", [h1])
    intraday.archive_news("2026-12-21", [h2], actions=[{"action": "sold"}])
    day = json.loads((tmp_path / "news" / "2026-12-21.json").read_text())
    assert [h["title"] for h in day["headlines"]] == ["B", "A"] and day["actions"]
    assert json.loads((tmp_path / "news" / "index.json").read_text())["days"] == ["2026-12-21"]


def test_fresh_start_mode(tmp_path, monkeypatch):
    import json
    from arena import config, run
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "FRESH_STATE_DIR", tmp_path / "state_fresh")
    monkeypatch.setattr(config, "SITE_DATA_DIR", tmp_path / "site")
    assert run.main(["--synthetic", "--synthetic-days", "400"]) == 0
    fm, fs, fb = run.load_states(config.FRESH_STATE_DIR)
    assert fm["mode"] == "fresh"
    # every model starts with cash only, and most queue first orders for the next open
    assert all(s["positions"] == {} and s["cash"] == config.START_CASH for s in fs.values())
    assert sum(1 for s in fs.values() if s["pending"]) >= 8
    summ = json.loads((tmp_path / "site" / "fresh" / "summary.json").read_text())
    assert len(summ["models"]) == len(config.MODEL_IDS)
    assert not (tmp_path / "site" / "fresh" / "macro.json").exists()
