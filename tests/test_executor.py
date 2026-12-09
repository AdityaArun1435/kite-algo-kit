from kitealgo.broker.openalgo import OpenAlgoError
from kitealgo.broker.paper import Ledger, PendingOrder
from kitealgo.config import load_config
from kitealgo.executor import LiveExecutor
from kitealgo.store import Store
from kitealgo.strategies.library import S01QualityPullback

CFG = load_config()
CFG["approval"]["auto_buy_limit"] = 5000  # tests exercise the approval path; live config may set it higher


class FakeTG:
    def __init__(self):
        self.sent, self.asked = [], []

    def send(self, t):
        self.sent.append(t)

    def send_approval(self, aid, t):
        self.asked.append((aid, t))
        return 100 + aid

    def close_approval(self, msg_id, t):
        self.sent.append(t)


class FakeBroker:
    def __init__(self):
        self.committed_fn = None
        self.orders, self.gtts, self.status = [], [], {}
        self.cap = 25000

    def buy_limit(self, symbol, qty, price):
        if self.committed_fn() + qty * price > self.cap:
            raise OpenAlgoError("Capital cap")
        oid = f"O{len(self.orders) + 1}"
        self.orders.append(("BUY", symbol, qty, price, oid))
        self.status[oid] = {"order_status": "open"}
        return {"orderid": oid}

    def sell_limit(self, symbol, qty, price):
        self.orders.append(("SELL", symbol, qty, price, None))
        return {"orderid": "S1"}

    def order_status(self, oid):
        return self.status[oid]

    def oco_gtt(self, symbol, qty, sl, tg):
        self.gtts.append((symbol, qty, sl, tg))
        return {"trigger_id": f"G{len(self.gtts)}"}

    def modify_oco_gtt(self, gid, symbol, qty, sl, tg):
        self.gtts.append(("MOD", gid, sl))

    def cancel_gtt(self, gid):
        pass

    def quote(self, s):
        return {"ltp": 110}

    def holdings(self):
        return {"holdings": [{"symbol": "AAA"}]}

    def positions(self):
        return []

    def cancel_order(self, oid):
        pass


def setup(tmp_path):
    store = Store(str(tmp_path / "e.db"))
    tg, br = FakeTG(), FakeBroker()
    ex = LiveExecutor(CFG, store, br, tg, S01QualityPullback())
    return store, tg, br, ex


def ledger_with(*orders):
    led = Ledger("S1", 25000, CFG)
    led.pending = list(orders)
    return led


def test_small_buy_auto_big_buy_asks(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    led = ledger_with(PendingOrder("BUY", "AAA", amount=4000, limit=100, reason="pullback"),
                      PendingOrder("BUY", "BBB", amount=8000, limit=200, reason="pullback"))
    ex.plan("2026-12-07", led)
    a = {x["symbol"]: x for x in store.approvals()}
    assert a["AAA"]["status"] == "approved" and a["AAA"]["qty"] == 40
    assert a["BBB"]["status"] == "pending" and a["BBB"]["value"] == 8000
    assert len(tg.asked) == 1 and "BBB" in tg.asked[0][1]


def test_rejected_never_placed_and_approved_placed(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    ex.plan("2026-12-07", ledger_with(PendingOrder("BUY", "BBB", amount=8000, limit=200),
                                      PendingOrder("BUY", "CCC", amount=8000, limit=100)))
    ids = {x["symbol"]: x["id"] for x in store.approvals()}
    ex.decide(ids["BBB"], False)
    ex.decide(ids["CCC"], True)
    ex.execute()
    assert [o[1] for o in br.orders] == ["CCC"]


def test_fill_gets_oco_stop_and_target(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    ex.plan("2026-12-07", ledger_with(PendingOrder("BUY", "AAA", amount=4000, limit=100)))
    ex.execute()
    br.status["O1"] = {"order_status": "complete", "average_price": 100}
    ex.monitor()
    sym, qty, sl, tgt = br.gtts[0]
    assert (sym, qty, sl, tgt) == ("AAA", 40, 90.0, 120.0)       # 10% stop, +20% target
    assert store.live_positions({"open"})[0]["gtt_id"] == "G1"


def test_cap_respected_across_plans(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    ex.plan("2026-12-07", ledger_with(*[PendingOrder("BUY", s, amount=9000, limit=100) for s in ("A1", "A2", "A3", "A4")]))
    assert sum(a["value"] for a in store.approvals()) <= 25000


def test_trailing_raises_never_lowers(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    store.upsert_live_position("AAA", strategy="S1", qty=10, entry_price=100, status="open", gtt_id="G1", sl=90, tg=120, highest=100)

    class MD:
        def __init__(self, high):
            self.high = high

        def bar(self, s, d):
            return {"high": self.high}

    ex.trail(MD(110), "d1")
    assert store.live_positions({"open"})[0]["sl"] == 99.0
    ex.trail(MD(105), "d2")
    assert store.live_positions({"open"})[0]["sl"] == 99.0


def test_unanswered_expire(tmp_path):
    store, tg, br, ex = setup(tmp_path)
    ex.plan("2026-12-07", ledger_with(PendingOrder("BUY", "BBB", amount=8000, limit=200)))
    ex.expire()
    ex.execute()
    assert store.approvals()[0]["status"] == "expired" and br.orders == []
