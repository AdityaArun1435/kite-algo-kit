"""Synthetic market generator for tests and offline demos.

Produces realistic-looking daily prices (trend regimes, volatility, gaps,
volume spikes), quarterly fundamentals snapshots, sectors and results dates.
Nothing here is real market data.
"""
import numpy as np
import pandas as pd

from kitealgo.data.market import MarketData

SECTORS = ["Defence", "Power", "Capital Goods", "IT", "Pharma", "Banks", "FMCG", "Auto", "Metals", "Solar"]


def _regime_returns(rng, n_days, drift, vol, probs):
    regimes = rng.choice([-1.0, 0.3, 1.0], size=n_days // 60 + 1, p=list(probs))
    regime = np.repeat(regimes, 60)[:n_days]
    return rng.normal(drift * regime, vol, n_days)


def _ohlcv(rng, rets, start_price, vol):
    n_days = len(rets)
    gaps = rng.random(n_days) < 0.01
    rets = rets.copy()
    rets[gaps] += rng.normal(0, vol * 4, gaps.sum())
    close = start_price * np.exp(np.cumsum(rets))
    open_ = close * np.exp(rng.normal(0, vol / 3, n_days))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n_days)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n_days)))
    volume = rng.lognormal(12, 0.5, n_days)
    spikes = rng.random(n_days) < 0.03
    volume[spikes] *= rng.uniform(2, 5, spikes.sum())
    return open_, high, low, close, volume


def generate(n_symbols=60, n_days=750, seed=4, end=None):
    rng = np.random.default_rng(seed)
    end = pd.Timestamp(end or pd.Timestamp.today().normalize())
    dates = pd.bdate_range(end=end, periods=n_days)
    md = MarketData()

    market = _regime_returns(rng, n_days, 0.0007, 0.008, (0.15, 0.30, 0.55))
    o, h, l, c, v = _ohlcv(rng, market, 20000, 0.008)
    md.index = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=dates)

    quarter_ends = pd.date_range(dates[0], dates[-1], freq="QE")
    for i in range(n_symbols):
        sym = f"SYN{i:03d}"
        sector = SECTORS[i % len(SECTORS)]
        vol = rng.uniform(0.012, 0.022)
        rets = rng.uniform(0.7, 1.3) * market + _regime_returns(rng, n_days, rng.uniform(0.0002, 0.0008), vol, (0.25, 0.35, 0.40))
        o, h, l, c, v = _ohlcv(rng, rets, rng.uniform(100, 3000), vol)
        md.prices[sym] = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=dates)
        md.sectors[sym] = sector

        roe = rng.uniform(5, 30)
        promoter = rng.uniform(35, 75)
        snaps, res_dates = [], []
        for qe in quarter_ends:
            published = qe + pd.Timedelta(days=int(rng.integers(30, 50)))
            res_dates.append(published)
            roe = float(np.clip(roe + rng.normal(0, 1.5), 0, 45))
            promoter = float(np.clip(promoter + rng.normal(0, 0.8), 20, 80))
            profit_growth = float(rng.normal(18, 15))
            pe = float(rng.uniform(10, 70))
            snaps.append((published, {
                "roe": roe,
                "roce": roe + rng.normal(2, 2),
                "pe": pe,
                "profit_growth_3y": profit_growth,
                "profit_growth_yoy": float(rng.normal(15, 25)),
                "peg": pe / profit_growth if profit_growth > 1 else None,
                "promoter_holding": promoter,
                "promoter_change_3y": float(rng.normal(0, 2)),
                "pledge_pct": float(max(0, rng.normal(3, 6))),
                "debtor_days": float(rng.uniform(30, 150)),
                "debtor_days_change": float(rng.normal(0, 10)),
                "is_financial": sector == "Banks",
            }))
        md.fundamentals[sym] = snaps
        md.results_dates[sym] = res_dates

    for sector in SECTORS:
        members = [s for s, sec in md.sectors.items() if sec == sector]
        if not members:
            continue
        md.sector_index[sector] = pd.concat([md.prices[s]["close"] / md.prices[s]["close"].iloc[0] for s in members], axis=1).mean(axis=1)
    return md.prepare()
