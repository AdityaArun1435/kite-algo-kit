# Strategies

Run `kitealgo strategies` for the live list. Every strategy trades its own virtual ₹25,000 (your `capital_per_strategy`). They never share money, so they can be compared fairly.

## Built in

| Id | Strategy | Type | Idea |
|---|---|---|---|
| S1 | Quality Pullback | swing | Quality stocks in an uptrend, bought on a pullback to the 50-day average |
| S2 | PEG Quality Framework | swing | PEG under 1.5 with ROE/ROCE above 15% and clean receivables |
| S3 | Quality Breakout | swing | Quality stocks at 52-week highs on volume |
| S4 | Quality RSI Bounce | swing | Oversold quality stocks recovering |
| S5 | Quality Basket | swing | Top 4 quality stocks, rebalanced monthly |
| S6 | Nifty 50 Buy and Hold | benchmark | The bar to beat |
| S7 | Momentum Top 4 | swing | Strongest 6-month performers, monthly |
| S8 | Quality Value | swing | Cheapest quality stocks by P/E, quarterly |
| S9 | Golden Cross | swing | 50-day average crosses above the 200-day |
| S10 | Donchian Breakout | swing | Buy 20-day highs, sell 10-day lows |
| S11 | Bollinger Mean Reversion | swing | Buy back inside the lower band |
| S12 | Volume Breakout | swing | 50-day highs on 2x volume |
| S13 | Earnings Momentum | swing | After strong results (needs results dates) |
| S14 | Sector Rotation | swing | Best stocks in the strongest sector |
| S15 | News Sentiment | swing | Idle until you plug in a news sentiment source |
| S16 | Opening Range Breakout | intraday | Break above the first 15 minutes' high |
| S17 | VWAP Bounce | intraday | Dip to VWAP in stocks already up on the day |
| S18 | Intraday Momentum | intraday | Day's strongest Nifty 50 stocks, 1% trailing stop |
| S19 | Small-Profit Scalper | intraday | +0.5% target, -0.5% stop, up to 3 trades per stock a day |

**Swing** strategies scan the Nifty 500 once a day after the close, and orders fill at the next open.

**Intraday** strategies use 5-minute Kite candles for the Nifty 50 through OpenAlgo. They check every 5 minutes, take no new trades after 2:30 PM, sell everything at 3:20 PM and use no leverage.

Fundamental filters (ROE, ROCE, PEG, promoter holding, pledge) are scraped from Screener.in once a day and stored by date, so later backtests can use the values that were known at the time.

## Adding your own

Create a file in `my_strategies/` in your working folder. `kitealgo init` puts a commented example there: rename `example_rsi_dip.py.txt` to `.py`. Restart, and it appears on the dashboard.

### Swing strategy

```python
from kitealgo.strategies import Strategy

class MyStrategy(Strategy):
    id = "S20"                 # unique; S1 to S19 are taken
    name = "My Strategy"
    description = "One line for the dashboard."
    rules = ["Shown on the dashboard"]
    stop_pct, trailing, target_pct, max_hold_days = 8, True, 15, 30
    max_positions = 4

    def entries(self, md, date, ctx):
        # return [(symbol, score, reason)]; highest score is bought first
        return []

    def exits(self, md, date, ledger, ctx):
        # optional discretionary exits: [(symbol, reason)]
        return []
```

`ctx["bars"][symbol]` holds today's open, high, low, close and volume, plus these indicators:
- `sma20`, `sma50`, `sma200`
- `rsi14`
- `bb_low`, `bb_mid`, `bb_high`
- `high20`, `low10`, `high50`, `high252`
- `vol20`
- `ret21`, `ret63`, `ret126`

`ctx["quality"]` is the set of symbols that pass the quality filter. `ctx["fund"][symbol]` holds the fundamentals.

### Intraday strategy

```python
from kitealgo.intraday import IntradayStrategy, vwap, at

class MyIntraday(IntradayStrategy):
    id = "S21"
    name = "My Intraday"
    stop_pct = 0.6
    max_positions = 2
    max_trades_per_stock = 1
    max_minutes = 60           # optional time stop

    def entries(self, now, data):
        # data[symbol] = {"c": today's completed 5-min candles (DataFrame), "prev_close": float}
        # return [(symbol, score, reason, stop_price, target_price_or_None)]
        return []
```

### Switching strategies off

```yaml
strategies:
  disabled: [S13, S15]
```

## When is a strategy "good"?

The dashboard marks a strategy **Ready for real money** only when all four checks pass:

1. 30 or more completed trades.
2. Beats the Nifty 50 (S6) after charges over the same period.
3. Maximum drawdown under 15%.
4. Profit factor above 1.3: total profits are at least 1.3x total losses.

Leaders after a few days are mostly luck. Treat early results as a test that the system works, not as proof of an edge.
