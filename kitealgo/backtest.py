"""Backtest all 15 strategies.

  python -m kitealgo.backtest --synthetic          offline demo on simulated data
  python -m kitealgo.backtest                      real data (needs internet; run on PC/server)

Real-data note: Screener.in only shows today's fundamentals. Until enough dated
snapshots are collected, fundamental filters in a real backtest use today's
numbers for past dates (look-ahead bias). The dashboard shows a warning in
that case. Technical-only strategies (S7, S9, S10, S12) are unaffected.
"""
import argparse

import pandas as pd

from kitealgo.config import ROOT, load_config
from kitealgo.engine import WARMUP_DAYS, Engine
from kitealgo.store import Store

MODE = "backtest"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--synthetic", action="store_true")
    p.add_argument("--symbols", type=int, default=80, help="synthetic only")
    p.add_argument("--days", type=int, default=1000, help="synthetic only")
    args = p.parse_args()

    cfg = load_config()
    from kitealgo.strategies import load_plugins
    load_plugins(cfg)
    store = Store(cfg["data"]["db_path"])
    store.clear_mode(MODE)
    for key in ("index_units", "last_date"):
        store.set_state(f"{MODE}:{key}", None)

    if args.synthetic:
        from kitealgo.data.synthetic import generate
        md = generate(n_symbols=args.symbols, n_days=args.days)
        store.set_state(f"{MODE}:data_source", "SYNTHETIC (simulated prices, not real market data)")
        store.set_state(f"{MODE}:lookahead_warning", False)
    else:
        from kitealgo.data import live as live_data
        md = live_data.build_market(cfg, store)
        single_snapshot = all(len(v) <= 1 for v in md.fundamentals.values())
        if single_snapshot:
            for s, snaps in md.fundamentals.items():
                if snaps:
                    md.fundamentals[s] = [("1900-01-01", snaps[-1][1])]
        store.set_state(f"{MODE}:data_source", "real prices (yfinance) + Screener.in fundamentals")
        store.set_state(f"{MODE}:lookahead_warning", single_snapshot)

    days = md.trading_days()[WARMUP_DAYS:]
    oos = days[int(len(days) * 0.7)]
    store.set_state(f"{MODE}:oos_start", str(oos)[:10])
    n = Engine(cfg, store, md, mode=MODE).run()
    print(f"Backtested {n} trading days for 15 strategies. Out-of-sample starts {str(oos)[:10]}.")


if __name__ == "__main__":
    main()
