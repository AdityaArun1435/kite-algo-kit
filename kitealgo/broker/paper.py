"""Paper broker: one virtual ledger per strategy.

Fill rules (daily bars, conservative on purpose):
  - Buy orders are limit orders at signal close + 1%. Next session: fill at the
    open if the open is at or below the limit, otherwise at the limit if the
    day's low touches it, otherwise the order expires unfilled.
  - Stops: if the day's low reaches the stop, fill at the stop, or at the open
    if the stock gapped below it (the worse price).
  - Targets: if the day's high reaches the target, fill at the target, or at
    the open if it gapped above it.
  - Slippage is applied against us on every fill. Full Zerodha charges on
    every order. Quantities are whole shares.
"""
import math
from dataclasses import asdict, dataclass, field

from kitealgo.charges import order_charges


@dataclass
class Position:
    symbol: str
    qty: int
    entry_price: float
    entry_date: str
    stop_pct: float = None          # e.g. 10 for 10%
    trailing: bool = False
    target_pct: float = None
    max_hold_days: int = None
    highest: float = 0.0
    stop: float = None
    reason: str = ""
    cost: float = 0.0               # entry value + buy charges

    def update_stop(self, high_price):
        if self.stop_pct is None:
            return
        if self.trailing and high_price > self.highest:
            self.highest = high_price
        base = self.highest if self.trailing else self.entry_price
        self.stop = round(base * (1 - self.stop_pct / 100), 2)

    @property
    def target(self):
        return None if self.target_pct is None else self.entry_price * (1 + self.target_pct / 100)


@dataclass
class PendingOrder:
    side: str
    symbol: str
    amount: float = 0.0             # rupees to spend (buys)
    limit: float = None
    reason: str = ""
    params: dict = field(default_factory=dict)


class Ledger:
    def __init__(self, strategy_id, capital, cfg):
        self.strategy_id = strategy_id
        self.capital = capital
        self.cfg = cfg
        self.cash = float(capital)
        self.positions = {}
        self.pending = []
        self.peak_equity = float(capital)
        self.paused = False
        self.last_exit = {}             # symbol -> date of last exit
        self.trade_log = []             # new trades since last flush
        self.event_log = []

    # ---------- persistence ----------
    def to_dict(self):
        return {
            "strategy_id": self.strategy_id, "capital": self.capital, "cash": self.cash,
            "positions": {s: asdict(p) for s, p in self.positions.items()},
            "pending": [asdict(o) for o in self.pending],
            "peak_equity": self.peak_equity, "paused": self.paused, "last_exit": self.last_exit,
        }

    @classmethod
    def from_dict(cls, d, cfg):
        led = cls(d["strategy_id"], d["capital"], cfg)
        led.cash = d["cash"]
        led.positions = {s: Position(**p) for s, p in d["positions"].items()}
        led.pending = [PendingOrder(**o) for o in d["pending"]]
        led.peak_equity = d["peak_equity"]
        led.paused = d["paused"]
        led.last_exit = d.get("last_exit", {})
        return led

    # ---------- helpers ----------
    def _slip(self, price, side):
        s = self.cfg["slippage_pct"] / 100
        return price * (1 + s) if side == "BUY" else price * (1 - s)

    def invested_value(self, md, date):
        total = 0.0
        for p in self.positions.values():
            bar = md.bar(p.symbol, date)
            price = bar["close"] if bar is not None else p.entry_price
            total += p.qty * price
        return total

    def equity(self, md, date):
        return self.cash + self.invested_value(md, date)

    def _record(self, side, symbol, qty, price, date, charges, reason, pnl=None):
        self.trade_log.append({"side": side, "symbol": symbol, "qty": qty, "price": round(price, 2),
                               "date": str(date)[:10], "charges": charges, "reason": reason, "pnl": pnl})

    # ---------- order handling ----------
    def queue(self, order):
        if order.side == "BUY" and (order.symbol in self.positions or any(o.symbol == order.symbol and o.side == "BUY" for o in self.pending)):
            return   # duplicate-order guard
        if order.side == "SELL" and (order.symbol not in self.positions or any(o.symbol == order.symbol and o.side == "SELL" for o in self.pending)):
            return
        self.pending.append(order)

    def _sell(self, pos, price, date, reason):
        fill = round(self._slip(price, "SELL"), 2)
        value = pos.qty * fill
        charges = order_charges("SELL", value, self.cfg)
        self.cash += value - charges
        pnl = round(value - charges - pos.cost, 2)
        self._record("SELL", pos.symbol, pos.qty, fill, date, charges, reason, pnl)
        del self.positions[pos.symbol]
        self.last_exit[pos.symbol] = str(date)[:10]

    def _buy(self, order, price, date):
        fill = round(self._slip(price, "BUY"), 2)
        budget = min(order.amount, self.cash)
        qty = math.floor(budget / (fill * (1 + 0.0015)))      # leave room for charges
        if qty < 1:
            self.event_log.append(("skip", f"{order.symbol}: not enough cash for 1 share"))
            return
        value = qty * fill
        charges = order_charges("BUY", value, self.cfg)
        if value + charges > self.cash:
            qty -= 1
            if qty < 1:
                return
            value = qty * fill
            charges = order_charges("BUY", value, self.cfg)
        self.cash -= value + charges
        p = order.params
        pos = Position(symbol=order.symbol, qty=qty, entry_price=fill, entry_date=str(date)[:10],
                       stop_pct=p.get("stop_pct"), trailing=p.get("trailing", False),
                       target_pct=p.get("target_pct"), max_hold_days=p.get("max_hold_days"),
                       highest=fill, reason=order.reason, cost=value + charges)
        pos.update_stop(fill)
        self.positions[order.symbol] = pos
        self._record("BUY", order.symbol, qty, fill, date, charges, order.reason)

    def process_day(self, md, date):
        """Run one trading session on daily bars: pending orders, then stops and targets."""
        # 1. Pending orders fill at today's prices (they were created yesterday after close)
        sells = [o for o in self.pending if o.side == "SELL"]
        buys = [o for o in self.pending if o.side == "BUY"]
        self.pending = []
        for o in sells:
            pos = self.positions.get(o.symbol)
            bar = md.bar(o.symbol, date)
            if pos and bar is not None:
                self._sell(pos, bar["open"], date, o.reason)
        for o in buys:
            bar = md.bar(o.symbol, date)
            if bar is None:
                continue
            if o.limit is None or bar["open"] <= o.limit:
                self._buy(o, bar["open"], date)
            elif bar["low"] <= o.limit:
                self._buy(o, o.limit, date)
            else:
                self.event_log.append(("expired", f"{o.symbol}: limit {o.limit:.2f} not reached"))

        # 2. Stops and targets on open positions (stop checked first: conservative)
        for pos in list(self.positions.values()):
            bar = md.bar(pos.symbol, date)
            if bar is None:
                continue
            if pos.stop is not None and bar["low"] <= pos.stop:
                self._sell(pos, min(bar["open"], pos.stop), date, f"stop loss {pos.stop_pct}%{' trailing' if pos.trailing else ''}")
                continue
            if pos.target is not None and bar["high"] >= pos.target:
                self._sell(pos, max(bar["open"], pos.target), date, f"target +{pos.target_pct}%")
                continue
            pos.update_stop(bar["high"])

        # 3. Drawdown pause check
        eq = self.equity(md, date)
        self.peak_equity = max(self.peak_equity, eq)
        dd = (self.capital - eq) / self.capital * 100
        if dd >= self.cfg["drawdown_pause_pct"] and not self.paused:
            self.paused = True
            self.event_log.append(("pause", f"drawdown {dd:.1f}% from starting capital, new buys paused"))
        return eq

    def flush(self):
        trades, events = self.trade_log, self.event_log
        self.trade_log, self.event_log = [], []
        return trades, events
