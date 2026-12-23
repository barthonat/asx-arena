"""Daily entry point.

    python -m arena.run              # normal daily run (fetch data, trade, rebuild dashboard)
    python -m arena.run --synthetic  # offline test with a fake market
    python -m arena.run --reset      # wipe saved state and start a fresh replay

The first run replays the past year (marked "replay"), then every later run
trades the new trading days since the last run (marked "live").
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import date, timedelta

import pandas as pd

from . import config, params as pstore, report
from .engine import Arena, new_benchmark, new_state

log = logging.getLogger("arena")


def load_states(state_dir=None):
    d = state_dir or config.STATE_DIR
    meta_p = d / "meta.json"
    if not meta_p.exists():
        return None, None, None
    meta = json.loads(meta_p.read_text())
    states = {mid: json.loads((d / f"{mid}.json").read_text()) for mid in config.MODEL_IDS
              if (d / f"{mid}.json").exists()}
    bench = json.loads((d / "benchmark.json").read_text())
    return meta, states, bench


def save_states(meta, states, bench, state_dir=None):
    d = state_dir or config.STATE_DIR
    d.mkdir(parents=True, exist_ok=True)
    for mid, s in states.items():
        (d / f"{mid}.json").write_text(json.dumps(s, default=str))
    (d / "benchmark.json").write_text(json.dumps(bench))
    (d / "meta.json").write_text(json.dumps(meta, indent=1))


def recheck_all(arena, states):
    for s in states.values():
        if s.get("pending") and s.get("last_date"):
            i = int(arena.dates.searchsorted(pd.Timestamp(s["last_date"])))
            if i < len(arena.dates) and arena.dates[i].date().isoformat() == s["last_date"]:
                arena.recheck_pending(s, i)


def run_fresh(md, arena, live_start):
    """Fresh-start mode: the same 16 models (same rules, same history for their
    decisions) but each starts with $10,000 cash and no shares. On the evening it
    is created, every model does a full review on that day's close; its orders fill
    at the next open. After that it trades on the same timetable as the main set."""
    dates = md.dates
    last_i = len(dates) - 1
    meta, states, bench = load_states(config.FRESH_STATE_DIR)
    if meta is None:
        seed_day = dates[last_i].date().isoformat()
        states = {mid: new_state(mid) for mid in config.MODEL_IDS}
        pstore.apply(states, seed_day)
        for s in states.values():
            s["equity"].append([seed_day, config.START_CASH, config.START_CASH])
            arena.decide(s, last_i)            # first full review; orders fill at the next open
            s["last_date"] = seed_day
        bench = new_benchmark()
        bench["equity"].append([seed_day, config.START_CASH])   # buys at the next open
        bench["last_date"] = seed_day
        nxt = (dates[last_i] + timedelta(days=1)).date().isoformat()
        meta = {"mode": "fresh", "seeded_on": seed_day, "live_start": max(nxt, live_start),
                "created": date.today().isoformat(), "source": md.source}
        log.info("Fresh start created on %s's close: %d orders queued for the next open", seed_day,
                 sum(len(s["pending"]) for s in states.values()))
    else:
        add_missing_models(states)
        pstore.apply(states, dates[-1].date().isoformat())
        recheck_all(arena, states)
        last = pd.Timestamp(next(iter(states.values()))["last_date"])
        newer = [i for i, d in enumerate(dates) if d > last]
        if newer:
            arena.run(states, bench, newer[0], last_i)
    save_states(meta, states, bench, config.FRESH_STATE_DIR)
    return meta, states, bench


def add_missing_models(states):
    """New models (e.g. Balanced + news) start as an exact copy of the model they
    are based on, so any later difference comes only from their extra rules."""
    import copy
    for mid in config.MODEL_IDS:
        if mid in states:
            continue
        role, pid = mid.split("-")
        base = f"{role}-{config.REACTIVE_BASE.get(pid, 'balanced')}"
        if base not in states:
            continue
        s = copy.deepcopy(states[base])
        s["id"], s["profile"] = mid, pid
        s["cloned_from"] = {"model": base, "date": s.get("last_date")}
        for p in s["predictions"]:
            p["model"], p["profile"] = mid, pid
        states[mid] = s
        log.info("Added %s as a copy of %s", mid, base)


def watched_tickers(states):
    out = set()
    for s in (states or {}).values():
        out |= set(s.get("positions", {}))
        for w in s.get("tracking", {}).get("watchlist", []):
            out.add(w["code"] + ".AX")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--synthetic-days", type=int, default=820)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.reset and config.STATE_DIR.exists():
        shutil.rmtree(config.STATE_DIR)
    meta, states, bench = load_states()
    first = meta is None
    if not first:
        add_missing_models(states)

    if args.synthetic:
        from . import synthetic
        md = synthetic.make(n_days=args.synthetic_days)
    else:
        from . import data
        try:
            md = data.build_market_data(first_run=first)
        except Exception as e:
            log.error("Data download failed, nothing changed: %s", e)
            return 1
        if not first:
            try:
                data.attach_news(md, watched_tickers(states))
            except Exception as e:
                log.warning("News fetch failed: %s", e)

    dates = md.dates
    notes = []
    if first:
        start_i = max(len(dates) - config.REPLAY_DAYS, config.MIN_HISTORY)
        live_start = (dates[-1] + timedelta(days=1)).date().isoformat()
        meta = {"live_start": live_start, "replay_start": dates[start_i].date().isoformat(),
                "created": date.today().isoformat(), "source": md.source}
        states = {mid: new_state(mid) for mid in config.MODEL_IDS}
        bench = new_benchmark()
        log.info("First run: replaying %s to %s; live trading starts %s",
                 dates[start_i].date(), dates[-1].date(), live_start)
    else:
        last = pd.Timestamp(next(iter(states.values()))["last_date"])
        newer = [i for i, d in enumerate(dates) if d > last]
        start_i = newer[0] if newer else None
        live_start = meta["live_start"]

    arena = Arena(md, live_start)
    if not first:
        pstore.apply(states, dates[-1].date().isoformat())   # trained rules, logged when they change
        recheck_all(arena, states)                           # orders planned under older rules are checked again
    if start_i is not None:
        arena.run(states, bench, start_i, len(dates) - 1)
        if first:
            # the replay uses default rules; trained rules (if any) start with live trading
            pstore.apply(states, live_start)
        save_states(meta, states, bench)
    else:
        log.info("No new trading day since %s; refreshing the dashboard only", next(iter(states.values()))["last_date"])
        save_states(meta, states, bench)   # keeps any newly added models

    if md.source == "live":
        from . import data
        data.save_snapshot(md, dates[-1].date().isoformat())
        try:  # add the evening's headlines to the news archive
            from .intraday import fetch_headlines, archive_news
            from zoneinfo import ZoneInfo
            from datetime import datetime as _dt
            archive_news(_dt.now(ZoneInfo("Australia/Sydney")).date().isoformat(), fetch_headlines(hours=12))
        except Exception as e:
            log.warning("News archive update failed: %s", e)
        try:  # keep today's news-watch log on the Market page
            old_macro = json.loads((config.SITE_DATA_DIR / "macro.json").read_text())
            if "news_watch" in old_macro:
                md.macro["news_watch"] = old_macro["news_watch"]
        except Exception:
            pass
    if md.source == "synthetic":
        notes.append("SYNTHETIC TEST DATA: these numbers come from a fake market and mean nothing.")
    if md.fundamentals_asof:
        notes.append(f"Quality & Value uses company fundamentals as at {md.fundamentals_asof}. In the replay period this "
                     "is look-ahead (the model knows later figures), so its replay results are optimistic.")
    notes.append("Replay results use today's ASX 200 members, so companies that collapsed and left the index are missing "
                 "(survivorship bias). Treat replay as optimistic; only live results are a fair test.")
    report.build_site(states, bench, meta["live_start"], md, notes=notes)
    try:
        from . import health
        health.build(states, bench, meta["live_start"], config.SITE_DATA_DIR / "health.json")
    except Exception as e:
        log.exception("Model health report failed: %s", e)
    try:
        fmeta, fstates, fbench = run_fresh(md, arena, meta["live_start"])
        report.build_site(fstates, fbench, fmeta["live_start"], md, out_dir=config.SITE_DATA_DIR / "fresh",
                          notes=[f"Fresh start: every model began with $10,000 in cash and placed its first orders on "
                                 f"{fmeta['seeded_on']}'s close, filled at the next open. Everything here is live."],
                          write_macro=False)
        try:
            from . import health
            health.build(fstates, fbench, fmeta["live_start"], config.SITE_DATA_DIR / "fresh" / "health.json",
                         ref_states=states, mode="fresh")
        except Exception as e:
            log.exception("Fresh model health failed: %s", e)
    except Exception as e:
        log.exception("Fresh-start mode failed (main results are unaffected): %s", e)
    log.info("Dashboard data written to %s", config.SITE_DATA_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
