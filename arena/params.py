"""The rule settings each live model uses, and the log of every change."""
from __future__ import annotations

import json
from datetime import date

from . import config, signals

STORE = config.DATA_DIR / "params" / "current.json"
CHANGELOG = config.DATA_DIR / "params" / "changelog.json"

LABELS = {
    "yield_max": "Skip if the dividend yield is above this (too good to be true)",
    "pe_min": "Skip if the P/E is below this (too good to be true)",
    "fall_max": "Skip if the price fell more than this in a year (falling knife)",
    "stop_mult": "Trailing stop distance (x the risk profile's default)",
    "review_mult": "Time between reviews (x the profile's default; 2 = half as often)",
    "confirm_exits": "Sell only after failing two reviews in a row",
    "min_hold": "Minimum trading days held before a review sale",
    "mom_top": "12-month momentum must beat this share of stocks",
    "near_high": "Furthest allowed below the 52-week high",
    "exit_ma": "Sell when price closes below this moving average (days)",
    "roe_min": "Minimum return on equity",
    "de_max": "Maximum debt to equity",
    "conv_min": "Minimum cash conversion",
    "pe_rel_max": "Maximum P/E relative to sector median",
    "pe_exit": "Sell when P/E exceeds this multiple of sector median",
    "jump": "Minimum jump vs market on news day",
    "vol_mult": "Minimum volume vs normal on news day",
    "window": "Trading days a news move stays valid",
    "confirm_days": "Days a news jump must hold before buying (wait for proof)",
    "low_buffer": "Sell only if price falls this far below the news-day low",
    "short_max": "Maximum short interest (%)",
    "short_rise": "Maximum 2-week rise in short interest (points)",
    "crowded": "Sell above this short interest (%)",
    "jump_exit": "Sell if short interest rises this many points in 2 weeks",
}


def load():
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {"models": {}}


def for_model(store, model_id):
    """(overrides, version) for a model. News models share their Balanced twin's rules."""
    role, pid = model_id.split("-")
    base = f"{role}-{config.REACTIVE_BASE.get(pid, pid)}"
    m = store.get("models", {}).get(model_id) or store.get("models", {}).get(base) or {}
    return m.get("params", {}), m.get("version", "default")


def apply(states, today=None):
    """Point each live model at its current settings, logging any change."""
    store = load()
    today = today or date.today().isoformat()
    for mid, s in states.items():
        p, v = for_model(store, mid)
        if s.get("params_version", "default") != v or s.get("params") != p:
            for o in s.get("pending", []):          # orders planned under the old rules get re-checked before the open
                o.setdefault("rules", s.get("params_version", "default"))
            s.setdefault("rules_log", []).append({"date": today, "from": s.get("params_version", "default"), "to": v,
                                                  "params": signals.params_for(s["role"], p)})
            s["params"], s["params_version"] = p, v


def save(store, changes):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(store, indent=1))
    log = json.loads(CHANGELOG.read_text()) if CHANGELOG.exists() else []
    CHANGELOG.write_text(json.dumps(log + changes, indent=1))
