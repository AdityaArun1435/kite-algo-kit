from kitealgo.report import day_report, strategy_rows
from kitealgo.store import Store


def test_day_report_lists_every_strategy(tmp_path):
    store = Store(str(tmp_path / "r.db"))
    for sid, a, b in [("S6", 25000, 25100), ("S1", 25000, 25300), ("S7", 25000, 24800), ("S16", 25000, 25050)]:
        store.record_equity("paper", sid, "2026-12-07", 0, 0, a)
        store.record_equity("paper", sid, "2026-12-08", 0, 0, b)
    store.record_trade("paper", "S1", {"symbol": "BEL", "side": "BUY", "qty": 10, "price": 420, "date": "2026-12-08",
                                      "charges": 5, "reason": "x"})
    rows, day, dates = strategy_rows(store, 25000)
    assert day == "2026-12-08" and len(dates) == 2
    assert len(rows) == 19 and rows[-1]["id"] == "S6"
    s1 = next(r for r in rows if r["id"] == "S1")
    assert s1["today"] == 300 and s1["buys_today"] == 1 and s1["return_pct"] == 1.2
    text = day_report(store, 25000)
    assert "Leader: S1" in text and "Intraday" in text and "S16" in text and "+₹300 today" in text
    assert len(text) < 4000


def test_day_report_empty(tmp_path):
    assert "No results yet" in day_report(Store(str(tmp_path / "e.db")), 25000)


def test_complete_days_skips_today_before_close(monkeypatch):
    import pandas as pd
    from datetime import datetime
    import kitealgo.intraday as intraday
    from kitealgo.live import complete_days
    days = list(pd.to_datetime(["2026-12-08", "2026-12-09"]))
    monkeypatch.setattr(intraday, "ist_now", lambda: datetime(2026, 12, 9, 9, 13))
    assert [str(d)[:10] for d in complete_days(days)] == ["2026-12-08"]
    monkeypatch.setattr(intraday, "ist_now", lambda: datetime(2026, 12, 9, 15, 40))
    assert [str(d)[:10] for d in complete_days(days)] == ["2026-12-08", "2026-12-09"]


def test_demo_builds_full_dataset(tmp_path):
    from kitealgo.demo import DemoQuotes, build
    from kitealgo.report import strategy_rows
    store = build(str(tmp_path / "d.db"))
    rows, day, dates = strategy_rows(store, 25000)
    assert len(dates) == 70 and len(rows) == 19
    assert any(r["holdings"] for r in rows) and any(r["trades"] for r in rows)
    q = DemoQuotes().get(["BEL", "TCS"])
    assert set(q) == {"BEL", "TCS"} and q["BEL"] > 0
