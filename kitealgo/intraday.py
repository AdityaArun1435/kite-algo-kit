"""Intraday paper strategies S16-S19 on Nifty 50 stocks.

Every 5 minutes during market hours the runner pulls today's 5-minute candles
for all Nifty 50 stocks from OpenAlgo (Kite data), lets each strategy enter or
exit, and records paper fills with Zerodha intraday (MIS) charges. Everything is
sold by 15:20, so nothing is held overnight.

Fill rules (conservative):
  - Entries fill at the close of the last completed candle plus slippage.
  - Stops and targets are checked on every completed candle since the last
    check, stop first. A stop fills at the stop, or at the candle open if the
    candle opened below it (the worse price). Same for targets, mirrored.
  - Square-off fills at the last completed candle's close minus slippage.
"""
import math
import threading
import time as _time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

from kitealgo.charges import intraday_charges
from kitealgo.config import redact

MODE = "paper"
NIFTY50_URL = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
HEADERS = {"User-Agent": "Mozilla/5.0 (kite-algo-kit research bot)"}
CANDLE_MIN = 5
MARKET_OPEN = (9, 15)


def ist_now():
    """Current time in IST as a naive datetime (the scheduler runs in IST)."""
    return (datetime.utcnow() + timedelta(hours=5, minutes=30)).replace(microsecond=0)


def hm(text):
    h, m = text.split(":")
    return int(h), int(m)


def at(day, h_m):
    return datetime(day.year, day.month, day.day, h_m[0], h_m[1])


# ---------------------------------------------------------------- data

def load_nifty50(cache_dir):
    path = Path(cache_dir) / "nifty50.csv"
    try:
        r = requests.get(NIFTY50_URL, headers=HEADERS, timeout=20)
        r.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    except Exception:
        if not path.exists():
            raise
    return list(pd.read_csv(path)["Symbol"])


class FeedError(Exception):
    pass


class OpenAlgoFeed:
    """Candles from OpenAlgo's /api/v1/history (Zerodha data via your Kite Connect plan)."""

    def __init__(self, cfg):
        import os
        oa = cfg.get("openalgo", {})
        self.host = os.environ.get("OPENALGO_HOST", oa.get("host", "http://127.0.0.1:5000")).rstrip("/")
        self.apikey = os.environ.get("OPENALGO_API_KEY", "")
        self.interval = cfg.get("intraday", {}).get("candle", "5m")
        self._prev_close = {}

    def _history(self, symbol, interval, start, end):
        body = {"apikey": self.apikey, "symbol": symbol, "exchange": "NSE", "interval": interval,
                "start_date": str(start), "end_date": str(end)}
        try:
            r = requests.post(f"{self.host}/api/v1/history", json=body, timeout=20)
            data = r.json()
        except (requests.RequestException, ValueError) as exc:
            raise FeedError(f"history {symbol}: {exc}") from exc
        if r.status_code >= 400 or data.get("status") == "error":
            raise FeedError(f"history {symbol}: {data.get('message', r.status_code)}")
        return frame(data.get("data") or [])

    def candles(self, symbol, day):
        return self._history(symbol, self.interval, day, day)

    def prev_close(self, symbol, day):
        key = (symbol, str(day))
        if key not in self._prev_close:
            df = self._history(symbol, "D", day - timedelta(days=10), day - timedelta(days=1))
            df = df[df.index.date < day]
            self._prev_close[key] = float(df["close"].iloc[-1]) if not df.empty else None
        return self._prev_close[key]


def frame(rows):
    """OpenAlgo candle list -> DataFrame indexed by IST candle start time."""
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    ts = df["timestamp"]
    if pd.api.types.is_numeric_dtype(ts):
        idx = pd.to_datetime(ts, unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    else:
        idx = pd.to_datetime(ts)
        if idx.dt.tz is not None:
            idx = idx.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df.index = idx
    return df[["open", "high", "low", "close", "volume"]].astype(float).sort_index()


def completed(df, now):
    """Only candles that have fully closed by `now`."""
    if df.empty:
        return df
    return df[df.index + timedelta(minutes=CANDLE_MIN) <= now]


def vwap(df):
    tp = (df["high"] + df["low"] + df["close"]) / 3
    vol = df["volume"].replace(0, 1)
    return (tp * vol).cumsum() / vol.cumsum()


# ---------------------------------------------------------------- strategies

class IntradayStrategy:
    id = "S0I"
    name = "Intraday base"
    family = "intraday"
    description = ""
    rules = []
    stop_pct = 1.0
    target_pct = None
    trail_pct = None
    max_positions = 2
    max_trades_per_stock = 1         # times the same stock can be bought in one day
    max_minutes = None               # time stop: sell if a trade goes nowhere for this long
    needs_news = False
    intraday = True

    def meta(self):
        return {"id": self.id, "name": self.name, "family": self.family, "description": self.description,
                "rules": self.rules, "stop_pct": self.stop_pct, "trailing": bool(self.trail_pct),
                "target_pct": self.target_pct, "max_hold_days": 0, "market_filter": False,
                "rebalance": None, "needs_news": False, "intraday": True}

    def entries(self, now, data):
        """data: {symbol: {"c": completed candles today, "prev_close": float}}.
        Return [(symbol, score, reason, stop_price, target_price_or_None)]."""
        return []


class S16OpeningRangeBreakout(IntradayStrategy):
    id = "S16"
    name = "Opening Range Breakout"
    description = "Buys when a stock breaks above its first 15 minutes' high on strong volume."
    rules = ["Opening range = high and low from 9:15 to 9:30",
             "Buy when a 5-minute candle closes above the range high, within 1% of it, on above-average volume",
             "Stop at the range low (at most 1.5% below entry); target = 2x the risk",
             "No new buys after 2:30 PM; everything sold by 3:20 PM"]
    target_pct = None

    def entries(self, now, data):
        out = []
        if now < at(now, (9, 35)):
            return out
        for sym, d in data.items():
            c = d["c"]
            rng = c[c.index < at(now, (9, 30))]
            after = c[c.index >= at(now, (9, 30))]
            if len(rng) < 3 or after.empty:
                continue
            hi, lo = rng["high"].max(), rng["low"].min()
            last = after.iloc[-1]
            avg_vol = c["volume"].mean()
            recent = after.iloc[-2:]           # the latest two 5-minute candles (covers a missed check)
            breakout = ((recent["close"] > hi) & (recent["volume"] > avg_vol)).any()
            if breakout and hi < last["close"] <= hi * 1.01:
                stop = max(lo, last["close"] * 0.985)
                risk = last["close"] - stop
                if risk <= 0:
                    continue
                out.append((sym, last["volume"] / max(avg_vol, 1), f"broke 9:15-9:30 high {hi:.2f}",
                            round(stop, 2), round(last["close"] + 2 * risk, 2)))
        return out


class S17VWAPBounce(IntradayStrategy):
    id = "S17"
    name = "VWAP Bounce"
    description = "In stocks already up on the day, buys the dip back to the day's average price (VWAP)."
    rules = ["Stock up at least 0.5% from yesterday's close",
             "Price dipped to within 0.2% of VWAP in the last 3 candles, then closed back above it on a green candle",
             "Stop 0.8% below VWAP; target +1.5%",
             "No new buys after 2:30 PM; everything sold by 3:20 PM"]

    def entries(self, now, data):
        out = []
        if now < at(now, (9, 45)):
            return out
        for sym, d in data.items():
            c, pc = d["c"], d["prev_close"]
            if len(c) < 6 or not pc:
                continue
            v = vwap(c)
            last = c.iloc[-1]
            change = (last["close"] / pc - 1) * 100
            touched = (c["low"].iloc[-3:] <= v.iloc[-3:] * 1.002).any()
            if change >= 0.5 and touched and last["close"] > v.iloc[-1] and last["close"] > last["open"]:
                out.append((sym, change, f"bounced off VWAP {v.iloc[-1]:.2f}, up {change:.1f}% on day",
                            round(v.iloc[-1] * 0.992, 2), round(last["close"] * 1.015, 2)))
        return out


class S18IntradayMomentum(IntradayStrategy):
    id = "S18"
    name = "Intraday Momentum"
    description = "After 10:15, buys the day's strongest Nifty 50 stocks while they stay above VWAP."
    rules = ["From 10:15 AM, rank Nifty 50 by % gain from yesterday's close",
             "Buy the top stocks that are up at least 1% and above VWAP",
             "1% trailing stop, no fixed target",
             "No new buys after 2:30 PM; everything sold by 3:20 PM"]
    trail_pct = 1.0

    def entries(self, now, data):
        out = []
        if now < at(now, (10, 15)):
            return out
        for sym, d in data.items():
            c, pc = d["c"], d["prev_close"]
            if len(c) < 6 or not pc:
                continue
            last = c.iloc[-1]
            change = (last["close"] / pc - 1) * 100
            if change >= 1.0 and last["close"] > vwap(c).iloc[-1]:
                out.append((sym, change, f"up {change:.1f}% on day, above VWAP", round(last["close"] * 0.99, 2), None))
        return out


class S19Scalper(IntradayStrategy):
    id = "S19"
    name = "Small-Profit Scalper"
    description = "Many quick trades: takes +0.5% and gets out, cuts losers at -0.5%, can trade the same stock up to 3 times a day."
    rules = ["Checks Nifty 50 every 5 minutes from 9:30 AM",
             "Buy when a stock up 0.3% to 3% on the day closes a green candle above the previous candle's high, above VWAP, on 1.2x normal volume",
             "Target +0.5%, stop -0.5%; if neither hits within 45 minutes, sell anyway",
             "Up to 3 trades per stock per day; no new buys after 2:30 PM; everything sold by 3:20 PM",
             "Needs to win roughly 60%+ of trades to beat costs"]
    max_positions = 2
    max_trades_per_stock = 3
    max_minutes = 45

    def entries(self, now, data):
        out = []
        if now < at(now, (9, 30)):
            return out
        for sym, d in data.items():
            c, pc = d["c"], d["prev_close"]
            if len(c) < 8 or not pc:
                continue
            v = vwap(c)
            last, prev = c.iloc[-1], c.iloc[-2]
            change = (last["close"] / pc - 1) * 100
            avg_vol = c["volume"].iloc[-21:-1].mean()
            if (0.3 <= change <= 3.0 and last["close"] > v.iloc[-1] and last["close"] > prev["high"]
                    and last["close"] > last["open"] and last["volume"] > 1.2 * max(avg_vol, 1)):
                out.append((sym, last["volume"] / max(avg_vol, 1), f"quick breakout above {prev['high']:.2f}",
                            round(last["close"] * 0.995, 2), round(last["close"] * 1.005, 2)))
        return out


INTRADAY_STRATEGIES = [S16OpeningRangeBreakout, S17VWAPBounce, S18IntradayMomentum, S19Scalper]


# ---------------------------------------------------------------- ledger

@dataclass
class IPos:
    symbol: str
    qty: int
    entry: float
    stop: float
    target: float
    trail_pct: float
    highest: float
    entry_time: str
    reason: str
    cost: float


class IntradayLedger:
    def __init__(self, strategy_id, capital, cfg):
        self.strategy_id, self.capital, self.cfg = strategy_id, capital, cfg
        self.cash = float(capital)
        self.positions = {}
        self.day = None
        self.traded_today = []
        self.last_seen = None            # last candle start time already checked for stops
        self.trade_log, self.event_log = [], []

    def to_dict(self):
        return {"strategy_id": self.strategy_id, "capital": self.capital, "cash": self.cash, "intraday": True,
                "positions": {s: asdict(p) for s, p in self.positions.items()}, "pending": [],
                "day": self.day, "traded_today": self.traded_today, "last_seen": self.last_seen}

    @classmethod
    def from_dict(cls, d, cfg):
        led = cls(d["strategy_id"], d["capital"], cfg)
        led.cash = d["cash"]
        led.positions = {s: IPos(**p) for s, p in d.get("positions", {}).items()}
        led.day, led.traded_today, led.last_seen = d.get("day"), d.get("traded_today", []), d.get("last_seen")
        return led

    def new_day(self, day):
        if self.day != str(day):
            self.day, self.traded_today, self.last_seen = str(day), [], None

    def _slip(self, price, side):
        pct = self.cfg.get("intraday", {}).get("slippage_pct", self.cfg["slippage_pct"])
        s = pct / 100
        return price * (1 + s) if side == "BUY" else price * (1 - s)

    def _record(self, side, sym, qty, price, when, charges, reason, pnl=None):
        self.trade_log.append({"side": side, "symbol": sym, "qty": qty, "price": round(price, 2),
                               "date": str(when.date()), "charges": charges,
                               "reason": f"{when:%H:%M} {reason}", "pnl": pnl})

    def buy(self, sym, price, stop, target, trail_pct, amount, when, reason):
        fill = round(self._slip(price, "BUY"), 2)
        qty = math.floor(min(amount, self.cash) / (fill * 1.001))
        if qty < 1:
            return False
        value = qty * fill
        charges = intraday_charges("BUY", value, self.cfg)
        if value + charges > self.cash:
            qty -= 1
            if qty < 1:
                return False
            value = qty * fill
            charges = intraday_charges("BUY", value, self.cfg)
        self.cash -= value + charges
        self.positions[sym] = IPos(sym, qty, fill, stop, target, trail_pct, fill, f"{when:%H:%M}", reason, value + charges)
        self.traded_today.append(sym)
        self._record("BUY", sym, qty, fill, when, charges, reason)
        return True

    def sell(self, sym, price, when, reason):
        p = self.positions.pop(sym)
        fill = round(self._slip(price, "SELL"), 2)
        value = p.qty * fill
        charges = intraday_charges("SELL", value, self.cfg)
        self.cash += value - charges
        self._record("SELL", sym, p.qty, fill, when, charges, reason, round(value - charges - p.cost, 2))

    def check_exits(self, sym, candles):
        """Walk completed candles after entry/last check; stop first, then target, then trail."""
        p = self.positions.get(sym)
        if p is None:
            return
        if candles.empty:
            return
        entry_t = at(candles.index[0], hm(p.entry_time))
        seen = pd.Timestamp(self.last_seen) if self.last_seen else None
        for t, bar in candles.iterrows():
            if t < entry_t or (seen is not None and t <= seen):
                continue                 # signal candle, or already checked on an earlier tick
            when = t + timedelta(minutes=CANDLE_MIN)
            if bar["low"] <= p.stop:
                self.sell(sym, min(bar["open"], p.stop), when, f"stop {p.stop:.2f}")
                return
            if p.target and bar["high"] >= p.target:
                self.sell(sym, max(bar["open"], p.target), when, f"target {p.target:.2f}")
                return
            if p.trail_pct and bar["high"] > p.highest:
                p.highest = bar["high"]
                p.stop = max(p.stop, round(p.highest * (1 - p.trail_pct / 100), 2))

    def flush(self):
        t, e = self.trade_log, self.event_log
        self.trade_log, self.event_log = [], []
        return t, e


# ---------------------------------------------------------------- runner

class IntradayRunner:
    def __init__(self, cfg, store, feed=None, tg=None, strategies=None, universe=None):
        self.cfg, self.store, self.tg = cfg, store, tg
        self.icfg = cfg.get("intraday", {})
        self.feed = feed or OpenAlgoFeed(cfg)
        self.strategies = [cls() for cls in (strategies or INTRADAY_STRATEGIES)]
        self.capital = cfg["capital_per_strategy"]
        self._universe = universe
        self.no_entries_after = hm(self.icfg.get("no_new_entries_after", "14:30"))
        self.square_off_at = hm(self.icfg.get("square_off", "15:20"))
        self.max_positions = int(self.icfg.get("max_positions", 2))
        self.leverage = float(self.icfg.get("leverage", 1))
        self.lock = threading.Lock()        # tick and square-off never run at the same time

    def universe(self):
        if self._universe is None:
            self._universe = load_nifty50(self.cfg["data"]["cache_dir"])
        return self._universe

    def ledger(self, sid):
        saved = self.store.load_ledger(MODE, sid)
        return IntradayLedger.from_dict(saved, self.cfg) if saved else IntradayLedger(sid, self.capital, self.cfg)

    def save(self, led, day):
        trades, events = led.flush()
        for t in trades:
            self.store.record_trade(MODE, led.strategy_id, t)
            self.store.log(str(day), MODE, led.strategy_id, t["side"],
                           f"{t['side']} {t['qty']} {t['symbol']} @ {t['price']} ({t['reason']})")
        for kind, msg in events:
            self.store.log(str(day), MODE, led.strategy_id, kind, msg)
        self.store.save_ledger(MODE, led.strategy_id, led.to_dict())

    def _warn_once(self, day, text):
        key = f"intraday:warned:{day}"
        if not self.store.get_state(key, False):
            self.store.set_state(key, True)
            if self.tg:
                self.tg.send(text)
            print(text)

    def fetch(self, day, now, symbols):
        data, errors = {}, 0
        for sym in symbols:
            try:
                c = completed(self.feed.candles(sym, day), now)
                if c.empty:
                    continue
                data[sym] = {"c": c, "prev_close": self.feed.prev_close(sym, day)}
            except FeedError as exc:
                errors += 1
                if errors >= 3:
                    raise
                print("intraday feed:", redact(exc))
            _time.sleep(0.35)          # Kite historical API allows about 3 requests a second
        return data

    def tick(self, now=None):
        """One check (every 5 minutes): exits on all positions, then new entries."""
        with self.lock:
            self._tick(now or ist_now())

    def _tick(self, now):
        if now.weekday() >= 5 or self.store.get_state("kill_switch", False):
            return
        day = now.date()
        if now < at(now, (9, 30)):
            return
        if now >= at(now, self.square_off_at):
            self._square_off(now)
            return
        ledgers = {st.id: self.ledger(st.id) for st in self.strategies}
        self._close_stale(ledgers, day)
        try:
            data = self.fetch(day, now, self.universe())
        except FeedError as exc:
            self._warn_once(day, f"⚠️ Intraday strategies S16-S19 can't get prices: {exc}\n"
                                 "Usually this means today's Zerodha login in OpenAlgo is missing. Log in at http://127.0.0.1:5000 in Brave.")
            return
        self.store.set_state("intraday:last_tick", now.isoformat())
        if not data:
            return                      # holiday, or market data not started yet
        for led in ledgers.values():
            led.new_day(day)
        entries_open = now < at(now, self.no_entries_after)
        for st in self.strategies:
            led = ledgers[st.id]
            max_pos = getattr(st, "max_positions", self.max_positions) or self.max_positions
            for sym in list(led.positions):
                if sym in data:
                    led.check_exits(sym, data[sym]["c"])
                p = led.positions.get(sym)
                if p and st.max_minutes and sym in data and now - at(now, hm(p.entry_time)) >= timedelta(minutes=st.max_minutes):
                    led.sell(sym, data[sym]["c"]["close"].iloc[-1], now, f"time stop after {st.max_minutes} min")
            if entries_open:
                slots = max_pos - len(led.positions)
                if slots > 0:
                    cands = [c for c in st.entries(now, data) if c[0] not in led.positions
                             and led.traded_today.count(c[0]) < st.max_trades_per_stock]
                    cands.sort(key=lambda x: -x[1])
                    for sym, score, reason, stop, target in cands[:slots]:
                        equity = led.cash + sum(p.qty * data[p.symbol]["c"]["close"].iloc[-1]
                                                for p in led.positions.values() if p.symbol in data)
                        amount = min(equity * self.leverage / max_pos, led.cash)
                        price = data[sym]["c"]["close"].iloc[-1]
                        led.buy(sym, price, stop, target, st.trail_pct, amount, now, reason)
            last = max(d["c"].index[-1] for d in data.values())
            led.last_seen = str(last)
            self.save(led, day)

    def square_off(self, now=None):
        """Sell everything at the last completed candle and record the day's equity."""
        with self.lock:
            self._square_off(now or ist_now())

    def _square_off(self, now):
        if now.weekday() >= 5 or now < at(now, self.square_off_at):
            return
        day = now.date()
        key = f"intraday:closed:{day}"
        if self.store.get_state(key, False):
            return
        ledgers = {st.id: self.ledger(st.id) for st in self.strategies}
        self._close_stale(ledgers, day)
        cut = min(now, at(now, self.square_off_at))
        for led in ledgers.values():
            for sym in list(led.positions):
                try:
                    c = completed(self.feed.candles(sym, day), cut)
                except FeedError as exc:
                    self._warn_once(day, f"⚠️ Intraday square-off could not price {sym}: {exc}")
                    continue
                if c.empty:
                    continue
                led.check_exits(sym, c)
                if sym in led.positions:
                    led.sell(sym, c["close"].iloc[-1], cut, "3:20 PM square-off")
            self.save(led, day)
            if led.day == str(day):     # only on days the market was open and the bot was running
                self.store.record_equity(MODE, led.strategy_id, str(day), round(led.cash, 2), 0.0, round(led.cash, 2))
        self.store.set_state(key, True)

    def _close_stale(self, ledgers, day):
        """Positions left from an earlier day (bot was off at 3:20) are sold at that day's last candle."""
        for led in ledgers.values():
            if not led.positions or led.day is None or led.day == str(day):
                continue
            old = datetime.strptime(led.day, "%Y-%m-%d").date()
            cut = at(old, self.square_off_at)
            for sym in list(led.positions):
                try:
                    c = completed(self.feed.candles(sym, old), cut)
                except FeedError:
                    continue
                if c.empty:
                    continue
                led.check_exits(sym, c)
                if sym in led.positions:
                    led.sell(sym, c["close"].iloc[-1], cut, "late square-off (bot was off at 3:20 PM)")
            self.save(led, old)
            self.store.record_equity(MODE, led.strategy_id, led.day, round(led.cash, 2), 0.0, round(led.cash, 2))
