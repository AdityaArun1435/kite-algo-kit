"""Technical indicators on pandas Series of daily data."""
import numpy as np
import pandas as pd


def sma(series, n):
    return series.rolling(n, min_periods=n).mean()


def rsi(close, n=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.fillna(100.0).where(loss.notna())


def bollinger(close, n=20, k=2.0):
    mid = sma(close, n)
    std = close.rolling(n, min_periods=n).std()
    return mid - k * std, mid, mid + k * std


def rolling_high(series, n):
    """Highest value of the previous n days, excluding today."""
    return series.shift(1).rolling(n, min_periods=n).max()


def rolling_low(series, n):
    return series.shift(1).rolling(n, min_periods=n).min()


def pct_return(close, n):
    return close / close.shift(n) - 1


def add_all(df):
    """Add the indicators every strategy might need to an OHLCV DataFrame."""
    df = df.copy()
    c = df["close"]
    df["sma20"] = sma(c, 20)
    df["sma50"] = sma(c, 50)
    df["sma200"] = sma(c, 200)
    df["rsi14"] = rsi(c, 14)
    df["bb_low"], df["bb_mid"], df["bb_high"] = bollinger(c)
    df["high20"] = rolling_high(df["high"], 20)
    df["low10"] = rolling_low(df["low"], 10)
    df["high50"] = rolling_high(df["high"], 50)
    df["high252"] = rolling_high(df["high"], 252)
    df["vol20"] = sma(df["volume"], 20).shift(1)
    df["ret126"] = pct_return(c, 126)
    df["ret21"] = pct_return(c, 21)
    df["ret63"] = pct_return(c, 63)
    return df
