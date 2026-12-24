"""Settings for the ASX model arena. Change numbers here, not in the engine."""
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STATE_DIR = DATA_DIR / "state"
FRESH_STATE_DIR = DATA_DIR / "state_fresh"   # "Fresh start" mode: same models, $10,000 cash from the live start
HISTORY_DIR = DATA_DIR / "history"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
SITE_DATA_DIR = ROOT / "site" / "data"

# Money and costs
START_CASH = 10_000.0          # hypothetical dollars per model
BROKERAGE = 2.0                # $ per trade (Superhero flat fee)
SLIPPAGE = 0.002               # 0.2% worse than the open price on every fill
MIN_FIRST_PARCEL = 500.0       # ASX minimum for a new holding

# Market references (Yahoo Finance codes)
BENCHMARK = "STW.AX"           # SPDR S&P/ASX 200 ETF, bought and held
INDEX = "^AXJO"                # S&P/ASX 200 index, used for the market regime

# Time settings (trading days)
REPLAY_DAYS = 252              # about one year of replay before live trading
PREDICTION_HORIZON = 63        # about three months
MIN_HISTORY = 260              # a stock needs this much price history to be scored
MIN_TURNOVER = 1_000_000       # A$ average daily value traded (liquidity filter)
ORDER_EXPIRY_DAYS = 3          # cancel an order if the stock doesn't trade
# "Price jumped" rule: skip a planned buy if the stock opens more than this far above
# the close it was planned on, then re-check it that evening. None = rule off for that style.
GAP_SKIP = {r: 0.05 for r in ("quality", "earnings", "trend", "positioning")}   # tested 2018-2026: rarely triggers, returns unchanged on average

# Learning guardrails
MIN_SAMPLE_FOR_SUGGESTION = 30


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    universe_top: int            # most-traded N stocks of the ASX 200 universe
    max_positions: int
    max_weight: float
    sector_cap: float
    trailing_stop: float         # sell if price falls this far below its high since purchase
    max_invested_downtrend: float  # share of equity invested when ASX 200 < 200-day average
    rebalance_every: int         # trading days between full reviews
    description: str


PROFILES = [
    Profile("conservative", "Conservative", 50, 15, 0.08, 0.25, 0.20, 0.50, 21,
            "Large, heavily traded stocks only. Many small positions, wide stops, "
            "and up to half in cash when the market is in a downtrend. Reviews monthly."),
    Profile("balanced", "Balanced", 200, 10, 0.12, 0.35, 0.15, 0.70, 10,
            "Whole ASX 200. Ten positions, medium stops, some cash in downtrends. "
            "Reviews every two weeks."),
    Profile("aggressive", "Aggressive", 200, 6, 0.20, 0.50, 0.10, 1.00, 5,
            "Whole ASX 200. Six concentrated positions, tight stops, always fully "
            "invested. Reviews weekly."),
    Profile("reactive", "Balanced + news", 200, 10, 0.12, 0.35, 0.15, 0.70, 10,
            "Same rules as Balanced, plus a news watch every 30 minutes during "
            "trading hours: sells on bad company news, raises cash on market shocks, "
            "and buys watchlist stocks on good news. Started as a copy of Balanced "
            "on the live start date, so any difference comes from reacting to news."),
]
REACTIVE_BASE = {"reactive": "balanced"}   # reactive profile -> profile it was cloned from

# Intraday news watch
INTRADAY_SLIPPAGE = 0.005       # 0.5%: free intraday prices are ~20 minutes delayed
MARKET_SHOCK_DROP = -0.02       # ASX 200 down 2% or more during the day
RISK_OFF_DAYS = 3               # trading days of reduced exposure after a shock
BAD_NEWS_BLOCK_DAYS = 20        # don't re-buy a stock sold on bad news for this long
HEADLINE_TOPICS = {
    "RBA": '"Reserve Bank" OR RBA interest rates Australia',
    "Inflation": "Australia inflation CPI",
    "China": "China economy stimulus iron ore",
    "Geopolitics": "Iran OR Israel OR war OR missile strike",
    "Oil": "oil prices OPEC",
    "Trade": "tariffs trade war",
    "Wall Street": "Wall Street stocks S&P 500 today",
    "ASX": "ASX 200 shares today",
}
# Publisher feeds that include article images (shown in the News tab)
NEWS_FEEDS = [
    {"name": "The Motley Fool Australia", "url": "https://www.fool.com.au/feed/", "topic": "ASX"},
]
NEWS_ARCHIVE_DAYS = 120
CLAUDE_MODEL = "claude-haiku-5-5"   # used only if ANTHROPIC_API_KEY is set

ROLES = {
    "quality": {
        "name": "Quality & Value",
        "copies": "Long-only fundamental fund managers",
        "description": "Buys profitable, cash-generating companies with sensible debt, "
                       "priced at or below their sector. Sells when the price gets "
                       "expensive or profitability fades.",
    },
    "earnings": {
        "name": "Earnings & News Momentum",
        "copies": "Earnings-first managers (e.g. Alphinity) and event traders",
        "description": "Buys stocks that jumped on heavy volume after news, usually "
                       "results or guidance, and kept the gain. Sells when the move "
                       "reverses below the news-day low.",
    },
    "trend": {
        "name": "Trend & Strength",
        "copies": "Technical and swing traders",
        "description": "Buys the strongest stocks over the past year that are in an "
                       "uptrend and near their highs. Sells when the trend breaks.",
    },
    "positioning": {
        "name": "Positioning",
        "copies": "Long/short hedge funds",
        "description": "Buys stocks that few investors are betting against (low and "
                       "falling short interest) and that are beating the market. "
                       "Sells when short sellers pile in.",
    },
}

MODEL_IDS = [f"{r}-{p.id}" for r in ROLES for p in PROFILES]


def profile_by_id(pid: str) -> Profile:
    return next(p for p in PROFILES if p.id == pid)

# ASX public holidays (closed) and early closes (14:10 Sydney). Source: ASX trade calendar.
ASX_HOLIDAYS = {"2026-12-25", "2026-12-28", "2027-01-01", "2027-01-26", "2027-03-26", "2027-03-29", "2027-04-26",
                "2027-06-14", "2027-12-27", "2027-12-28"}
ASX_EARLY_CLOSE = {"2026-12-24", "2026-12-31", "2027-12-24", "2027-12-31"}
