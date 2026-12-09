"""Live executor: mirrors the promoted strategy's signals to OpenAlgo.

Flow (all times IST, weekdays):
  15:45  plan()     - after the paper engine settles, read the promoted strategy's
                      orders for the next session. Buys up to the auto limit
                      (Rs 5,000) are approved automatically; bigger buys and all
                      discretionary sells (filter failed, time exit) are sent to
                      Telegram with Approve / Reject buttons.
         trail()    - raise the stop of open positions (trailing stop) by
                      modifying their OCO GTT.
  09:30  execute()  - place every approved order as a CNC LIMIT order.
                      Unanswered requests expire at 10:00.
  every 10 min monitor() - when a buy fills, immediately place ONE OCO GTT:
                      stop loss leg + profit target leg. No approval needed;
                      it lives on the broker side so it triggers even if this
                      bot is offline. Detects GTT exits and closes positions.
  15:35  end_of_day() - cancel buy orders that never filled.
"""
import math
from datetime import datetime, timedelta, timezone

from kitealgo.broker.openalgo import OpenAlgoError

DONE = {"complete", "completed", "filled"}
DEAD = {"rejected", "cancelled", "canceled"}


def now_ist():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).replace(tzinfo=None)


class LiveExecutor:
    def __init__(self, cfg, store, broker, telegram, strategy):
        self.cfg, self.store, self.broker, self.tg = cfg, store, broker, telegram
        self.st = strategy                       # strategy instance (for stop/target/trailing params)
        self.auto_limit = float(cfg["approval"]["auto_buy_limit"])
        self.cap = float(cfg["live_capital_cap"])
        broker.committed_fn = self.committed

    # ---------- helpers ----------
    def committed(self):
        return sum(p["qty"] * p["entry_price"] for p in self.store.live_positions({"ordered", "open"}))

    def _say(self, text):
        self.tg.send(text)

    def _ask(self, aid, text):
        msg_id = self.tg.send_approval(aid, text)
        if msg_id:
            self.store.update_approval(aid, msg_id=str(msg_id))

    # ---------- after close ----------
    def plan(self, date, ledger):
        """Turn the promoted strategy's queued paper orders into live requests."""
        d = str(date)[:10]
        held = {p["symbol"] for p in self.store.live_positions({"ordered", "open"})}
        already = {(a["symbol"], a["side"]) for a in self.store.approvals(executed=False) if a["status"] in ("pending", "approved")}
        free = self.cap - self.committed() - sum(a["value"] for a in self.store.approvals(executed=False)
                                                 if a["side"] == "BUY" and a["status"] in ("pending", "approved"))
        for o in ledger.pending:
            if (o.symbol, o.side) in already:
                continue
            if o.side == "BUY":
                if o.symbol in held or not o.limit:
                    continue
                qty = math.floor(min(o.amount, free) / o.limit)
                if qty < 1:
                    continue
                value = round(qty * o.limit, 2)
                free -= value
                auto = value <= self.auto_limit
                aid = self.store.add_approval(created=d, strategy=self.st.id, side="BUY", symbol=o.symbol, qty=qty,
                                              price=o.limit, value=value, reason=o.reason,
                                              status="approved" if auto else "pending",
                                              decided=d if auto else None, note="auto (under limit)" if auto else None)
                f = self._fundamentals_line(o.symbol)
                if auto:
                    self._say(f"🟢 Auto-approved: BUY {qty} {o.symbol} @ ₹{o.limit:,.2f} (₹{value:,.0f})\n{o.reason}{f}\nPlaced at 9:30 AM.")
                else:
                    self._ask(aid, f"🔔 Approve BUY?\n{qty} {o.symbol} @ ₹{o.limit:,.2f} = ₹{value:,.0f}\n"
                                   f"Strategy {self.st.id}: {o.reason}{f}\n"
                                   f"Stop {self.st.stop_pct}%{' trailing' if self.st.trailing else ''}"
                                   f"{f', target +{self.st.target_pct}%' if self.st.target_pct else ''} set automatically after fill.\n"
                                   f"Expires 10:00 AM.")
            elif o.side == "SELL" and o.symbol in held:
                pos = next(p for p in self.store.live_positions({"open"}) if p["symbol"] == o.symbol) if any(
                    p["symbol"] == o.symbol for p in self.store.live_positions({"open"})) else None
                if not pos:
                    continue
                aid = self.store.add_approval(created=d, strategy=self.st.id, side="SELL", symbol=o.symbol, qty=pos["qty"],
                                              price=0, value=0, reason=o.reason, status="pending")
                self._ask(aid, f"🔔 Approve SELL?\n{pos['qty']} {o.symbol} (bought @ ₹{pos['entry_price']:,.2f})\n"
                               f"Reason: {o.reason}\nExpires 10:00 AM. Stop loss stays active either way.")

    def _fundamentals_line(self, symbol):
        hist = self.store.fundamentals_history(symbol)
        if not hist:
            return ""
        f = hist[-1][1]
        parts = [f"ROE {f.get('roe')}%", f"ROCE {f.get('roce')}%"]
        if f.get("pe"):
            parts.append(f"P/E {f['pe']}")
        return "\n" + " · ".join(parts)

    def trail(self, md, date):
        """Raise trailing stops after the close (never lowers them)."""
        if not self.st.trailing or not self.st.stop_pct:
            return
        for p in self.store.live_positions({"open"}):
            bar = md.bar(p["symbol"], date)
            if bar is None or not p["gtt_id"]:
                continue
            highest = max(p["highest"] or p["entry_price"], float(bar["high"]))
            new_sl = round(highest * (1 - self.st.stop_pct / 100), 2)
            if new_sl > (p["sl"] or 0) + 0.05:
                try:
                    self.broker.modify_oco_gtt(p["gtt_id"], p["symbol"], p["qty"], new_sl, p["tg"])
                    self.store.upsert_live_position(p["symbol"], sl=new_sl, highest=highest)
                    self._say(f"⬆️ Trailing stop raised: {p['symbol']} stop ₹{p['sl']:,.2f} → ₹{new_sl:,.2f}")
                except OpenAlgoError as exc:
                    self._say(f"⚠️ Could not raise stop for {p['symbol']}: {exc}")
            else:
                self.store.upsert_live_position(p["symbol"], highest=highest)

    # ---------- market hours ----------
    def execute(self):
        """09:30: place approved orders."""
        for a in self.store.approvals(status="approved", executed=False):
            try:
                if a["side"] == "BUY":
                    res = self.broker.buy_limit(a["symbol"], a["qty"], a["price"])
                    oid = res.get("orderid") or res.get("pending_order_id")
                    self.store.upsert_live_position(a["symbol"], strategy=a["strategy"], qty=a["qty"], entry_price=a["price"],
                                                    entry_orderid=str(oid), status="ordered", opened=now_ist().isoformat(timespec="minutes"))
                    self._say(f"📤 Order placed: BUY {a['qty']} {a['symbol']} @ ₹{a['price']:,.2f}")
                else:
                    self._exit(a["symbol"], a["reason"])
                self.store.update_approval(a["id"], executed=1)
            except OpenAlgoError as exc:
                self.store.update_approval(a["id"], executed=1, note=f"failed: {exc}")
                self._say(f"❌ {a['side']} {a['symbol']} failed: {exc}")

    def expire(self):
        """10:00: unanswered requests expire."""
        for a in self.store.approvals(status="pending"):
            self.store.update_approval(a["id"], status="expired", decided=now_ist().isoformat(timespec="minutes"))
            self.tg.close_approval(a.get("msg_id"), f"⌛ Expired: {a['side']} {a['qty']} {a['symbol']} (no answer by 10:00)")

    def _exit(self, symbol, reason):
        pos = next((p for p in self.store.live_positions({"open"}) if p["symbol"] == symbol), None)
        if not pos:
            return
        if pos["gtt_id"]:
            try:
                self.broker.cancel_gtt(pos["gtt_id"])
            except OpenAlgoError:
                pass
        ltp = float(self.broker.quote(symbol).get("ltp") or pos["entry_price"])
        self.broker.sell_limit(symbol, pos["qty"], round(ltp * 0.995, 2))
        self.store.upsert_live_position(symbol, status="closing", note=reason)
        self._say(f"📤 Sell placed: {pos['qty']} {symbol} near ₹{ltp:,.2f} ({reason})")

    def monitor(self):
        """Every few minutes: protect fills with an OCO GTT, notice exits."""
        for p in self.store.live_positions({"ordered"}):
            try:
                st = self.broker.order_status(p["entry_orderid"])
            except OpenAlgoError:
                continue
            status = str(st.get("order_status", "")).lower()
            if status in DONE:
                fill = float(st.get("average_price") or st.get("price") or p["entry_price"])
                sl = round(fill * (1 - self.st.stop_pct / 100), 2)
                tg = round(fill * (1 + (self.st.target_pct or 100) / 100), 2)   # no target -> far away
                try:
                    res = self.broker.oco_gtt(p["symbol"], p["qty"], sl, tg)
                    self.store.upsert_live_position(p["symbol"], status="open", entry_price=fill, sl=sl, tg=tg,
                                                    highest=fill, gtt_id=str(res.get("trigger_id") or res.get("pending_order_id")))
                    self._say(f"✅ Filled: {p['qty']} {p['symbol']} @ ₹{fill:,.2f}\n🛡️ Stop ₹{sl:,.2f} · 🎯 Target ₹{tg:,.2f} (GTT on broker side)")
                except OpenAlgoError as exc:
                    self.store.upsert_live_position(p["symbol"], status="open", entry_price=fill, highest=fill, note=f"GTT failed: {exc}")
                    self._say(f"🚨 {p['symbol']} filled but STOP LOSS FAILED: {exc}\nSet it manually in Kite now.")
            elif status in DEAD:
                self.store.upsert_live_position(p["symbol"], status="closed", closed=now_ist().isoformat(timespec="minutes"), note=status)
                self._say(f"ℹ️ BUY {p['symbol']} {status}: {st.get('rejection_reason', '')}")
        # GTT exits: position gone from broker holdings/positions
        open_now = self.store.live_positions({"open", "closing"})
        if open_now:
            try:
                held = {h.get("symbol"): h for h in (self.broker.holdings().get("holdings") or [])}
                pos = {x.get("symbol"): x for x in (self.broker.positions() or []) if float(x.get("quantity") or 0) > 0}
            except OpenAlgoError:
                return
            for p in open_now:
                if p["symbol"] not in held and p["symbol"] not in pos:
                    self.store.upsert_live_position(p["symbol"], status="closed", closed=now_ist().isoformat(timespec="minutes"))
                    self._say(f"🏁 Position closed: {p['symbol']} ({p.get('note') or 'stop/target hit'})")

    def end_of_day(self):
        """15:35: cancel buys that never filled."""
        for p in self.store.live_positions({"ordered"}):
            try:
                self.broker.cancel_order(p["entry_orderid"])
            except OpenAlgoError:
                pass
            self.store.upsert_live_position(p["symbol"], status="closed", closed=now_ist().isoformat(timespec="minutes"), note="unfilled, cancelled")
            self._say(f"ℹ️ Unfilled buy cancelled: {p['symbol']}")

    def resend_pending(self):
        """On startup: send approval buttons for requests that never reached Telegram."""
        for a in self.store.approvals(status="pending"):
            if not a.get("msg_id"):
                self._ask(a["id"], f"🔔 Approve {a['side']}?\n{a['qty']} {a['symbol']} @ ₹{a['price']:,.2f} = ₹{a['value']:,.0f}\n"
                                   f"Strategy {a['strategy']}: {a['reason']}{self._fundamentals_line(a['symbol'])}\nExpires 10:00 AM.")

    # ---------- approvals from Telegram ----------
    def decide(self, aid, yes):
        a = self.store.approval(aid)
        if not a or a["status"] != "pending":
            return f"Request {aid} is already {a['status'] if a else 'gone'}."
        status = "approved" if yes else "rejected"
        self.store.update_approval(aid, status=status, decided=now_ist().isoformat(timespec="minutes"))
        when = "placed at 9:30 AM" if now_ist().hour < 9 or now_ist().hour >= 16 else "placing now"
        if yes and 9 <= now_ist().hour < 15:
            self.execute()
        return f"{'✅ Approved' if yes else '❌ Rejected'}: {a['side']} {a['qty']} {a['symbol']}" + (f" ({when})" if yes else "")
