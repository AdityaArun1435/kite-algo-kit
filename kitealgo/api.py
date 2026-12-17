"""Dashboard backend: REST + a live Server-Sent Events stream.

Run:  kitealgo dashboard            (or: uvicorn kitealgo.api:app --port 8000)
Open: http://127.0.0.1:8000

Live prices for open positions come from OpenAlgo quotes (your Kite data) and are cached
for a few seconds. Without OpenAlgo the dashboard still works on end-of-day values.
"""
import asyncio
import json
import os
import threading
import time
from pathlib import Path

import pandas as pd
import requests
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from kitealgo import __version__, metrics
from kitealgo.config import load_config
from kitealgo.store import Store
from kitealgo.strategies import every_strategy, load_plugins

cfg = load_config()
load_plugins(cfg)
store = Store(os.environ.get("KITEALGO_DB", cfg["data"]["db_path"]))
CAPITAL = cfg["capital_per_strategy"]
BENCH = "S6"
MODE = "paper"
MODES = ("paper", "backtest")
DEMO = os.environ.get("KITEALGO_DEMO") == "1"
WEB = Path(__file__).resolve().parent / "web"


def meta_map():
    return {cls.id: cls().meta() for cls in every_strategy()}


META = meta_map()
app = FastAPI(title="kite-algo-kit", version=__version__)
app.mount("/static", StaticFiles(directory=WEB), name="static")


# ------------------------------------------------------------------ time and health

def ist_now():
    from kitealgo.intraday import ist_now as _now
    return _now()


def market_status(now=None):
    if DEMO:
        return "open", "Demo: simulated data"
    now = now or ist_now()
    if now.weekday() >= 5:
        return "closed", "Weekend"
    t = (now.hour, now.minute)
    if t < (9, 15):
        return "pre", "Opens 9:15"
    if t < (15, 30):
        return "open", "Market open"
    return "closed", "Closed for the day"


def health():
    beat = store.get_state("heartbeat")
    tick = store.get_state("intraday:last_tick")
    now = ist_now()
    age = None
    if beat:
        age = round((now - pd.Timestamp(beat).to_pydatetime()).total_seconds() / 60, 1)
    status, label = market_status(now)
    alive = age is not None and age <= cfg.get("watchdog", {}).get("max_silence_minutes", 15)
    return {"bot_alive": alive, "heartbeat_age_min": age, "last_heartbeat": beat, "last_intraday_tick": tick,
            "market": status, "market_label": label, "now": now.strftime("%Y-%m-%d %H:%M:%S"),
            "kill_switch": store.get_state("kill_switch", False),
            "live_trading": bool(cfg.get("openalgo", {}).get("live_trading")) and os.environ.get("ALGO_ALLOW_LIVE") == "yes",
            "demo": DEMO}


# ------------------------------------------------------------------ live quotes (OpenAlgo)

class Quotes:
    """Last traded prices from OpenAlgo, cached for `ttl` seconds."""

    def __init__(self, ttl=5):
        self.ttl, self.cache, self.lock = ttl, {}, threading.Lock()
        self.host = os.environ.get("OPENALGO_HOST", cfg.get("openalgo", {}).get("host", "http://127.0.0.1:5000")).rstrip("/")
        self.key = os.environ.get("OPENALGO_API_KEY", "")
        self.ok = None

    def _one(self, sym):
        r = requests.post(f"{self.host}/api/v1/quotes", timeout=5,
                          json={"apikey": self.key, "symbol": sym, "exchange": "NSE"})
        d = r.json()
        if d.get("status") != "success":
            raise ValueError(d.get("message", "quote failed"))
        return float(d["data"]["ltp"])

    def get(self, symbols):
        if not self.key or not symbols:
            return {}
        now, out, need = time.time(), {}, []
        with self.lock:
            for s in symbols:
                hit = self.cache.get(s)
                if hit and now - hit[1] < self.ttl:
                    out[s] = hit[0]
                else:
                    need.append(s)
        for s in need:
            try:
                px = self._one(s)
                self.ok = True
                with self.lock:
                    self.cache[s] = (px, time.time())
                out[s] = px
            except Exception:
                self.ok = False
                hit = self.cache.get(s)
                if hit:
                    out[s] = hit[0]
        return out


if DEMO:
    from kitealgo.demo import DemoQuotes
    QUOTES = DemoQuotes()
else:
    QUOTES = Quotes()


# ------------------------------------------------------------------ snapshot builders

def _holdings(ledger):
    rows = []
    for p in (ledger.get("positions") or {}).values():
        rows.append({"symbol": p["symbol"], "qty": p["qty"],
                     "entry": p.get("entry_price", p.get("entry")), "stop": p.get("stop"),
                     "target": p.get("target"), "since": p.get("entry_date", p.get("entry_time"))})
    return rows


def _mode_info(mode):
    if mode not in MODES:
        raise HTTPException(400, "mode must be paper or backtest")
    if mode == "paper":
        return {"mode": mode}
    return {"mode": mode, "data_source": store.get_state("backtest:data_source")}


def _safety_health():
    """Backtest view: expose only the bot's safety state, never bot/market/quote status."""
    h = health()
    return {k: h[k] for k in ("demo", "kill_switch", "live_trading")}


def live_snapshot(mode="paper"):
    """Every strategy's value right now: cash + open positions at live prices (falls back to last close)."""
    from kitealgo.report import strategy_rows
    bt = mode == "backtest"
    rows, day, dates = strategy_rows(store, CAPITAL, mode)
    syms = sorted({h["symbol"] for r in rows for h in r["holdings"]})
    ltp = {} if bt else (QUOTES.get(syms) if market_status()[0] != "pre" else {})
    today = day if bt else str(ist_now().date())
    positions = []
    for r in rows:
        eq = store.equity(mode, r["id"])
        prev_close = next((e["equity"] for e in reversed(eq) if e["date"] < today), CAPITAL)
        priced = bool(r["holdings"]) and all(h["symbol"] in ltp for h in r["holdings"])
        value = r["cash"]
        for h in r["holdings"]:
            px = ltp.get(h["symbol"])
            mark = px if px is not None else h["entry"]
            value += mark * h["qty"]
            positions.append({**h, "strategy": r["id"], "strategy_name": r["name"], "intraday": r["intraday"],
                              "ltp": px, "pnl": round((mark - h["entry"]) * h["qty"], 2),
                              "pnl_pct": round((mark / h["entry"] - 1) * 100, 2) if h["entry"] else 0})
        live_eq = value if not bt and (priced or (r["intraday"] and r["holdings"])) else r["equity"]
        if bt:
            r["promotion"] = []
            if r["verdict"] in ("ready", "failing"):
                r["verdict"], r["verdict_label"] = "backtest", "Simulated result"
        r["live_equity"] = round(live_eq, 2)
        r["live_pnl"] = round(live_eq - CAPITAL, 2)
        r["live_return_pct"] = round((live_eq / CAPITAL - 1) * 100, 2)
        r["day_pnl"] = round(live_eq - prev_close, 2)
        r["priced_live"] = priced
    trading = [r for r in rows if r["id"] != BENCH]
    n = max(len(trading), 1)
    value = sum(r["live_equity"] for r in trading)
    return {
        "day": day, "day_number": len(dates), "started": dates[0] if dates else None, "capital": CAPITAL,
        "mode": mode,
        "strategies": rows, "positions": sorted(positions, key=lambda p: -abs(p["pnl"])),
        "totals": {"strategies": len(trading), "capital": CAPITAL * n, "value": round(value, 2),
                   "pnl": round(value - CAPITAL * n, 2), "return_pct": round((value / (CAPITAL * n) - 1) * 100, 2),
                   "day_pnl": round(sum(r["day_pnl"] for r in trading), 2),
                   "open_positions": len(positions),
                   "deployed": round(sum(p["qty"] * (p["ltp"] or p["entry"]) for p in positions), 2),
                   "trades_today": sum(1 for t in store.trades(mode) if t["date"] == today)},
        "quotes_live": bool(ltp), "quotes_ok": None if bt else QUOTES.ok, "health": _safety_health() if bt else health(),
    }


# ------------------------------------------------------------------ routes

@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/api/health")
def api_health():
    return health()


@app.get("/api/overview")
def overview(mode: str = "paper"):
    info = _mode_info(mode)
    snap = live_snapshot(mode)
    curves = {}
    for r in snap["strategies"]:
        eq = store.equity(mode, r["id"])
        curves[r["id"]] = [{"date": e["date"], "pct": round((e["equity"] / CAPITAL - 1) * 100, 2)} for e in eq]
    events = [e for e in store.events(mode, 300) if e["kind"] in ("BUY", "SELL", "pause", "resume")]
    return metrics.py({**snap, "curves": curves, "events": events[:120], "version": __version__, **info})


@app.get("/api/stream")
async def stream():
    """Server-Sent Events: a fresh live snapshot every 5 seconds while the page is open."""
    async def gen():
        while True:
            snap = await asyncio.to_thread(live_snapshot, "paper")
            yield f"data: {json.dumps(metrics.py(snap))}\n\n"
            await asyncio.sleep(5)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/strategy/{sid}")
def strategy(sid: str, mode: str = "paper"):
    info = _mode_info(mode)
    if sid not in META:
        raise HTTPException(404, "unknown strategy")
    eq, tr = store.equity(mode, sid), store.trades(mode, sid)
    bench_eq = store.equity(mode, BENCH)
    stats = metrics.summarize(eq, tr, CAPITAL, bench_eq if sid != BENCH else None)
    bench_stats = metrics.summarize(bench_eq, [], CAPITAL)
    ledger = store.load_ledger(mode, sid) or {"positions": {}, "cash": CAPITAL}
    df = metrics.equity_frame(eq)
    dd = metrics.drawdown(df["equity"]) if not df.empty else pd.Series(dtype=float)
    trips = metrics.round_trips(tr)
    return metrics.py({
        "meta": META[sid], "stats": stats,
        "promotion": metrics.promotion_checklist(stats, bench_stats) if sid != BENCH and stats and mode == "paper" else [],
        "equity": [{"date": r["date"], "equity": r["equity"]} for r in eq],
        "drawdown": [{"date": d.strftime("%Y-%m-%d"), "dd": round(v * 100, 2)} for d, v in dd.items()],
        "monthly": metrics.monthly_returns(eq, CAPITAL),
        "trades": list(reversed(trips))[:200],
        "orders": list(reversed(tr))[:200],
        "holdings": _holdings(ledger), "cash": ledger.get("cash", CAPITAL),
        **info,
    })


@app.get("/api/events")
def events(limit: int = Query(200, le=1000)):
    return store.events(MODE, limit)


@app.get("/api/export/trades.csv")
def export_trades():
    df = pd.DataFrame(store.trades(MODE))
    return StreamingResponse(iter([df.to_csv(index=False)]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=trades.csv"})


def _auth(token):
    expected = os.environ.get("DASHBOARD_TOKEN")
    if not expected:
        raise HTTPException(403, "Set DASHBOARD_TOKEN in .env to enable the kill switch from the dashboard.")
    if token != expected:
        raise HTTPException(401, "Wrong dashboard token.")


@app.post("/api/kill")
def kill(x_token: str = Header(None)):
    _auth(x_token)
    store.set_state("kill_switch", True)
    store.log(str(ist_now().date()), MODE, "ALL", "pause", "Kill switch ON from dashboard")
    return {"kill_switch": True}


@app.post("/api/resume")
def resume(x_token: str = Header(None)):
    _auth(x_token)
    store.set_state("kill_switch", False)
    store.log(str(ist_now().date()), MODE, "ALL", "resume", "Kill switch OFF from dashboard")
    return {"kill_switch": False}


# ------------------------------------------------------------------ silence alarm

def _watchdog():
    """Runs inside the dashboard process: alert on Telegram if the bot stops checking in during market hours."""
    from kitealgo.telegram import Telegram
    tg = Telegram(cfg, store)
    limit = cfg.get("watchdog", {}).get("max_silence_minutes", 15)
    while True:
        try:
            h = health()
            day = h["now"][:10]
            if h["market"] == "open" and not h["kill_switch"] and not h["bot_alive"]:
                key = f"watchdog:alerted:{day}"
                if not store.get_state(key, False):
                    store.set_state(key, True)
                    age = "never" if h["heartbeat_age_min"] is None else f"{h['heartbeat_age_min']:.0f} min ago"
                    tg.send(f"🚨 kite-algo-kit: the bot has been silent for over {limit} minutes "
                            f"during market hours (last check-in: {age}). Restart it: kitealgo start")
            elif h["bot_alive"]:
                store.set_state(f"watchdog:alerted:{day}", False)
        except Exception as exc:
            print("watchdog:", exc)
        time.sleep(60)


@app.on_event("startup")
def start_watchdog():
    if cfg.get("watchdog", {}).get("enabled", True) and not os.environ.get("KITEALGO_NO_WATCHDOG"):
        threading.Thread(target=_watchdog, daemon=True).start()
