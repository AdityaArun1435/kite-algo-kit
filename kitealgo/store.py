"""SQLite storage for fundamentals, ledgers, trades, equity history and bot state."""
import json
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS fundamentals (symbol TEXT, as_of TEXT, data TEXT, PRIMARY KEY (symbol, as_of));
CREATE TABLE IF NOT EXISTS results_dates (symbol TEXT, date TEXT, PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, mode TEXT, strategy TEXT, symbol TEXT, side TEXT,
    qty INTEGER, price REAL, date TEXT, charges REAL, reason TEXT, pnl REAL);
CREATE TABLE IF NOT EXISTS equity (mode TEXT, strategy TEXT, date TEXT, cash REAL, invested REAL, equity REAL,
    PRIMARY KEY (mode, strategy, date));
CREATE TABLE IF NOT EXISTS ledgers (mode TEXT, strategy TEXT, data TEXT, PRIMARY KEY (mode, strategy));
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, mode TEXT, strategy TEXT, kind TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, strategy TEXT, side TEXT, symbol TEXT, qty INTEGER,
    price REAL, value REAL, reason TEXT, status TEXT, decided TEXT, msg_id TEXT, executed INTEGER DEFAULT 0, note TEXT);
CREATE TABLE IF NOT EXISTS live_positions (
    symbol TEXT PRIMARY KEY, strategy TEXT, qty INTEGER, entry_price REAL, entry_orderid TEXT, status TEXT,
    gtt_id TEXT, sl REAL, tg REAL, highest REAL, opened TEXT, closed TEXT, note TEXT);
"""


class Store:
    def __init__(self, path):
        self.path = path
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # fundamentals
    def has_fundamentals(self, symbol, as_of):
        with self.conn() as c:
            return c.execute("SELECT 1 FROM fundamentals WHERE symbol=? AND as_of=?", (symbol, as_of)).fetchone() is not None

    def save_fundamentals(self, symbol, as_of, data):
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO fundamentals VALUES (?,?,?)", (symbol, as_of, json.dumps(data)))

    def fundamentals_history(self, symbol):
        with self.conn() as c:
            rows = c.execute("SELECT as_of, data FROM fundamentals WHERE symbol=? ORDER BY as_of", (symbol,)).fetchall()
        return [(r["as_of"], json.loads(r["data"])) for r in rows]

    def results_dates(self, symbol):
        with self.conn() as c:
            return [r["date"] for r in c.execute("SELECT date FROM results_dates WHERE symbol=? ORDER BY date", (symbol,))]

    def save_results_date(self, symbol, d):
        with self.conn() as c:
            c.execute("INSERT OR IGNORE INTO results_dates VALUES (?,?)", (symbol, d))

    # ledgers and history
    def save_ledger(self, mode, strategy, data):
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO ledgers VALUES (?,?,?)", (mode, strategy, json.dumps(data)))

    def load_ledger(self, mode, strategy):
        with self.conn() as c:
            row = c.execute("SELECT data FROM ledgers WHERE mode=? AND strategy=?", (mode, strategy)).fetchone()
        return json.loads(row["data"]) if row else None

    def record_trade(self, mode, strategy, t):
        with self.conn() as c:
            c.execute("INSERT INTO trades (mode,strategy,symbol,side,qty,price,date,charges,reason,pnl) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (mode, strategy, t["symbol"], t["side"], t["qty"], t["price"], t["date"], t["charges"], t["reason"], t.get("pnl")))

    def record_equity(self, mode, strategy, d, cash, invested, equity):
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO equity VALUES (?,?,?,?,?,?)", (mode, strategy, d, cash, invested, equity))

    def log(self, ts, mode, strategy, kind, message):
        with self.conn() as c:
            c.execute("INSERT INTO events (ts,mode,strategy,kind,message) VALUES (?,?,?,?,?)", (ts, mode, strategy, kind, message))

    def clear_mode(self, mode):
        with self.conn() as c:
            for table in ("trades", "equity", "ledgers", "events"):
                c.execute(f"DELETE FROM {table} WHERE mode=?", (mode,))

    def trades(self, mode, strategy=None):
        q, args = "SELECT * FROM trades WHERE mode=?", [mode]
        if strategy:
            q += " AND strategy=?"
            args.append(strategy)
        with self.conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY date, id", args)]

    def equity(self, mode, strategy=None):
        q, args = "SELECT * FROM equity WHERE mode=?", [mode]
        if strategy:
            q += " AND strategy=?"
            args.append(strategy)
        with self.conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY date", args)]

    def events(self, mode, limit=200):
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM events WHERE mode=? ORDER BY id DESC LIMIT ?", (mode, limit))]

    # approvals and live positions (OpenAlgo executor)
    def add_approval(self, **a):
        cols = ",".join(a)
        with self.conn() as c:
            cur = c.execute(f"INSERT INTO approvals ({cols}) VALUES ({','.join('?' * len(a))})", tuple(a.values()))
            return cur.lastrowid

    def update_approval(self, aid, **fields):
        sets = ",".join(f"{k}=?" for k in fields)
        with self.conn() as c:
            c.execute(f"UPDATE approvals SET {sets} WHERE id=?", (*fields.values(), aid))

    def approvals(self, status=None, executed=None):
        q, args = "SELECT * FROM approvals WHERE 1=1", []
        if status:
            q += " AND status=?"
            args.append(status)
        if executed is not None:
            q += " AND executed=?"
            args.append(int(executed))
        with self.conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY id", args)]

    def approval(self, aid):
        with self.conn() as c:
            r = c.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def upsert_live_position(self, symbol, **fields):
        with self.conn() as c:
            exists = c.execute("SELECT 1 FROM live_positions WHERE symbol=?", (symbol,)).fetchone()
            if exists:
                sets = ",".join(f"{k}=?" for k in fields)
                c.execute(f"UPDATE live_positions SET {sets} WHERE symbol=?", (*fields.values(), symbol))
            else:
                cols = ["symbol", *fields]
                c.execute(f"INSERT INTO live_positions ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", (symbol, *fields.values()))

    def live_positions(self, statuses=None):
        with self.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM live_positions ORDER BY opened")]
        return [r for r in rows if statuses is None or r["status"] in statuses]

    # state (kill switch etc.)
    def get_state(self, key, default=None):
        with self.conn() as c:
            row = c.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_state(self, key, value):
        with self.conn() as c:
            c.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))
