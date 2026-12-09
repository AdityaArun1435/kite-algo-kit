"""Demo mode: the full dashboard on simulated data. No Zerodha, OpenAlgo or API keys needed.

  kitealgo demo            opens http://127.0.0.1:8000

Everything you see is generated: ~3 months of strategy results, open positions whose prices
move every few seconds, and a trade log. Nothing is real and nothing is sent anywhere.
"""
import math
import os
import random
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import pandas as pd

SYMBOLS = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "LT", "BEL", "HAL", "TITAN", "SBIN",
           "ITC", "BHARTIARTL", "TATAMOTORS", "SUNPHARMA", "MARUTI", "AXISBANK", "NTPC", "POWERGRID"]
BASE = {"RELIANCE": 1290, "TCS": 3950, "INFY": 1250, "HDFCBANK": 1780, "ICICIBANK": 1340, "LT": 4170, "BEL": 420,
        "HAL": 4310, "TITAN": 4840, "SBIN": 860, "ITC": 410, "BHARTIARTL": 1990, "TATAMOTORS": 690,
        "SUNPHARMA": 1720, "MARUTI": 12900, "AXISBANK": 1180, "NTPC": 340, "POWERGRID": 300}

# (drift per day, daily volatility) per strategy: a spread of good, flat and bad, like a real test
PROFILE = {"S1": (.0007, .006), "S2": (.0005, .005), "S3": (.0009, .009), "S4": (.0003, .006), "S5": (.0006, .007),
           "S6": (.0004, .007), "S7": (.0012, .010), "S8": (.0002, .005), "S9": (.0005, .006), "S10": (.0006, .009),
           "S11": (.0001, .005), "S12": (.0010, .010), "S13": (.0004, .006), "S14": (.0003, .008), "S15": (0, 0),
           "S16": (-.0003, .004), "S17": (-.0006, .004), "S18": (.0004, .005), "S19": (-.0002, .003)}
REASONS_IN = ["pullback to 50-day avg, green close", "new 52-week high on 2x volume", "RSI back above 30",
              "golden cross", "20-day breakout", "momentum top 4 rebalance", "broke 9:15-9:30 high", "bounced off VWAP"]
REASONS_OUT = ["target +20%", "10% trailing stop", "time exit after 6 weeks", "stop 1240.77", "3:20 PM square-off",
               "middle band reached", "10-day low"]


def build(db_path, capital=25000, days=70, seed=11):
    from kitealgo.intraday import ist_now
    from kitealgo.store import Store
    from kitealgo.strategies import every_strategy
    rnd = random.Random(seed)
    store = Store(db_path)
    end = ist_now().date() - pd.Timedelta(days=1)
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=end, periods=days)]
    last_eq = {}
    for cls in every_strategy():
        sid = cls.id
        drift, vol = PROFILE.get(sid, (.0003, .006))
        intraday = getattr(cls, "intraday", False)
        eq = capital
        for d in dates:
            eq *= 1 + rnd.gauss(drift, vol)
            store.record_equity("paper", sid, d, round(eq * .35, 2), 0 if intraday else round(eq * .65, 2), round(eq, 2))
        last_eq[sid] = eq
        if sid in ("S6", "S15"):
            continue
        n = rnd.randint(10, 26) if intraday else rnd.randint(3, 12)
        for _ in range(n):
            i = rnd.randint(0, len(dates) - 8)
            j = i if intraday else i + rnd.randint(2, 7)
            sym = rnd.choice(SYMBOLS)
            px = BASE[sym] * rnd.uniform(.92, 1.06)
            qty = max(1, int(capital / 3 / px))
            win = rnd.random() < (.58 if drift > 0 else .42)
            exit_px = px * (1 + (rnd.uniform(.004, .06) if win else -rnd.uniform(.003, .05)) * (.25 if intraday else 1))
            charges = round(px * qty * (.0006 if intraday else .0013), 2)
            store.record_trade("paper", sid, {"symbol": sym, "side": "BUY", "qty": qty, "price": round(px, 2), "date": dates[i],
                                              "charges": charges, "reason": rnd.choice(REASONS_IN)})
            store.record_trade("paper", sid, {"symbol": sym, "side": "SELL", "qty": qty, "price": round(exit_px, 2),
                                              "date": dates[min(j, len(dates) - 1)], "charges": charges,
                                              "reason": rnd.choice(REASONS_OUT), "pnl": round((exit_px - px) * qty - 2 * charges, 2)})
    holdings = {"S1": ["BEL", "HAL"], "S3": ["TITAN"], "S7": ["BHARTIARTL", "LT", "SUNPHARMA"], "S12": ["HAL"],
                "S9": ["SBIN"], "S16": ["LT"], "S18": ["INFY", "TITAN"]}
    for sid, syms in holdings.items():
        intraday = sid in ("S16", "S17", "S18", "S19")
        pos, value = {}, 0.0
        for s in syms:
            entry = BASE[s] * rnd.uniform(.985, 1.0)
            qty = max(1, int(last_eq[sid] * .85 / len(syms) / entry))
            value += qty * entry
            pos[s] = {"symbol": s, "qty": qty, "stop": round(entry * (.99 if intraday else .9), 2),
                      ("entry" if intraday else "entry_price"): round(entry, 2),
                      ("entry_time" if intraday else "entry_date"): "10:40" if intraday else dates[-rnd.randint(2, 9)]}
        # cash + positions at entry = the strategy's last recorded value, like a real ledger
        store.save_ledger("paper", sid, {"cash": round(last_eq[sid] - value, 2), "positions": pos, "pending": []})
    for d in dates[-4:]:
        for _ in range(4):
            sid = rnd.choice(["S1", "S3", "S7", "S12", "S16", "S18", "S19"])
            sym = rnd.choice(SYMBOLS)
            side = rnd.choice(["BUY", "SELL"])
            store.log(d, "paper", sid, side, f"{side} {rnd.randint(2, 30)} {sym} @ {BASE[sym] * rnd.uniform(.97, 1.03):.2f} "
                                             f"({rnd.choice(REASONS_IN if side == 'BUY' else REASONS_OUT)})")
    store.set_state("demo", True)
    return store


class DemoQuotes:
    """Prices that wander a little every few seconds, so the dashboard looks live."""

    def __init__(self):
        self.px, self.ok, self.t0 = dict(BASE), True, time.time()

    def get(self, symbols):
        out = {}
        for s in symbols:
            p = self.px.get(s, 1000.0)
            p *= 1 + random.gauss(0.00015, 0.0012)
            self.px[s] = p
            out[s] = round(p, 2)
        return out


def main(port=8000, open_browser=True):
    tmp = Path(tempfile.mkdtemp(prefix="kitealgo-demo-"))
    db = tmp / "demo.db"
    os.environ["KITEALGO_HOME"] = str(tmp)
    os.environ["KITEALGO_DB"] = str(db)
    os.environ["KITEALGO_NO_WATCHDOG"] = "1"
    os.environ["KITEALGO_DEMO"] = "1"
    print("Building simulated results (nothing here is real market data)...")
    store = build(str(db))

    def beat():
        from kitealgo.intraday import ist_now
        while True:
            store.set_state("heartbeat", ist_now().isoformat())
            time.sleep(30)
    threading.Thread(target=beat, daemon=True).start()

    import uvicorn
    url = f"http://127.0.0.1:{port}"
    print(f"Demo dashboard: {url}   (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run("kitealgo.api:app", host="127.0.0.1", port=port, log_level="warning")
