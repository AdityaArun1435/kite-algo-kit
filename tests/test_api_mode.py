"""Mode switch tests (offline, synthetic)."""
import asyncio
import importlib
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import kitealgo
from kitealgo.store import Store

SRC = "SYNTHETIC (test fixture)"


class StubQuotes:
    ok, forbid = None, False

    def get(self, symbols):
        assert not self.forbid, "live quotes requested in backtest view"
        return {}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    saved, preloaded = dict(os.environ), "kitealgo.api" in sys.modules
    monkeypatch.setenv("KITEALGO_DB", str(tmp_path / "api.db"))
    monkeypatch.setenv("KITEALGO_NO_WATCHDOG", "1")
    api = importlib.import_module("kitealgo.api")
    store, quotes = Store(str(tmp_path / "seed.db")), StubQuotes()
    for mode, day, end, sym in (("paper", "2026-12-0", 26000, "PAPERONLY"), ("backtest", "2025-01-0", 31000, "BACKONLY")):
        store.record_equity(mode, "S1", day + "7", 0, 0, 25000)
        store.record_equity(mode, "S1", day + "8", 0, 0, end)
        for side, px, d in (("BUY", 100, day + "7"), ("SELL", 110, day + "8")):
            store.record_trade(mode, "S1", {"symbol": sym, "side": side, "qty": 10, "price": px, "date": d, "charges": 1,
                                            "reason": mode, "pnl": 99 if side == "SELL" else None})
            store.log(d, mode, "S1", side, f"{side} 10 {sym} @ {px} ({mode})")
    store.set_state("backtest:data_source", SRC)
    monkeypatch.setattr(api, "store", store)
    monkeypatch.setattr(api, "QUOTES", quotes)
    monkeypatch.setattr(api, "DEMO", False)
    yield TestClient(api.app), api, quotes      # not a context manager: no startup hooks
    if not preloaded:
        sys.modules.pop("kitealgo.api", None)
        vars(kitealgo).pop("api", None)
    os.environ.clear()
    os.environ.update(saved)


def test_overview_default_is_paper_and_backtest_is_separate(env):
    client, api, quotes = env
    paper = client.get("/api/overview").json()
    assert paper["mode"] == "paper" and "data_source" not in paper
    assert paper["curves"] == client.get("/api/overview?mode=paper").json()["curves"]
    assert paper["curves"]["S1"][-1]["pct"] == round((26000 / api.CAPITAL - 1) * 100, 2)
    assert "BACKONLY" not in json.dumps(paper) and next(r for r in paper["strategies"] if r["id"] == "S1")["promotion"]
    quotes.forbid = True                        # any live quote request now fails the test
    bt = client.get("/api/overview?mode=backtest").json()
    assert bt["mode"] == "backtest" and bt["data_source"] == SRC and set(bt["health"]) == {"demo", "kill_switch", "live_trading"}
    assert [p["date"] for p in bt["curves"]["S1"]] == ["2025-01-07", "2025-01-08"]
    assert bt["curves"]["S1"][-1]["pct"] == round((31000 / api.CAPITAL - 1) * 100, 2)
    assert bt["totals"]["trades_today"] == 1 and {e["message"][-10:] for e in bt["events"]} == {"(backtest)"}
    assert "PAPERONLY" not in json.dumps(bt) and all(r["promotion"] == [] for r in bt["strategies"])


def test_strategy_default_is_paper_and_backtest_is_separate(env):
    client, _, quotes = env
    paper = client.get("/api/strategy/S1").json()
    assert paper["mode"] == "paper" and paper["promotion"] and paper == client.get("/api/strategy/S1?mode=paper").json()
    assert [e["equity"] for e in paper["equity"]] == [25000, 26000]
    assert {o["symbol"] for o in paper["orders"]} == {"PAPERONLY"}
    quotes.forbid = True
    bt = client.get("/api/strategy/S1?mode=backtest").json()
    assert bt["mode"] == "backtest" and bt["data_source"] == SRC and bt["promotion"] == []
    assert [e["equity"] for e in bt["equity"]] == [25000, 31000] and "PAPERONLY" not in json.dumps(bt)


@pytest.mark.parametrize("path", ["/api/overview", "/api/strategy/S1"])
@pytest.mark.parametrize("mode", ["live", "", "BACKTEST"])
def test_unknown_mode_is_rejected(env, path, mode):
    assert env[0].get(path, params={"mode": mode}).status_code == 400


def test_stream_event_is_tagged_paper(env):
    """Regression: the SSE snapshot had no mode, so the client lost its view mode and asked for ?mode=undefined."""
    _, api, _ = env

    async def first_event():
        body = (await api.stream()).body_iterator
        try:
            return await body.__anext__()
        finally:
            await body.aclose()

    ev = asyncio.run(first_event())
    assert json.loads(ev.removeprefix("data: "))["mode"] == "paper" and "BACKONLY" not in ev


def test_backtest_view_still_reports_kill_switch(env):
    client, api, _ = env
    api.store.set_state("kill_switch", True)
    h = client.get("/api/overview?mode=backtest").json()["health"]
    assert h["kill_switch"] is True and "bot_alive" not in h and "market" not in h


def test_client_does_not_read_view_mode_from_snapshots():
    js = (Path(kitealgo.__file__).parent / "web" / "app.js").read_text(encoding="utf-8")
    assert "SNAP.mode" not in js
