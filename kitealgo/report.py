"""Plain-language results for every strategy, shared by the Telegram day report and the simple dashboard."""
from datetime import datetime

from kitealgo import metrics
from kitealgo.strategies import every_strategy

BENCH = "S6"
MIN_TRADES = 30


def verdict(meta, stats, promotion):
    n = (stats or {}).get("trades", 0)
    if meta["id"] == BENCH:
        return "benchmark", "The bar to beat"
    if meta.get("needs_news") and not n:
        return "idle", "Idle: needs a news source"
    if not stats or n == 0:
        return "new", "No completed trades yet (nothing sold)"
    if n < 10:
        return "early", f"Too early to judge ({n}/{MIN_TRADES} trades)"
    if n < MIN_TRADES:
        return "forming", f"Early signs ({n}/{MIN_TRADES} trades)"
    if promotion and all(c["pass"] for c in promotion):
        return "ready", "Passes every check: candidate for real money"
    return "failing", "Enough trades, but fails a check"


def strategy_rows(store, capital, mode="paper"):
    bench_eq = store.equity(mode, BENCH)
    bench_stats = metrics.summarize(bench_eq, [], capital)
    all_dates = sorted({r["date"] for r in store.equity(mode)})
    report_day = all_dates[-1] if all_dates else None
    rows = []
    for cls in every_strategy():
        st = cls()
        meta = st.meta()
        eq = store.equity(mode, st.id)
        tr = store.trades(mode, st.id)
        stats = metrics.summarize(eq, tr, capital, bench_eq if st.id != BENCH else None) or {}
        promotion = metrics.promotion_checklist(stats, bench_stats) if st.id != BENCH and stats else []
        last = eq[-1] if eq else None
        equity = last["equity"] if last else capital
        today = None
        if last and last["date"] == report_day:
            prev = eq[-2]["equity"] if len(eq) > 1 else capital
            today = round(last["equity"] - prev, 2)
        day_trades = [t for t in tr if t["date"] == report_day]
        ledger = store.load_ledger(mode, st.id) or {}
        holdings = [{"symbol": p["symbol"], "qty": p["qty"],
                     "entry": p.get("entry_price", p.get("entry")), "stop": p.get("stop"),
                     "since": p.get("entry_date", p.get("entry_time"))}
                    for p in (ledger.get("positions") or {}).values()]
        key, label = verdict(meta, stats, promotion)
        rows.append({
            "id": st.id, "name": st.name, "family": meta["family"], "intraday": bool(getattr(st, "intraday", False)),
            "description": meta.get("description", ""), "rules": meta.get("rules", []),
            "equity": round(equity, 2), "pnl": round(equity - capital, 2),
            "return_pct": round((equity / capital - 1) * 100, 2),
            "today": today, "today_pct": None if today is None else round(today / capital * 100, 2),
            "trades": stats.get("trades", 0), "win_rate": stats.get("win_rate_pct"),
            "max_dd": stats.get("max_drawdown_pct"), "vs_nifty": stats.get("vs_nifty_pct"),
            "charges": stats.get("charges_paid", 0), "sharpe": stats.get("sharpe"),
            "profit_factor": stats.get("profit_factor"), "avg_hold_days": stats.get("avg_hold_days"),
            "buys_today": sum(1 for t in day_trades if t["side"] == "BUY"),
            "sells_today": sum(1 for t in day_trades if t["side"] == "SELL"),
            "holdings": holdings, "cash": round(ledger.get("cash", capital), 2),
            "verdict": key, "verdict_label": label, "progress": min(stats.get("trades", 0) / MIN_TRADES, 1.0),
            "promotion": promotion, "started": eq[0]["date"] if eq else None,
        })
    rows.sort(key=lambda r: (r["id"] == BENCH, -r["return_pct"]))
    return rows, report_day, all_dates


def _money(x):
    return f"{'+' if x >= 0 else '-'}₹{abs(x):,.0f}"


def day_report(store, capital, mode="paper"):
    rows, day, dates = strategy_rows(store, capital, mode)
    if not day:
        return "No results yet. The first day report comes after the first full trading day."
    nice = datetime.strptime(day, "%Y-%m-%d").strftime("%a %d %b")
    bench = next(r for r in rows if r["id"] == BENCH)
    ranked = [r for r in rows if r["id"] != BENCH and r["verdict"] != "idle"]
    lines = [f"<b>📊 Day report · {nice}</b>", f"Day {len(dates)} of the test · ₹{capital:,} per strategy"]
    if bench["today"] is not None:
        lines.append(f"Nifty 50: {bench['today_pct']:+.2f}% today, {bench['return_pct']:+.2f}% since start")
    if ranked:
        lead = ranked[0]
        lines.append(f"🏆 Leader: {lead['id']} {lead['name']} {lead['return_pct']:+.2f}% ({_money(lead['pnl'])})")
    beat = sum(1 for r in ranked if r["return_pct"] > bench["return_pct"])
    lines.append(f"{beat} of {len(ranked)} strategies are ahead of Nifty")

    def block(title, items):
        lines.append("")
        lines.append(f"<b>{title}</b>")
        for i, r in enumerate(items, 1):
            today = "no update today" if r["today"] is None else f"{_money(r['today'])} today"
            acts = []
            if r["buys_today"]:
                acts.append(f"{r['buys_today']} buy")
            if r["sells_today"]:
                acts.append(f"{r['sells_today']} sell")
            hold = f" · holds {len(r['holdings'])}" if r["holdings"] else ""
            lines.append(f"{i}. {r['id']} {r['name']}: {today} · {r['return_pct']:+.2f}% total"
                         f"{' · ' + ', '.join(acts) if acts else ''}{hold}")

    block("Swing (holds days to weeks)", [r for r in ranked if not r["intraday"]])
    block("Intraday (all sold by 3:20 PM)", [r for r in ranked if r["intraday"]])
    most = max((r["trades"] for r in ranked), default=0)
    lines.append("")
    if most < MIN_TRADES:
        lines.append(f"Too early to pick a winner: the busiest strategy has {most}/{MIN_TRADES} completed trades.")
    ready = [r for r in ranked if r["verdict"] == "ready"]
    if ready:
        lines.append("✅ Ready for real money: " + ", ".join(f"{r['id']} {r['name']}" for r in ready))
    lines.append("Dashboard: http://127.0.0.1:8000")
    return "\n".join(lines)
