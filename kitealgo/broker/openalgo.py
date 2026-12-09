"""OpenAlgo execution adapter (REST /api/v1).

Safety rules, enforced on every order:
  1. OpenAlgo must be in Analyze (sandbox) mode, unless config `live_trading: true`
     AND env ALGO_ALLOW_LIVE=yes are both set. Default: sandbox only.
  2. The bot never commits more than `live_capital_cap` (Rs 25,000) in total,
     tracked from its own tagged orders, whatever the account balance says.
  3. Only CNC (delivery) LIMIT orders; every order is tagged with strategy name
     "kitealgo-<id>" so the bot only ever touches its own positions.
  4. With Action Center in semi-auto, orders wait for approval in OpenAlgo.
"""
import os
import time

import requests


class OpenAlgoError(RuntimeError):
    pass


class OpenAlgoBroker:
    def __init__(self, cfg, store, strategy_id="S1"):
        oa = cfg.get("openalgo", {})
        self.host = os.environ.get("OPENALGO_HOST", oa.get("host", "http://127.0.0.1:5000")).rstrip("/")
        self.apikey = os.environ.get("OPENALGO_API_KEY", "")
        self.cap = float(cfg.get("live_capital_cap", 25000))
        self.allow_live = bool(oa.get("live_trading", False)) and os.environ.get("ALGO_ALLOW_LIVE") == "yes"
        self.strategy = f"kitealgo-{strategy_id}"
        self.store = store
        self.committed_fn = None        # set by LiveExecutor: rupees tied up in open/ordered positions
        if not self.apikey:
            raise OpenAlgoError("OPENALGO_API_KEY missing in .env")

    # ---------- low level ----------
    def _post(self, path, payload=None, timeout=20):
        body = {"apikey": self.apikey, **(payload or {})}
        try:
            r = requests.post(f"{self.host}/api/v1/{path}", json=body, timeout=timeout)
        except requests.RequestException as exc:
            raise OpenAlgoError(f"{path}: cannot reach OpenAlgo at {self.host} ({exc})") from exc
        try:
            data = r.json()
        except ValueError:
            raise OpenAlgoError(f"{path}: HTTP {r.status_code}, non-JSON reply")
        if r.status_code >= 400 or data.get("status") == "error":
            raise OpenAlgoError(f"{path}: HTTP {r.status_code} {data.get('message', data)}")
        return data

    # ---------- read ----------
    def ping(self):
        return self._post("ping")

    def analyzer_status(self):
        return self._post("analyzer").get("data", {})

    def is_sandbox(self):
        return bool(self.analyzer_status().get("analyze_mode"))

    def funds(self):
        return self._post("funds").get("data", {})

    def quote(self, symbol, exchange="NSE"):
        return self._post("quotes", {"symbol": symbol, "exchange": exchange}).get("data", {})

    def orderbook(self):
        return self._post("orderbook").get("data", {})

    def positions(self):
        return self._post("positionbook").get("data", [])

    def holdings(self):
        return self._post("holdings").get("data", {})

    def gtt_orderbook(self):
        return self._post("gttorderbook", {"status": "all"}).get("data", [])

    # ---------- safety ----------
    def _committed(self):
        """Rupees committed by this bot (executor positions if available, else running total)."""
        if self.committed_fn:
            return float(self.committed_fn())
        state = self.store.get_state(f"openalgo:{self.strategy}:committed", 0.0)
        return float(state or 0.0)

    def _check_mode(self):
        sandbox = self.is_sandbox()
        if not sandbox and not self.allow_live:
            raise OpenAlgoError("OpenAlgo is in LIVE mode but live trading is not enabled for the bot. Refusing to send the order.")
        return "analyze" if sandbox else "live"

    def _check_cap(self, value):
        committed = self._committed()
        if committed + value > self.cap + 0.01:
            raise OpenAlgoError(f"Capital cap: Rs {committed:,.0f} committed + Rs {value:,.0f} new > Rs {self.cap:,.0f} cap")

    # ---------- orders ----------
    def buy_limit(self, symbol, qty, price, exchange="NSE"):
        qty, price = int(qty), round(float(price), 2)
        if qty < 1 or price <= 0:
            raise OpenAlgoError("quantity and price must be positive")
        mode = self._check_mode()
        self._check_cap(qty * price)
        data = self._post("placeorder", {"strategy": self.strategy, "exchange": exchange, "symbol": symbol,
                                         "action": "BUY", "quantity": qty, "pricetype": "LIMIT",
                                         "product": "CNC", "price": price})
        self.store.set_state(f"openalgo:{self.strategy}:committed", self._committed() + qty * price)
        self.store.log(time.strftime("%Y-%m-%d"), "openalgo", self.strategy, "BUY",
                       f"[{mode}] BUY {qty} {symbol} @ {price} -> {data.get('orderid', data)}")
        return data

    def sell_limit(self, symbol, qty, price, exchange="NSE"):
        qty, price = int(qty), round(float(price), 2)
        mode = self._check_mode()
        data = self._post("placeorder", {"strategy": self.strategy, "exchange": exchange, "symbol": symbol,
                                         "action": "SELL", "quantity": qty, "pricetype": "LIMIT",
                                         "product": "CNC", "price": price})
        self.store.set_state(f"openalgo:{self.strategy}:committed", max(0.0, self._committed() - qty * price))
        self.store.log(time.strftime("%Y-%m-%d"), "openalgo", self.strategy, "SELL",
                       f"[{mode}] SELL {qty} {symbol} @ {price} -> {data.get('orderid', data)}")
        return data

    def cancel_order(self, orderid):
        return self._post("cancelorder", {"strategy": self.strategy, "orderid": str(orderid)})

    def order_status(self, orderid):
        return self._post("orderstatus", {"strategy": self.strategy, "orderid": str(orderid)}).get("data", {})

    def _gtt_payload(self, symbol, qty, sl_trigger, tg_trigger, exchange):
        sl_trigger, tg_trigger = round(float(sl_trigger), 2), round(float(tg_trigger), 2)
        return {"strategy": self.strategy, "trigger_type": "OCO", "exchange": exchange, "symbol": symbol,
                "action": "SELL", "product": "CNC", "quantity": int(qty), "pricetype": "LIMIT",
                "price": round(sl_trigger * 0.99, 2),
                "triggerprice_sl": sl_trigger, "stoploss": round(sl_trigger * 0.99, 2),
                "triggerprice_tg": tg_trigger, "target": tg_trigger}

    def oco_gtt(self, symbol, qty, sl_trigger, tg_trigger, exchange="NSE"):
        """One GTT with both legs: stop loss and profit target. Whichever triggers first sells; the other is cancelled."""
        mode = self._check_mode()
        data = self._post("placegttorder", self._gtt_payload(symbol, qty, sl_trigger, tg_trigger, exchange))
        self.store.log(time.strftime("%Y-%m-%d"), "openalgo", self.strategy, "GTT",
                       f"[{mode}] OCO {qty} {symbol} SL {sl_trigger:.2f} / TG {tg_trigger:.2f} -> {data.get('trigger_id', data)}")
        return data

    def modify_oco_gtt(self, trigger_id, symbol, qty, sl_trigger, tg_trigger, exchange="NSE"):
        self._check_mode()
        payload = self._gtt_payload(symbol, qty, sl_trigger, tg_trigger, exchange)
        payload["trigger_id"] = str(trigger_id)
        return self._post("modifygttorder", payload)

    def cancel_gtt(self, trigger_id):
        self._check_mode()
        return self._post("cancelgttorder", {"strategy": self.strategy, "trigger_id": str(trigger_id)})

    def stop_loss_gtt(self, symbol, qty, trigger, limit=None, exchange="NSE"):
        """GTT stop loss (SINGLE trigger) for a held CNC position. Lives on the broker/sandbox side."""
        mode = self._check_mode()
        trigger = round(float(trigger), 2)
        limit = round(float(limit if limit is not None else trigger * 0.99), 2)
        data = self._post("placegttorder", {"strategy": self.strategy, "trigger_type": "SINGLE", "exchange": exchange,
                                            "symbol": symbol, "action": "SELL", "product": "CNC",
                                            "quantity": int(qty), "pricetype": "LIMIT", "price": limit,
                                            "triggerprice_sl": trigger})
        self.store.log(time.strftime("%Y-%m-%d"), "openalgo", self.strategy, "GTT",
                       f"[{mode}] GTT SL {qty} {symbol} trigger {trigger} limit {limit} -> {data.get('data', data)}")
        return data
