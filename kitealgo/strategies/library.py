"""The 15 built-in swing strategies.

All are long-only CNC delivery. Signals are computed after the close on day T
and orders fill on day T+1 by the paper broker's rules.
"""
import pandas as pd

from kitealgo.strategies.base import Strategy, manual_framework_pass, valid


def _uptrend(bar):
    return valid(bar.get("sma50")) and valid(bar.get("sma200")) and bar["sma50"] > bar["sma200"]


class S01QualityPullback(Strategy):
    id, name, family = "S1", "Quality Pullback", "Main"
    description = "Quality stocks in an uptrend, bought when they pull back to the 50-day average and bounce."
    rules = ["Filter: ROE and ROCE > 15% (ROE only for financials), promoter stable, pledge < 5%",
             "Uptrend: 50-day avg above 200-day avg",
             "Pullback: close within 2% of 50-day avg, green close (close > open and > previous close)",
             "Market filter: Nifty above 200-day avg; no buys within 5 days before results",
             "Exit: 10% trailing stop, +20% target, 6-week time exit if within +/-5%, fails filter"]
    stop_pct, trailing, target_pct, max_hold_days = 10, True, 20, 42
    use_market_filter, avoid_results_days = True, 5

    def entries(self, md, date, ctx):
        out = []
        for s in ctx["quality"]:
            bar, prev = ctx["bars"].get(s), ctx["prev"].get(s)
            if bar is None or prev is None or not _uptrend(bar):
                continue
            near = abs(bar["close"] / bar["sma50"] - 1) <= 0.02
            green = bar["close"] > bar["open"] and bar["close"] > prev["close"]
            if near and green:
                out.append((s, ctx["score"][s], "pullback to 50-day avg, green close"))
        return out

    def exits(self, md, date, ledger, ctx):
        return [(s, "failed quality filter") for s in ledger.positions if s not in ctx["quality"] and s in ctx["fund"]]


class S02ManualFramework(Strategy):
    id, name, family = "S2", "PEG Quality Framework", "Value"
    description = "Growth at a fair price: PEG under 1.5 with high ROE/ROCE and clean receivables, held like a position investor."
    rules = ["Filter: PEG < 1.5, ROE/ROCE > 15%, receivables flat/improving, promoter stable, pledge < 5%",
             "Entry: buy when it first passes the filter (v1 uses one entry; tranches come later)",
             "Exit: 15% fixed stop or when the filter fails"]
    stop_pct, trailing = 15, False

    def entries(self, md, date, ctx):
        return [(s, ctx["score"][s], "passes manual framework") for s in ctx["quality"]
                if manual_framework_pass(ctx["fund"].get(s)) and s in ctx["bars"]]

    def exits(self, md, date, ledger, ctx):
        return [(s, "failed manual framework") for s in ledger.positions
                if s in ctx["fund"] and not manual_framework_pass(ctx["fund"][s])]


class S03QualityBreakout(Strategy):
    id, name, family = "S3", "Quality Breakout", "Strength"
    description = "Quality stocks breaking to a new 52-week high on strong volume."
    rules = ["Filter: quality filter", "Entry: close above previous 252-day high with volume > 1.5x 20-day avg",
             "Exit: 10% trailing stop"]
    stop_pct, trailing = 10, True

    def entries(self, md, date, ctx):
        out = []
        for s in ctx["quality"]:
            b = ctx["bars"].get(s)
            if b is None or not valid(b.get("high252")) or not valid(b.get("vol20")):
                continue
            if b["close"] > b["high252"] and b["volume"] > 1.5 * b["vol20"]:
                out.append((s, ctx["score"][s], "new 52-week high on volume"))
        return out


class S04QualityRSIBounce(Strategy):
    id, name, family = "S4", "Quality RSI Bounce", "Dip"
    description = "Quality stocks that get oversold and start recovering."
    rules = ["Filter: quality filter", "Entry: RSI(14) crosses back above 30 from below",
             "Exit: RSI above 70 or 8% stop"]
    stop_pct, trailing = 8, False

    def entries(self, md, date, ctx):
        out = []
        for s in ctx["quality"]:
            b, p = ctx["bars"].get(s), ctx["prev"].get(s)
            if b is None or p is None or not valid(b.get("rsi14")) or not valid(p.get("rsi14")):
                continue
            if p["rsi14"] < 30 <= b["rsi14"]:
                out.append((s, ctx["score"][s], "RSI back above 30"))
        return out

    def exits(self, md, date, ledger, ctx):
        return [(s, "RSI above 70") for s in ledger.positions
                if s in ctx["bars"] and valid(ctx["bars"][s].get("rsi14")) and ctx["bars"][s]["rsi14"] > 70]


class S05QualityBasket(Strategy):
    id, name, family = "S5", "Quality Basket", "Baseline"
    description = "Top 4 quality stocks, equal weight, rebalanced monthly. Tests whether timing adds anything."
    rules = ["Hold top 4 by quality score", "Rebalance on first trading day of each month", "No stop loss"]
    stop_pct, trailing, rebalance = None, False, "monthly"

    def target_portfolio(self, md, date, ctx):
        ranked = sorted(((s, ctx["score"][s]) for s in ctx["quality"] if s in ctx["bars"]), key=lambda x: -x[1])
        return ranked[: self.max_positions]


class S06NiftyBuyHold(Strategy):
    id, name, family = "S6", "Nifty 50 Buy and Hold", "Baseline"
    description = "Buy the Nifty 50 and do nothing. If no strategy beats this, don't trade."
    rules = ["Tracks the Nifty 50 index with the full Rs 25k, no trading after day one",
             "Live version would hold NIFTYBEES ETF"]
    stop_pct = None
    is_index = True


class S07Momentum(Strategy):
    id, name, family = "S7", "Momentum Top 4", "Trend"
    description = "The 4 strongest stocks by 6-month return (skipping the last month), rebalanced monthly."
    rules = ["Rank all stocks by return from 6 months ago to 1 month ago", "Hold top 4, rebalance monthly",
             "Market filter: hold cash when Nifty is below 200-day avg"]
    stop_pct, trailing, rebalance, use_market_filter = None, False, "monthly", True

    def target_portfolio(self, md, date, ctx):
        if not ctx["market_ok"]:
            return []
        scored = []
        for s, b in ctx["bars"].items():
            if valid(b.get("ret126")) and valid(b.get("ret21")):
                scored.append((s, (1 + b["ret126"]) / (1 + b["ret21"]) - 1))
        return sorted(scored, key=lambda x: -x[1])[: self.max_positions]


class S08QualityValue(Strategy):
    id, name, family = "S8", "Quality Value", "Value"
    description = "Cheapest quality stocks by P/E, rebalanced quarterly."
    rules = ["Filter: quality filter", "Hold 4 lowest P/E (P/E > 0)", "Rebalance quarterly"]
    stop_pct, trailing, rebalance = None, False, "quarterly"

    def target_portfolio(self, md, date, ctx):
        scored = [(s, -ctx["fund"][s]["pe"]) for s in ctx["quality"]
                  if s in ctx["bars"] and (ctx["fund"][s].get("pe") or 0) > 0]
        return sorted(scored, key=lambda x: -x[1])[: self.max_positions]


class S09GoldenCross(Strategy):
    id, name, family = "S9", "Golden Cross", "Trend"
    description = "Buy when the 50-day average crosses above the 200-day; sell on the reverse cross."
    rules = ["Entry: 50-day avg crosses above 200-day avg", "Exit: 50-day avg crosses below 200-day avg, or 10% stop",
             "Ranked by quality score when several signal together"]
    stop_pct, trailing = 10, False

    def entries(self, md, date, ctx):
        out = []
        for s, b in ctx["bars"].items():
            p = ctx["prev"].get(s)
            if p is None or not all(valid(x) for x in (b.get("sma50"), b.get("sma200"), p.get("sma50"), p.get("sma200"))):
                continue
            if p["sma50"] <= p["sma200"] and b["sma50"] > b["sma200"]:
                out.append((s, ctx["score"].get(s, 0), "golden cross"))
        return out

    def exits(self, md, date, ledger, ctx):
        out = []
        for s in ledger.positions:
            b = ctx["bars"].get(s)
            if b is not None and valid(b.get("sma50")) and valid(b.get("sma200")) and b["sma50"] < b["sma200"]:
                out.append((s, "death cross"))
        return out


class S10Donchian(Strategy):
    id, name, family = "S10", "Donchian 20-day Breakout", "Trend"
    description = "Classic turtle-style breakout: buy 20-day highs, sell 10-day lows."
    rules = ["Entry: close above previous 20-day high", "Exit: close below previous 10-day low",
             "Market filter on", "Ranked by quality score"]
    stop_pct, trailing, use_market_filter = None, False, True

    def entries(self, md, date, ctx):
        return [(s, ctx["score"].get(s, 0), "20-day breakout") for s, b in ctx["bars"].items()
                if valid(b.get("high20")) and b["close"] > b["high20"]]

    def exits(self, md, date, ledger, ctx):
        return [(s, "close below 10-day low") for s in ledger.positions
                if s in ctx["bars"] and valid(ctx["bars"][s].get("low10")) and ctx["bars"][s]["close"] < ctx["bars"][s]["low10"]]


class S11BollingerReversion(Strategy):
    id, name, family = "S11", "Bollinger Mean Reversion", "Dip"
    description = "Buy when price snaps back inside the lower Bollinger band; sell at the middle band."
    rules = ["Entry: previous close below lower band (20, 2), today back above it", "Exit: close above middle band or 7% stop",
             "Quality filter applied"]
    stop_pct, trailing = 7, False

    def entries(self, md, date, ctx):
        out = []
        for s in ctx["quality"]:
            b, p = ctx["bars"].get(s), ctx["prev"].get(s)
            if b is None or p is None or not valid(b.get("bb_low")) or not valid(p.get("bb_low")):
                continue
            if p["close"] < p["bb_low"] and b["close"] > b["bb_low"]:
                out.append((s, ctx["score"][s], "back inside lower Bollinger band"))
        return out

    def exits(self, md, date, ledger, ctx):
        return [(s, "reached middle band") for s in ledger.positions
                if s in ctx["bars"] and valid(ctx["bars"][s].get("bb_mid")) and ctx["bars"][s]["close"] >= ctx["bars"][s]["bb_mid"]]


class S12VolumeBreakout(Strategy):
    id, name, family = "S12", "Volume Breakout", "Strength"
    description = "Breakouts to 50-day highs on at least double the normal volume."
    rules = ["Entry: close above previous 50-day high with volume > 2x 20-day avg", "Exit: 10% trailing stop",
             "Ranked by quality score"]
    stop_pct, trailing = 10, True

    def entries(self, md, date, ctx):
        return [(s, ctx["score"].get(s, 0), "50-day high on 2x volume") for s, b in ctx["bars"].items()
                if valid(b.get("high50")) and valid(b.get("vol20")) and b["close"] > b["high50"] and b["volume"] > 2 * b["vol20"]]


class S13EarningsMomentum(Strategy):
    id, name, family = "S13", "Earnings Momentum", "Fundamental"
    description = "Buy shortly after strong results that the market reacts well to."
    rules = ["Entry: within 3 days after results, YoY profit growth > 25%, close up > 2% vs pre-results close",
             "Exit: 6-week time exit or 10% stop"]
    stop_pct, trailing, max_hold_days, time_exit_band = 10, False, 42, 1000   # always exit at 6 weeks

    def entries(self, md, date, ctx):
        out = []
        for s, b in ctx["bars"].items():
            since = md.days_since_results(s, date)
            f = ctx["fund"].get(s)
            if since is None or since > 3 or not f or (f.get("profit_growth_yoy") or 0) <= 25:
                continue
            hist = md.history(s, date)
            res_day = pd.Timestamp(date) - pd.Timedelta(days=since)
            before = hist.loc[: res_day - pd.Timedelta(days=1)]
            if len(before) and b["close"] > before["close"].iloc[-1] * 1.02:
                out.append((s, f.get("profit_growth_yoy", 0) / 100, "strong results, positive reaction"))
        return out


class S14SectorRotation(Strategy):
    id, name, family = "S14", "Sector Rotation", "Rotation"
    description = "Top 3 quality stocks from the strongest sector over the last 3 months."
    rules = ["Rank sectors by 3-month return", "Hold top 3 quality stocks in the best sector", "Rebalance monthly"]
    stop_pct, trailing, rebalance, max_positions = None, False, "monthly", 3

    def target_portfolio(self, md, date, ctx):
        best, best_ret = None, None
        for sector, series in md.sector_index.items():
            hist = series.loc[:date]
            if len(hist) > 63:
                r = hist.iloc[-1] / hist.iloc[-64] - 1
                if best_ret is None or r > best_ret:
                    best, best_ret = sector, r
        if best is None:
            return []
        picks = [(s, ctx["score"][s]) for s in ctx["quality"] if md.sectors.get(s) == best and s in ctx["bars"]]
        return sorted(picks, key=lambda x: -x[1])[: self.max_positions]


class S15NewsSentiment(Strategy):
    id, name, family = "S15", "News Sentiment", "News"
    description = "Quality stocks with strongly positive company news (idle until you plug in a news sentiment source, see docs/strategies.md)."
    rules = ["Filter: quality filter", "Entry: company news sentiment score >= 0.7 from the news engine",
             "Exit: 4-week time exit or 8% stop", "Inactive until the news engine is connected"]
    stop_pct, trailing, max_hold_days, time_exit_band = 8, False, 28, 1000
    needs_news = True

    def entries(self, md, date, ctx):
        news = ctx.get("news")
        if news is None or not news.active:
            return []
        out = []
        for s in ctx["quality"]:
            score = news.sentiment(s, date)
            if score is not None and score >= 0.7 and s in ctx["bars"]:
                out.append((s, score, "strongly positive company news"))
        return out


ALL_STRATEGIES = [S01QualityPullback, S02ManualFramework, S03QualityBreakout, S04QualityRSIBounce,
                  S05QualityBasket, S06NiftyBuyHold, S07Momentum, S08QualityValue, S09GoldenCross,
                  S10Donchian, S11BollingerReversion, S12VolumeBreakout, S13EarningsMomentum,
                  S14SectorRotation, S15NewsSentiment]
