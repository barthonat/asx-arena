"""In-memory container for everything the models are allowed to see."""
from dataclasses import dataclass, field
import pandas as pd


@dataclass
class MarketData:
    open: pd.DataFrame            # adjusted open, dates x tickers
    close: pd.DataFrame           # adjusted close
    high: pd.DataFrame
    low: pd.DataFrame
    volume: pd.DataFrame
    bench_open: pd.Series
    bench_close: pd.Series
    index_close: pd.Series        # S&P/ASX 200 index
    names: dict                   # ticker -> company name
    sectors: dict                 # ticker -> sector
    fundamentals: dict            # ticker -> dict (latest snapshot; see data.py)
    shorts: pd.DataFrame          # position date x ticker, % of shares sold short
    announcements: dict = field(default_factory=dict)  # ticker -> list of dicts
    news: dict = field(default_factory=dict)           # ticker -> list of dicts
    macro: dict = field(default_factory=dict)
    source: str = "live"          # "live" or "synthetic"
    fundamentals_asof: str = ""
    cash_rate: pd.Series = None   # RBA cash rate target, % a year, by date

    def cash_rate_on(self, day):
        """RBA cash rate (% a year) in force on a date; 0 if unknown."""
        cr = self.cash_rate
        if cr is None or not len(cr):
            return 0.0
        pos = cr.index.searchsorted(pd.Timestamp(day), side="right") - 1
        return float(cr.iloc[pos]) if pos >= 0 else 0.0

    @property
    def dates(self):
        return self.close.index

    @property
    def tickers(self):
        return list(self.close.columns)

    def name(self, t):
        return self.names.get(t, t.replace(".AX", ""))

    def code(self, t):
        return t.replace(".AX", "")
