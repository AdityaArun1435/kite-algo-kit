"""Real market data: Nifty 500 list, daily prices (yfinance), Screener.in fundamentals.

Network note: these calls need internet access to nseindia.com, finance.yahoo.com
and screener.in. Run them on your PC or the Lightsail server.
"""
import io
import json
import re
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

from kitealgo.data.market import MarketData

HEADERS = {"User-Agent": "Mozilla/5.0 (kite-algo-kit research bot)"}
NIFTY500_URL = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
SCREENER_URL = "https://www.screener.in/company/{symbol}/consolidated/"
FINANCIAL_SECTORS = {"Financial Services"}


def load_universe(cache_dir):
    """Nifty 500 symbols and NSE industry, cached to disk."""
    path = Path(cache_dir) / "nifty500.csv"
    try:
        r = requests.get(NIFTY500_URL, headers=HEADERS, timeout=20)
        r.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    except Exception:
        if not path.exists():
            raise
    df = pd.read_csv(path)
    return dict(zip(df["Symbol"], df["Industry"]))


def load_prices(symbols, cache_dir, period="2y"):
    """Daily OHLCV for NSE symbols plus Nifty 50, using yfinance."""
    import yfinance as yf

    tickers = [f"{s}.NS" for s in symbols] + ["^NSEI"]
    raw = yf.download(tickers, period=period, interval="1d", group_by="ticker", auto_adjust=True, progress=False, threads=True)
    out, index = {}, None
    for t in tickers:
        if t not in raw.columns.get_level_values(0):
            continue
        df = raw[t].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
        if df.empty:
            continue
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        if t == "^NSEI":
            index = df
        else:
            out[t[:-3]] = df
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    return out, index


def _num(text):
    text = (text or "").replace(",", "").replace("%", "").replace("₹", "").strip()
    m = re.search(r"-?\d+(\.\d+)?", text)
    return float(m.group()) if m else None


def scrape_screener(symbol):
    """Fundamentals for one company from its Screener.in consolidated page.

    Falls back to the standalone page when consolidated data is missing.
    Returns a dict, or None if the page can't be parsed.
    """
    for url in (SCREENER_URL.format(symbol=symbol), SCREENER_URL.format(symbol=symbol).replace("consolidated/", "")):
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200:
                continue
        except requests.RequestException:
            continue
        soup = BeautifulSoup(r.text, "lxml")
        ratios = {}
        for li in soup.select("#top-ratios li"):
            name = li.select_one(".name")
            value = li.select_one(".number")
            if name and value:
                ratios[name.get_text(strip=True)] = _num(value.get_text())
        if not ratios:
            continue

        result = {
            "roe": ratios.get("ROE"),
            "roce": ratios.get("ROCE"),
            "pe": ratios.get("Stock P/E"),
        }

        # Compounded profit growth tables
        for table in soup.select("table.ranges-table"):
            header = table.get_text(" ", strip=True)
            rows = {tr.select("td")[0].get_text(strip=True): _num(tr.select("td")[1].get_text()) for tr in table.select("tr") if len(tr.select("td")) == 2}
            if "Compounded Profit Growth" in header:
                result["profit_growth_3y"] = rows.get("3 Years:")
                result["profit_growth_yoy"] = rows.get("TTM:")

        g = result.get("profit_growth_3y")
        result["peg"] = result["pe"] / g if result.get("pe") and g and g > 1 else None

        # Promoter holding: last value and change over ~12 quarters
        share = soup.select_one("#shareholding table")
        if share:
            for tr in share.select("tr"):
                cells = [td.get_text(strip=True) for td in tr.select("td")]
                if cells and cells[0].startswith("Promoters"):
                    values = [_num(x) for x in cells[1:] if _num(x) is not None]
                    if values:
                        result["promoter_holding"] = values[-1]
                        result["promoter_change_3y"] = values[-1] - values[max(0, len(values) - 13)]

        # Debtor days trend from the ratios table
        ratio_table = soup.select_one("#ratios table")
        if ratio_table:
            for tr in ratio_table.select("tr"):
                cells = [td.get_text(strip=True) for td in tr.select("td")]
                if cells and cells[0].startswith("Debtor Days"):
                    values = [_num(x) for x in cells[1:] if _num(x) is not None]
                    if len(values) >= 2:
                        result["debtor_days"] = values[-1]
                        result["debtor_days_change"] = values[-1] - values[-2]

        text = soup.get_text(" ", strip=True)
        m = re.search(r"Pledged percentage\s*([\d.]+)", text)
        result["pledge_pct"] = float(m.group(1)) if m else 0.0
        return result
    return None


def load_fundamentals(symbols, store, today=None, pause=1.5):
    """Scrape each symbol and save a dated snapshot (point-in-time by construction)."""
    today = today or date.today().isoformat()
    ok = fail = 0
    for i, s in enumerate(symbols, 1):
        if store.has_fundamentals(s, today):
            continue
        data = scrape_screener(s)
        if data:
            store.save_fundamentals(s, today, data)
            ok += 1
        else:
            fail += 1
        if i % 25 == 0:
            print(f"fundamentals {i}/{len(symbols)} ok={ok} fail={fail}", flush=True)
        time.sleep(pause)   # be polite to Screener; avoids getting blocked
    print(f"fundamentals done ok={ok} fail={fail}", flush=True)


def build_market(cfg, store):
    """Assemble a MarketData object from live sources."""
    sectors = load_universe(cfg["data"]["cache_dir"])
    symbols = list(sectors)
    prices, index = load_prices(symbols, cfg["data"]["cache_dir"])
    md = MarketData(prices=prices, index=index)
    for s in symbols:
        md.sectors[s] = sectors[s]
        snaps = []
        for as_of, values in store.fundamentals_history(s):
            values["is_financial"] = sectors[s] in FINANCIAL_SECTORS
            # A snapshot scraped on a weekend/holiday or before the close applies to the
            # previous session too (fundamentals move slowly; max 3 days of overlap).
            shifted = (pd.Timestamp(as_of) - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
            snaps.append((shifted, values))
        md.fundamentals[s] = snaps
        md.results_dates[s] = store.results_dates(s)
    for sector in set(sectors.values()):
        members = [s for s in symbols if sectors[s] == sector and s in prices]
        if members:
            md.sector_index[sector] = pd.concat([prices[s]["close"] / prices[s]["close"].iloc[0] for s in members], axis=1).mean(axis=1)
    return md.prepare()
