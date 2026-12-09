"""Example plugin strategy. Rename this file to end in .py to switch it on.

A swing strategy is a class that subclasses Strategy and returns buy candidates from
`entries()`. Stops, targets, position sizing, charges and the paper ledger are handled
for you. Every day after the close, `ctx` gives you:

  ctx["bars"][symbol]   today's bar: open, high, low, close, volume and indicators
                        sma20, sma50, sma200, rsi14, bb_low, bb_mid, bb_high,
                        high20, low10, high50, high252, vol20, ret21, ret63, ret126
  ctx["prev"][symbol]   yesterday's bar
  ctx["quality"]        set of symbols passing the quality filter (ROE/ROCE > 15% etc.)
  ctx["fund"][symbol]   fundamentals dict (roe, roce, peg, pledge_pct, ...)
  ctx["score"][symbol]  quality score, higher is better

Orders fill at the next session's open. Return (symbol, score, reason): the highest
scores are bought first, up to max_positions.
"""
from kitealgo.strategies import Strategy


class RSIDipInUptrend(Strategy):
    id = "S20"                       # must be unique; S1-S19 are built in
    name = "RSI Dip in Uptrend"
    family = "Custom"
    description = "Buys stocks above their 200-day average when RSI dips below 35."
    rules = ["Price above 200-day average", "RSI(14) below 35", "8% trailing stop, +12% target, 20-day time exit"]
    stop_pct, trailing, target_pct, max_hold_days = 8, True, 12, 20
    max_positions = 4

    def entries(self, md, date, ctx):
        out = []
        for sym, bar in ctx["bars"].items():
            sma200, rsi = bar.get("sma200"), bar.get("rsi14")
            if sma200 and rsi and bar["close"] > sma200 and rsi < 35:
                out.append((sym, 35 - rsi, f"RSI {rsi:.0f} in uptrend"))
        return out
