"""Minimal Telegram bot: end-of-day report plus /report, /status, /leaderboard, /kill, /resume.

Setup: create a bot with @BotFather, put TELEGRAM_BOT_TOKEN and your
TELEGRAM_CHAT_ID in .env. Only messages from that chat id are obeyed.
"""
import threading
import time

import requests

from kitealgo import metrics
from kitealgo.config import redact

API = "https://api.telegram.org/bot{token}/{method}"


class Telegram:
    def __init__(self, cfg, store):
        self.token = cfg["env"]["TELEGRAM_BOT_TOKEN"]
        self.chat_id = str(cfg["env"]["TELEGRAM_CHAT_ID"])
        self.store = store
        self.capital = cfg["capital_per_strategy"]
        self.enabled = bool(self.token and self.chat_id)
        self.offset = None
        self.executor = None          # set when the OpenAlgo executor is running

    def send(self, text):
        text = redact(text)
        if not self.enabled:
            print("[telegram disabled]", text)
            return
        try:
            requests.post(API.format(token=self.token, method="sendMessage"),
                          json={"chat_id": self.chat_id, "text": text[:4000], "parse_mode": "HTML"}, timeout=15)
        except requests.RequestException as exc:
            print("telegram send failed:", redact(exc))

    def _call(self, method, payload):
        if not self.enabled:
            print(f"[telegram disabled] {method}: {payload.get('text', '')}")
            return None
        try:
            r = requests.post(API.format(token=self.token, method=method), json=payload, timeout=15).json()
            return r.get("result")
        except requests.RequestException as exc:
            print("telegram call failed:", redact(exc))
            return None

    def send_approval(self, aid, text):
        """Message with Approve / Reject buttons. Returns the message id."""
        res = self._call("sendMessage", {"chat_id": self.chat_id, "text": text,
                                         "reply_markup": {"inline_keyboard": [[
                                             {"text": "✅ Approve", "callback_data": f"ap:{aid}:y"},
                                             {"text": "❌ Reject", "callback_data": f"ap:{aid}:n"}]]}})
        return (res or {}).get("message_id")

    def close_approval(self, msg_id, text):
        if msg_id:
            self._call("editMessageText", {"chat_id": self.chat_id, "message_id": int(msg_id), "text": text})
        else:
            self.send(text)

    def _handle_callback(self, cq):
        if str(cq.get("message", {}).get("chat", {}).get("id")) != self.chat_id:
            return
        data = cq.get("data", "")
        reply = "Unknown button"
        if data.startswith("ap:") and self.executor:
            _, aid, yn = data.split(":")
            reply = self.executor.decide(int(aid), yn == "y")
            msg = cq.get("message", {})
            self._call("editMessageText", {"chat_id": self.chat_id, "message_id": msg.get("message_id"),
                                           "text": f"{msg.get('text', '')}\n\n{reply}"})
        self._call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": reply[:190]})

    # ---------- message builders ----------
    def leaderboard_text(self, mode="paper"):
        from kitealgo.strategies import every_strategy
        bench = self.store.equity(mode, "S6")
        rows = []
        for cls in every_strategy():
            st = metrics.summarize(self.store.equity(mode, cls.id), self.store.trades(mode, cls.id), self.capital,
                                   bench if cls.id != "S6" else None)
            if st:
                rows.append((st["net_return_pct"], cls.id, cls.name, st))
        rows.sort(reverse=True)
        lines = [f"<b>Leaderboard ({mode})</b>"]
        for ret, sid, name, st in rows:
            lines.append(f"{sid} {name}: {ret:+.2f}% | DD {st['max_drawdown_pct']}% | {st['trades']} trades")
        return "\n".join(lines) if rows else "No data yet."

    def day_report(self, mode="paper"):
        from kitealgo.report import day_report
        return day_report(self.store, self.capital, mode)

    def daily_summary(self, mode, date):
        evs = [e for e in self.store.events(mode, 500) if e["ts"] == date and e["kind"] in ("BUY", "SELL", "pause", "news_block")]
        lines = [f"<b>Paper trading, {date}</b>", f"{len(evs)} actions today"]
        for e in evs[:25]:
            lines.append(f"{e['strategy']}: {e['message']}")
        lines.append("")
        lines.append(self.leaderboard_text(mode))
        return "\n".join(lines)

    # ---------- command polling ----------
    def _handle(self, text):
        cmd = text.strip().split()[0].lower()
        if cmd == "/status":
            kill = self.store.get_state("kill_switch", False)
            last = self.store.get_state("paper:last_date")
            return f"Bot {'STOPPED (kill switch on)' if kill else 'running'}. Last paper day: {last}"
        if cmd == "/leaderboard":
            return self.leaderboard_text("paper")
        if cmd == "/report":
            return self.day_report("paper")
        if cmd == "/pending":
            rows = self.store.approvals(status="pending")
            return "\n".join(f"#{a['id']} {a['side']} {a['qty']} {a['symbol']} ₹{a['value']:,.0f}" for a in rows) or "No pending approvals."
        if cmd == "/positions":
            rows = self.store.live_positions({"ordered", "open", "closing"})
            return "\n".join(f"{p['symbol']}: {p['qty']} @ ₹{p['entry_price']:,.2f} [{p['status']}] stop {p['sl']}" for p in rows) or "No live positions."
        if cmd == "/kill":
            self.store.set_state("kill_switch", True)
            return "Kill switch ON. No new processing until /resume."
        if cmd == "/resume":
            self.store.set_state("kill_switch", False)
            return "Kill switch OFF. Bot resumes at the next scheduled run."
        return "Commands: /report /leaderboard /status /positions /kill /resume"

    def poll_forever(self):
        while True:
            try:
                r = requests.get(API.format(token=self.token, method="getUpdates"),
                                 params={"timeout": 50, "offset": self.offset}, timeout=60).json()
                for upd in r.get("result", []):
                    self.offset = upd["update_id"] + 1
                    if upd.get("callback_query"):
                        self._handle_callback(upd["callback_query"])
                        continue
                    msg = upd.get("message") or {}
                    if str(msg.get("chat", {}).get("id")) == self.chat_id and msg.get("text"):
                        self.send(self._handle(msg["text"]))
            except Exception as exc:
                print("telegram poll error:", redact(exc))
                time.sleep(10)

    def start_polling(self):
        if self.enabled:
            threading.Thread(target=self.poll_forever, daemon=True).start()
