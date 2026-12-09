"""Performance statistics for the Strategy Lab."""
import math

import numpy as np
import pandas as pd

RISK_FREE = 0.065          # annual, roughly Indian T-bill yield; used in Sharpe/Sortino
TRADING_DAYS = 252


def py(obj):
    """Convert numpy scalars inside dicts/lists to plain Python for JSON."""
    if isinstance(obj, dict):
        return {k: py(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [py(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj


def equity_frame(rows):
    if not rows:
        return pd.DataFrame(columns=["equity", "cash", "invested"])
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()[["equity", "cash", "invested"]]


def drawdown(equity):
    peak = equity.cummax()
    return equity / peak - 1


def round_trips(trades):
    """Pair buys with sells per symbol (FIFO) to get holding days."""
    open_buys, trips = {}, []
    for t in trades:
        if t["side"] == "BUY":
            open_buys.setdefault(t["symbol"], []).append(t)
        elif open_buys.get(t["symbol"]):
            b = open_buys[t["symbol"]].pop(0)
            trips.append(py({"symbol": t["symbol"], "entry_date": b["date"], "exit_date": t["date"],
                          "entry": b["price"], "exit": t["price"], "qty": t["qty"], "pnl": t["pnl"] or 0.0,
                          "return_pct": round(((t["price"] / b["price"]) - 1) * 100, 2),
                          "days": (pd.Timestamp(t["date"]) - pd.Timestamp(b["date"])).days,
                          "entry_reason": b["reason"], "exit_reason": t["reason"]}))
    return trips


def summarize(equity_rows, trades, capital, benchmark_rows=None):
    eq = equity_frame(equity_rows)
    if eq.empty:
        return {}
    e = eq["equity"]
    rets = e.pct_change().dropna()
    days = max((e.index[-1] - e.index[0]).days, 1)
    total = e.iloc[-1] / capital - 1
    cagr = (e.iloc[-1] / capital) ** (365 / days) - 1 if days >= 30 else None
    dd = drawdown(pd.concat([pd.Series([capital], index=[e.index[0] - pd.Timedelta(days=1)]), e]))
    vol = rets.std() * math.sqrt(TRADING_DAYS) if len(rets) > 2 else None
    excess = rets - RISK_FREE / TRADING_DAYS
    sharpe = excess.mean() / rets.std() * math.sqrt(TRADING_DAYS) if len(rets) > 2 and rets.std() > 0 else None
    downside = rets[rets < 0].std()
    sortino = excess.mean() / downside * math.sqrt(TRADING_DAYS) if downside and downside > 0 else None

    trips = round_trips(trades)
    pnls = [t["pnl"] for t in trips]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    profit_factor = sum(wins) / abs(sum(losses)) if losses and sum(losses) != 0 else (None if not wins else float("inf"))
    exposure = (eq["invested"] / eq["equity"]).mean() if (eq["equity"] > 0).all() else None

    bench_total = None
    if benchmark_rows:
        b = equity_frame(benchmark_rows)["equity"]
        b = b.loc[(b.index >= e.index[0]) & (b.index <= e.index[-1])]
        if len(b) > 1:
            bench_total = b.iloc[-1] / b.iloc[0] - 1

    return py({
        "equity": round(e.iloc[-1], 2),
        "net_return_pct": round(total * 100, 2),
        "cagr_pct": None if cagr is None else round(cagr * 100, 2),
        "max_drawdown_pct": round(dd.min() * 100, 2),
        "volatility_pct": None if vol is None else round(vol * 100, 2),
        "sharpe": None if sharpe is None else round(sharpe, 2),
        "sortino": None if sortino is None else round(sortino, 2),
        "trades": len(trips),
        "open_positions": sum(1 for t in trades if t["side"] == "BUY") - len(trips),
        "win_rate_pct": round(len(wins) / len(trips) * 100, 1) if trips else None,
        "profit_factor": None if profit_factor is None else (round(profit_factor, 2) if profit_factor != float("inf") else 99.0),
        "avg_win": round(np.mean(wins), 2) if wins else None,
        "avg_loss": round(np.mean(losses), 2) if losses else None,
        "avg_hold_days": round(np.mean([t["days"] for t in trips]), 1) if trips else None,
        "charges_paid": round(sum(t["charges"] for t in trades), 2),
        "exposure_pct": None if exposure is None else round(exposure * 100, 1),
        "vs_nifty_pct": None if bench_total is None else round((total - bench_total) * 100, 2),
        "days": days,
    })


def monthly_returns(equity_rows, capital):
    e = equity_frame(equity_rows)["equity"]
    if e.empty:
        return []
    month_end = e.resample("ME").last()
    prev = month_end.shift(1)
    prev.iloc[0] = capital
    r = (month_end / prev - 1) * 100
    return [{"month": d.strftime("%Y-%m"), "return_pct": round(v, 2)} for d, v in r.items() if not math.isnan(v)]


def correlation(equity_by_strategy):
    rets = {}
    for sid, rows in equity_by_strategy.items():
        e = equity_frame(rows)["equity"]
        if len(e) > 5:
            rets[sid] = e.pct_change()
    if len(rets) < 2:
        return {"ids": list(rets), "matrix": []}
    df = pd.DataFrame(rets).dropna(how="all")
    df = df.loc[:, df.std() > 0]
    corr = df.corr().round(2)
    return {"ids": list(corr.columns), "matrix": corr.fillna(0).values.tolist()}


def promotion_checklist(stats, bench_stats, min_trades=30, max_dd=15):
    """Promotion rule: when a strategy may be considered for real money. Live-paper consistency is checked by eye on the dashboard."""
    if not stats:
        return []
    beats_nifty = stats.get("vs_nifty_pct") is not None and stats["vs_nifty_pct"] > 0
    return py([
        {"check": f"{min_trades}+ completed trades", "pass": stats["trades"] >= min_trades, "value": stats["trades"]},
        {"check": "Beats Nifty 50 after charges", "pass": beats_nifty, "value": stats.get("vs_nifty_pct")},
        {"check": f"Max drawdown under {max_dd}%", "pass": stats["max_drawdown_pct"] > -max_dd, "value": stats["max_drawdown_pct"]},
        {"check": "Profit factor above 1.3", "pass": (stats.get("profit_factor") or 0) > 1.3, "value": stats.get("profit_factor")},
    ])
