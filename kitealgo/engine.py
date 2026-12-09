"""Runs all strategies over trading days, in backtest or live paper mode.

Each trading day, after the close:
  1. every ledger settles the day: yesterday's orders fill at today's prices,
     stops and targets are checked against today's high and low
  2. every strategy computes new signals from data up to today's close
  3. orders are queued for the next session, equity is recorded

Live paper mode runs exactly this once per day (after 15:45 IST) with fresh
data, so backtest and paper results are directly comparable.
"""
import math

import pandas as pd

from kitealgo.broker.paper import Ledger, PendingOrder
from kitealgo.charges import order_charges
from kitealgo.news import NeutralNews
from kitealgo.strategies import ALL_STRATEGIES
from kitealgo.strategies.base import is_rebalance_day, quality_pass, quality_score

WARMUP_DAYS = 252


class Engine:
    def __init__(self, cfg, store, md, mode="backtest", news=None, strategies=None):
        self.cfg, self.store, self.md, self.mode = cfg, store, md, mode
        self.news = news or NeutralNews()
        self.strategies = [cls() for cls in (strategies or ALL_STRATEGIES)]
        self.capital = cfg["capital_per_strategy"]
        self.ledgers = {}
        for st in self.strategies:
            saved = store.load_ledger(mode, st.id)
            self.ledgers[st.id] = Ledger.from_dict(saved, cfg) if saved else Ledger(st.id, self.capital, cfg)
        self.index_state = store.get_state(f"{mode}:index_units")
        self.prev_date = store.get_state(f"{mode}:last_date")

    # ---------- shared daily context ----------
    def build_context(self, date):
        bars, prev, fund, quality, score = {}, {}, {}, set(), {}
        for s, df in self.md.prices.items():
            if date not in df.index:
                continue
            i = df.index.get_loc(date)
            bars[s] = df.iloc[i]
            if i > 0:
                prev[s] = df.iloc[i - 1]
            f = self.md.fundamentals_at(s, date)
            if f:
                fund[s] = f
                score[s] = quality_score(f)
                if quality_pass(f):
                    quality.add(s)
        return {"bars": bars, "prev": prev, "fund": fund, "quality": quality, "score": score,
                "market_ok": self.md.market_ok(date), "mood": self.news.market_mood(date), "news": self.news}

    # ---------- sizing ----------
    def _allocate(self, ledger, picks, equity, st):
        """Score-weighted sizing, strongest pick at most 2x the weakest."""
        if not picks:
            return []
        slot = equity / st.max_positions
        scores = [p[1] for p in picks]
        lo, hi = min(scores), max(scores)
        weights = [1.0 if hi == lo else 1 + (s - lo) / (hi - lo) for s in scores]
        avg = sum(weights) / len(weights)
        cash = ledger.cash - sum(o.amount for o in ledger.pending if o.side == "BUY")
        out = []
        for (sym, sc, reason), w in zip(picks, weights):
            amount = min(slot * w / avg, cash)
            if amount <= 0:
                break
            cash -= amount
            out.append((sym, amount, reason))
        return out

    # ---------- per strategy ----------
    def _signals(self, st, ledger, date, ctx):
        md = self.md
        # discretionary exits
        for sym, reason in st.exits(md, date, ledger, ctx):
            ledger.queue(PendingOrder("SELL", sym, reason=reason))
        # time exits
        if st.max_hold_days:
            for pos in ledger.positions.values():
                held = (pd.Timestamp(date) - pd.Timestamp(pos.entry_date)).days
                bar = ctx["bars"].get(pos.symbol)
                if bar is not None and held >= st.max_hold_days and abs(bar["close"] / pos.entry_price - 1) * 100 <= st.time_exit_band:
                    ledger.queue(PendingOrder("SELL", pos.symbol, reason=f"time exit after {held} days"))

        blocked_market = (st.use_market_filter and not ctx["market_ok"]) or ctx["mood"] == "red"

        # rebalancing strategies
        if st.rebalance:
            if not is_rebalance_day(date, self.prev_date, st.rebalance):
                return
            target = st.target_portfolio(md, date, ctx) or []
            target_syms = {s for s, _ in target}
            for sym in list(ledger.positions):
                if sym not in target_syms:
                    ledger.queue(PendingOrder("SELL", sym, reason="rebalance: dropped from target"))
            if ledger.paused or blocked_market:
                return
            equity = ledger.equity(md, date)
            new = [(s, sc, "rebalance: added to target") for s, sc in target if s not in ledger.positions]
            freed = sum(ledger.positions[s].qty * ctx["bars"][s]["close"] for s in ledger.positions if s not in target_syms and s in ctx["bars"])
            per = equity / max(len(target), 1)
            cash = ledger.cash + freed
            for sym, sc, reason in new:
                amount = min(per, cash)
                if amount <= 0:
                    break
                cash -= amount
                close = ctx["bars"][sym]["close"]
                ledger.queue(PendingOrder("BUY", sym, amount=amount, limit=round(close * 1.01, 2), reason=reason, params=st.order_params()))
            return

        # entry strategies
        if ledger.paused or blocked_market:
            return
        open_slots = st.max_positions - len(ledger.positions) - sum(1 for o in ledger.pending if o.side == "BUY")
        sold_today = {o.symbol for o in ledger.pending if o.side == "SELL"}
        open_slots += len(sold_today)
        if open_slots <= 0:
            return
        candidates = []
        for sym, sc, reason in st.entries(md, date, ctx):
            if sym in ledger.positions:
                continue
            if st.avoid_results_days:
                d = md.days_to_results(sym, date)
                if d is not None and d <= st.avoid_results_days * 7 / 5:
                    continue
            block = self.news.company_block(sym, date)
            if block:
                ledger.event_log.append(("news_block", f"{sym}: {block}"))
                continue
            candidates.append((sym, sc, reason))
        candidates.sort(key=lambda x: -x[1])
        picks = candidates[:open_slots]
        equity = ledger.equity(md, date)
        for sym, amount, reason in self._allocate(ledger, picks, equity, st):
            close = ctx["bars"][sym]["close"]
            if amount < close:
                continue
            ledger.queue(PendingOrder("BUY", sym, amount=amount, limit=round(close * 1.01, 2), reason=reason, params=st.order_params()))

    def _index_equity(self, date):
        """S6: Nifty 50 buy and hold with one-time buy charges."""
        row = self.md.index_bar(date)
        if row is None:
            return None
        if self.index_state is None:
            charges = order_charges("BUY", self.capital, self.cfg)
            self.index_state = {"units": (self.capital - charges) / row["close"], "start": str(date)[:10]}
            self.store.set_state(f"{self.mode}:index_units", self.index_state)
        return self.index_state["units"] * row["close"]

    # ---------- main loop ----------
    def run_day(self, date):
        if self.store.get_state("kill_switch", False):
            return
        ctx = self.build_context(date)
        d = str(date)[:10]
        for st in self.strategies:
            ledger = self.ledgers[st.id]
            if getattr(st, "is_index", False):
                eq = self._index_equity(date)
                if eq is not None:
                    self.store.record_equity(self.mode, st.id, d, 0.0, eq, eq)
                continue
            ledger.process_day(self.md, date)
            self._signals(st, ledger, date, ctx)
            trades, events = ledger.flush()
            for t in trades:
                self.store.record_trade(self.mode, st.id, t)
                self.store.log(d, self.mode, st.id, t["side"], f"{t['side']} {t['qty']} {t['symbol']} @ {t['price']} ({t['reason']})")
            for kind, msg in events:
                self.store.log(d, self.mode, st.id, kind, msg)
            invested = ledger.invested_value(self.md, date)
            self.store.record_equity(self.mode, st.id, d, round(ledger.cash, 2), round(invested, 2), round(ledger.cash + invested, 2))
            self.store.save_ledger(self.mode, st.id, ledger.to_dict())
        self.prev_date = d
        self.store.set_state(f"{self.mode}:last_date", d)

    def run(self, start=None, end=None):
        days = self.md.trading_days()
        days = days[WARMUP_DAYS:] if start is None else [x for x in days if pd.Timestamp(x) >= pd.Timestamp(start)]
        if end is not None:
            days = [x for x in days if pd.Timestamp(x) <= pd.Timestamp(end)]
        for date in days:
            self.run_day(date)
        return len(days)
