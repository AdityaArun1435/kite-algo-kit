from datetime import date, datetime, timedelta

import pandas as pd

from kitealgo.charges import intraday_charges, order_charges
from kitealgo.config import load_config
from kitealgo.intraday import (IntradayLedger, IntradayRunner, S16OpeningRangeBreakout, S17VWAPBounce, S19Scalper,
                           S18IntradayMomentum, completed)
from kitealgo.store import Store

CFG = load_config()
DAY = date(2026, 12, 8)          # a Tuesday


def candles(rows, start=(9, 15)):
    """rows of (open, high, low, close, volume), one per 5-minute candle from 9:15."""
    t0 = datetime(DAY.year, DAY.month, DAY.day, *start)
    idx = [t0 + timedelta(minutes=5 * i) for i in range(len(rows))]
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx).astype(float)


class FakeFeed:
    def __init__(self, data, prev=None):
        self.data, self.prev = data, prev or {}

    def candles(self, sym, day):
        return self.data[sym]

    def prev_close(self, sym, day):
        return self.prev.get(sym, 100.0)


def t(h, m):
    return datetime(DAY.year, DAY.month, DAY.day, h, m)


def orb_day():
    # 9:15-9:30 range 99-101, breakout candle 9:30-9:35 closes 101.5 on big volume, then rises to 105
    rows = [(100, 101, 99, 100.5, 1000), (100.5, 101, 99.5, 100.8, 1000), (100.8, 101, 100, 100.9, 1000),
            (100.9, 101.6, 100.9, 101.5, 5000), (101.5, 102, 101.3, 101.9, 1500)]
    rows += [(102 + i * 0.3, 102.5 + i * 0.3, 101.8 + i * 0.3, 102.3 + i * 0.3, 1200) for i in range(20)]
    return candles(rows)


def runner(tmp_path, feed, strategies):
    store = Store(str(tmp_path / "t.db"))
    return IntradayRunner(CFG, store, feed=feed, strategies=strategies, universe=list(feed.data)), store


def test_intraday_charges_cheaper_than_delivery():
    assert intraday_charges("BUY", 12500, CFG) < order_charges("BUY", 12500, CFG)
    assert intraday_charges("SELL", 12500, CFG) < order_charges("SELL", 12500, CFG)
    # brokerage is capped at Rs 20 per order
    assert intraday_charges("BUY", 1_000_000, CFG) < 0.0003 * 1_000_000 + 60


def test_orb_buys_breakout_and_hits_target(tmp_path):
    r, store = runner(tmp_path, FakeFeed({"ABC": orb_day()}), [S16OpeningRangeBreakout])
    r.tick(t(9, 40))
    led = r.ledger("S16")
    assert "ABC" in led.positions
    pos = led.positions["ABC"]
    assert pos.stop >= 99 and pos.target > pos.entry
    r.tick(t(11, 20))
    trades = store.trades("paper", "S16")
    assert [x["side"] for x in trades] == ["BUY", "SELL"]
    assert "target" in trades[1]["reason"] and trades[1]["pnl"] > 0


def test_one_entry_per_stock_per_day(tmp_path):
    r, store = runner(tmp_path, FakeFeed({"ABC": orb_day()}), [S16OpeningRangeBreakout])
    r.tick(t(9, 40))
    r.tick(t(11, 20))
    r.tick(t(11, 30))
    assert sum(1 for x in store.trades("paper", "S16") if x["side"] == "BUY") == 1


def test_stop_checked_before_target_and_gap_fills_worse(tmp_path):
    df = orb_day().iloc[:5].copy()
    df.loc[t(9, 40)] = [99.0, 106.0, 98.0, 100.0, 1000]   # candle hits both stop and target
    r, store = runner(tmp_path, FakeFeed({"ABC": df}), [S16OpeningRangeBreakout])
    r.tick(t(9, 40))
    r.tick(t(9, 50))
    sell = store.trades("paper", "S16")[-1]
    assert sell["side"] == "SELL" and "stop" in sell["reason"]
    assert sell["price"] <= 99.0      # opened below the stop, so filled at the open, not the stop


def test_square_off_sells_everything_and_records_flat_equity(tmp_path):
    rows = [(100, 100.5, 99.8, 100.2, 1000)] * 3 + [(100.2 + i * 0.1, 100.4 + i * 0.1, 100.1 + i * 0.1, 100.3 + i * 0.1, 1000) for i in range(75)]
    feed = FakeFeed({"MOM": candles(rows)}, prev={"MOM": 98.0})
    r, store = runner(tmp_path, feed, [S18IntradayMomentum])
    r.tick(t(10, 20))
    assert "MOM" in r.ledger("S18").positions
    r.tick(t(15, 25))                 # past 3:20 -> square-off
    led = r.ledger("S18")
    assert led.positions == {}
    eq = store.equity("paper", "S18")
    assert len(eq) == 1 and eq[0]["invested"] == 0 and eq[0]["equity"] == round(led.cash, 2)
    r.square_off(t(15, 30))           # idempotent
    assert len(store.equity("paper", "S18")) == 1


def test_trailing_stop_moves_up(tmp_path):
    rows = [(100, 100.5, 99.8, 100.2, 1000)] * 13 + [(101 + i, 101.5 + i, 100.8 + i, 101.4 + i, 1000) for i in range(5)]
    feed = FakeFeed({"MOM": candles(rows)}, prev={"MOM": 98.0})
    r, _ = runner(tmp_path, feed, [S18IntradayMomentum])
    r.tick(t(10, 20))
    first = r.ledger("S18").positions["MOM"].stop
    feed.data["MOM"] = candles(rows + [(106, 108, 105.8, 107.5, 1000)])
    r.tick(t(10, 40))
    assert r.ledger("S18").positions["MOM"].stop > first


def test_no_new_entries_after_cutoff(tmp_path):
    r, store = runner(tmp_path, FakeFeed({"ABC": orb_day()}), [S16OpeningRangeBreakout])
    r.tick(t(14, 40))
    assert store.trades("paper", "S16") == []


def test_holiday_records_nothing(tmp_path):
    empty = candles([])
    r, store = runner(tmp_path, FakeFeed({"ABC": empty}), [S16OpeningRangeBreakout])
    r.tick(t(10, 0))
    r.square_off(t(15, 20))
    assert store.equity("paper", "S16") == []


def test_completed_drops_forming_candle():
    df = orb_day()
    assert completed(df, t(9, 32)).index[-1] == t(9, 25)


def test_vwap_bounce_signal():
    rows = [(101, 101.5, 100.8, 101.2, 1000)] * 6 + [(101.2, 101.3, 100.9, 101.0, 1000), (101.0, 101.6, 101.0, 101.5, 1000)]
    c = candles(rows)
    out = S17VWAPBounce().entries(t(9, 55), {"ABC": {"c": c, "prev_close": 100.0}})
    assert out and out[0][0] == "ABC" and out[0][3] < out[0][4]


def scalp_day(n_bursts=1):
    """Quiet morning, then a green breakout candle on volume, then a slow climb that hits +0.5%."""
    rows = [(100.5, 100.6, 100.4, 100.5, 1000)] * 10
    rows += [(100.5, 100.9, 100.5, 100.85, 3000)]                      # breakout candle
    rows += [(100.85 + i * 0.1, 100.95 + i * 0.1, 100.8 + i * 0.1, 100.9 + i * 0.1, 1000) for i in range(8)]
    return candles(rows)


def test_scalper_takes_small_profit(tmp_path):
    feed = FakeFeed({"SCP": scalp_day()}, prev={"SCP": 100.0})
    r, store = runner(tmp_path, feed, [S19Scalper])
    r.tick(t(10, 10))                 # breakout candle 10:05 just completed
    assert "SCP" in r.ledger("S19").positions
    r.tick(t(10, 55))
    sell = store.trades("paper", "S19")[-1]
    assert sell["side"] == "SELL" and "target" in sell["reason"] and sell["pnl"] > 0


def test_scalper_time_stop(tmp_path):
    rows = [(100.5, 100.6, 100.4, 100.5, 1000)] * 10 + [(100.5, 100.9, 100.5, 100.85, 3000)]
    rows += [(100.85, 100.9, 100.8, 100.85, 1000)] * 12              # goes nowhere
    feed = FakeFeed({"SCP": candles(rows)}, prev={"SCP": 100.0})
    r, store = runner(tmp_path, feed, [S19Scalper])
    r.tick(t(10, 10))
    r.tick(t(11, 0))
    sell = store.trades("paper", "S19")[-1]
    assert sell["side"] == "SELL" and "time stop" in sell["reason"]


def test_scalper_can_retrade_same_stock_but_others_cannot(tmp_path):
    led = IntradayLedger("S19", 25000, CFG)
    led.traded_today = ["SCP", "SCP"]
    assert led.traded_today.count("SCP") < S19Scalper.max_trades_per_stock
    assert S16OpeningRangeBreakout.max_trades_per_stock == 1


def test_scalper_breakeven_win_rate_is_about_60pct():
    value = 12500
    slip = CFG["intraday"]["slippage_pct"] / 100
    cost = intraday_charges("BUY", value, CFG) + intraday_charges("SELL", value, CFG) + 2 * slip * value
    win, loss = value * 0.005 - cost, value * 0.005 + cost
    assert 0.55 < loss / (win + loss) < 0.68


def test_late_square_off_uses_320_prices_and_not_before(tmp_path):
    r, store = runner(tmp_path, FakeFeed({"ABC": orb_day()}), [S16OpeningRangeBreakout])
    r.tick(t(9, 40))
    r.square_off(t(14, 0))            # before 3:20: does nothing
    assert "ABC" in r.ledger("S16").positions
    r.square_off(t(15, 45))           # bot woke up late
    assert r.ledger("S16").positions == {} and len(store.equity("paper", "S16")) == 1
