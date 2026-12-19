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
    assert len(s["models"]) == 12
    for m in s["models"]:
        d = json.loads((tmp_path / "site" / "models" / f"{m['id']}.json").read_text())
        for t in d["txns"]:
            assert t["summary"] and t["links"], "every transaction needs a reason and links"
            assert t["decided_on"] < t["date"], "orders must fill after the decision day"
        assert d["cash"] >= -1e-6, "cash can never go negative"
