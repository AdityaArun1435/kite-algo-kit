import pandas as pd
import pytest

from kitealgo.broker.paper import Ledger, PendingOrder
from kitealgo.charges import order_charges
from kitealgo.config import load_config
from kitealgo.data.market import MarketData
from kitealgo.data.synthetic import generate
from kitealgo.engine import Engine
from kitealgo.metrics import summarize
from kitealgo.store import Store
from kitealgo.strategies.base import quality_pass

CFG = load_config()


def market(rows):
    """Tiny one-stock market from (open, high, low, close) tuples."""
    idx = pd.bdate_range("2026-01-01", periods=len(rows))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    df["volume"] = 1000
    md = MarketData(prices={"ABC": df}, index=df.copy()).prepare()
    return md, list(idx)


def test_buy_charges_include_stt_and_stamp():
    c = order_charges("BUY", 10000, CFG)
    # STT 10 + exchange ~0.30 + SEBI 0.01 + GST ~0.05 + stamp 1.5
    assert 11.5 < c < 12.2


def test_sell_charges_include_dp():
    assert order_charges("SELL", 10000, CFG) > order_charges("BUY", 10000, CFG) + 10


def test_limit_buy_fills_at_open_when_below_limit():
    md, days = market([(100, 101, 99, 100), (100.5, 102, 100, 101)])
    led = Ledger("T", 25000, CFG)
    led.queue(PendingOrder("BUY", "ABC", amount=5000, limit=101, params={"stop_pct": 10}))
    led.process_day(md, days[1])
    pos = led.positions["ABC"]
    assert pos.entry_price == round(100.5 * 1.001, 2)
    assert pos.qty == 49
    assert led.cash < 25000 - 49 * 100.5


def test_limit_buy_expires_when_gapping_above_limit():
    md, days = market([(100, 101, 99, 100), (105, 106, 104, 105)])
    led = Ledger("T", 25000, CFG)
    led.queue(PendingOrder("BUY", "ABC", amount=5000, limit=101))
    led.process_day(md, days[1])
    assert "ABC" not in led.positions
    assert led.cash == 25000


def test_stop_gap_fills_at_worse_open():
    md, days = market([(100, 101, 99, 100), (100, 101, 99, 100), (80, 82, 78, 81)])
    led = Ledger("T", 25000, CFG)
    led.queue(PendingOrder("BUY", "ABC", amount=5000, limit=101, params={"stop_pct": 10}))
    led.process_day(md, days[1])
    led.process_day(md, days[2])
    assert "ABC" not in led.positions
    sell = [t for t in led.flush()[0] if t["side"] == "SELL"][0]
    assert sell["price"] == round(80 * 0.999, 2)      # gapped below the 90 stop
    assert sell["pnl"] < 0


def test_trailing_stop_moves_up():
    md, days = market([(100, 101, 99, 100), (100, 101, 99, 100), (110, 120, 109, 119), (118, 118, 107, 108)])
    led = Ledger("T", 25000, CFG)
    led.queue(PendingOrder("BUY", "ABC", amount=5000, limit=101, params={"stop_pct": 10, "trailing": True}))
    for d in days[1:3]:
        led.process_day(md, d)
    assert led.positions["ABC"].stop == 108.0         # 10% under the 120 high
    led.process_day(md, days[3])
    assert "ABC" not in led.positions


def test_target_exit():
    md, days = market([(100, 101, 99, 100), (100, 101, 99, 100), (110, 125, 109, 121)])
    led = Ledger("T", 25000, CFG)
    led.queue(PendingOrder("BUY", "ABC", amount=5000, limit=101, params={"stop_pct": 10, "target_pct": 20}))
    led.process_day(md, days[1])
    led.process_day(md, days[2])
    sell = [t for t in led.flush()[0] if t["side"] == "SELL"][0]
    assert sell["reason"].startswith("target")


def test_never_spends_more_than_capital():
    md, days = market([(100, 101, 99, 100), (100, 101, 99, 100)])
    led = Ledger("T", 25000, CFG)
    for _ in range(3):
        led.queue(PendingOrder("BUY", "ABC", amount=20000, limit=101))
    led.process_day(md, days[1])
    assert led.cash >= 0
    assert led.positions["ABC"].qty * 100 < 25000      # duplicate orders were ignored


def test_quality_filter_rules():
    good = {"roe": 20, "roce": 22, "promoter_change_3y": 0, "pledge_pct": 0}
    assert quality_pass(good)
    assert not quality_pass({**good, "roce": 10})
    assert quality_pass({**good, "roce": 2, "is_financial": True})
    assert not quality_pass({**good, "pledge_pct": 20})
    assert not quality_pass({**good, "promoter_change_3y": -5})


def test_fundamentals_are_point_in_time():
    md = MarketData(fundamentals={"ABC": [("2026-01-10", {"roe": 10}), ("2026-04-10", {"roe": 30})]})
    assert md.fundamentals_at("ABC", "2026-02-01")["roe"] == 10
    assert md.fundamentals_at("ABC", "2026-01-05") is None


def test_full_engine_runs_all_strategies(tmp_path):
    store = Store(str(tmp_path / "t.db"))
    md = generate(n_symbols=30, n_days=400, seed=4)
    n = Engine(CFG, store, md, mode="backtest").run()
    assert n > 100
    for sid in [f"S{i}" for i in range(1, 16)]:
        eq = store.equity("backtest", sid)
        assert eq, sid
        assert all(r["cash"] >= -0.01 for r in eq), sid
        assert eq[-1]["equity"] > 0
    stats = summarize(store.equity("backtest", "S1"), store.trades("backtest", "S1"), 25000)
    assert "sharpe" in stats


def test_kill_switch_stops_processing(tmp_path):
    store = Store(str(tmp_path / "k.db"))
    md = generate(n_symbols=5, n_days=300, seed=4)
    store.set_state("kill_switch", True)
    Engine(CFG, store, md, mode="paper").run()
    assert store.equity("paper") == []
