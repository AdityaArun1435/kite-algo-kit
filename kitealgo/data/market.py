"""Market data container shared by all strategies.

MarketData holds, for every symbol:
  - daily OHLCV with indicators (prices[symbol] -> DataFrame indexed by date)
  - point-in-time fundamentals (fundamentals[symbol] -> list of (as_of, dict))
  - sector name and next results date
plus the Nifty 50 index series used for the market filter and as a benchmark.

Strategies only ever see data up to the current simulated date through
`view(date)`, which is how look-ahead bias is prevented.
"""
from dataclasses import dataclass, field

import pandas as pd

from kitealgo.indicators import add_all


@dataclass
class MarketData:
    prices: dict = field(default_factory=dict)          # symbol -> DataFrame
    index: pd.DataFrame = None                          # Nifty 50 OHLCV
    fundamentals: dict = field(default_factory=dict)    # symbol -> [(as_of, dict)]
    sectors: dict = field(default_factory=dict)         # symbol -> sector
    results_dates: dict = field(default_factory=dict)   # symbol -> [dates]
    sector_index: dict = field(default_factory=dict)    # sector -> close Series

    def prepare(self):
        """Add indicators once, after loading raw prices."""
        self.prices = {s: add_all(df) for s, df in self.prices.items() if len(df) > 0}
        if self.index is not None:
            self.index = add_all(self.index)
        return self

    def trading_days(self):
        if self.index is not None:
            return list(self.index.index)
        days = set()
        for df in self.prices.values():
            days.update(df.index)
        return sorted(days)

    def bar(self, symbol, date):
        df = self.prices.get(symbol)
        if df is None or date not in df.index:
            return None
        return df.loc[date]

    def history(self, symbol, date):
        """All rows up to and including `date`."""
        df = self.prices.get(symbol)
        if df is None:
            return None
        return df.loc[:date]

    def fundamentals_at(self, symbol, date):
        """Latest fundamentals published on or before `date` (point-in-time)."""
        snaps = self.fundamentals.get(symbol, [])
        best = None
        for as_of, values in snaps:
            if pd.Timestamp(as_of) <= pd.Timestamp(date):
                best = values
            else:
                break
        return best

    def days_to_results(self, symbol, date):
        for d in self.results_dates.get(symbol, []):
            d = pd.Timestamp(d)
            if d >= pd.Timestamp(date):
                return (d - pd.Timestamp(date)).days
        return None

    def days_since_results(self, symbol, date):
        last = None
        for d in self.results_dates.get(symbol, []):
            d = pd.Timestamp(d)
            if d <= pd.Timestamp(date):
                last = d
        return None if last is None else (pd.Timestamp(date) - last).days

    def index_bar(self, date):
        if self.index is None or date not in self.index.index:
            return None
        return self.index.loc[date]

    def market_ok(self, date):
        """Nifty 50 above its 200-day average."""
        row = self.index_bar(date)
        if row is None or pd.isna(row["sma200"]):
            return True
        return row["close"] > row["sma200"]
