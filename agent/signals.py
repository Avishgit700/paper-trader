"""
signals.py — RSI + MACD signal engine.

For each asset we fetch 60 days of daily candle history, then compute:
  - RSI(14)  — momentum oscillator, 0-100
  - MACD     — 12/26/9 EMA crossover
  - Signal   — BUY / SELL / HOLD based on both indicators agreeing

Why 60 days? RSI needs at least 14 periods. MACD needs 26 + 9 = 35.
60 days gives a clean buffer so the first values aren't distorted.
"""

import yfinance as yf
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timezone
from typing import Optional

from data_feed import (
    CRYPTO_SYMBOLS, ASX_SYMBOLS, US_SYMBOLS, COMMODITY_SYMBOLS
)


# ── RSI calculation ────────────────────────────────────────────────────────────
#
# RSI = 100 - (100 / (1 + RS))
# RS  = average_gain / average_loss over N periods
#
# We use Wilder's smoothing (exponential, alpha = 1/N) which is the standard.

def _rsi(close: pd.Series, period: int = 14) -> float:
    """Return the latest RSI value for a close price series."""
    delta = close.diff().dropna()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)

    # Wilder's smoothed average
    avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()

    rs  = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return round(float(rsi.iloc[-1]), 2)


# ── MACD calculation ───────────────────────────────────────────────────────────
#
# MACD line   = EMA(12) - EMA(26)
# Signal line = EMA(9) of MACD line
# Histogram   = MACD line - Signal line
#
# Crossover logic:
#   histogram[-1] > 0 and histogram[-2] <= 0  → bullish cross (just turned positive)
#   histogram[-1] < 0 and histogram[-2] >= 0  → bearish cross (just turned negative)

def _macd(close: pd.Series) -> dict:
    """Return macd value, signal line, histogram, and direction."""
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd_line   = ema12 - ema26
    signal_line = macd_line.ewm(span=9, adjust=False).mean()
    histogram   = macd_line - signal_line

    h     = histogram.iloc[-1]
    h_prev = histogram.iloc[-2] if len(histogram) >= 2 else h

    if h > 0 and h_prev <= 0:
        direction = "bullish_cross"   # just crossed up — strong BUY signal
    elif h < 0 and h_prev >= 0:
        direction = "bearish_cross"   # just crossed down — strong SELL signal
    elif h > 0:
        direction = "bullish"         # above zero but no fresh cross
    elif h < 0:
        direction = "bearish"
    else:
        direction = "neutral"

    return {
        "macd":      round(float(macd_line.iloc[-1]), 6),
        "signal":    round(float(signal_line.iloc[-1]), 6),
        "histogram": round(float(h), 6),
        "direction": direction,
    }


# ── Signal decision ────────────────────────────────────────────────────────────
#
# We only generate a BUY or SELL when BOTH indicators agree.
# Otherwise we return HOLD — no trade is also a valid decision.

def _decide(rsi: float, macd_dir: str) -> str:
    oversold   = rsi < 35
    overbought = rsi > 65
    bullish    = macd_dir in ("bullish", "bullish_cross")
    bearish    = macd_dir in ("bearish", "bearish_cross")

    if oversold and bullish:
        return "BUY"
    if overbought and bearish:
        return "SELL"
    return "HOLD"


# ── Fetch candle history ───────────────────────────────────────────────────────

def _candles_yfinance(ticker: str) -> Optional[pd.Series]:
    try:
        df = yf.download(ticker, period="60d", interval="1d",
                         progress=False, auto_adjust=True)
        if df.empty or len(df) < 30:
            return None
        return df["Close"].squeeze()
    except Exception:
        return None


def _candles_binance(symbol: str) -> Optional[pd.Series]:
    """Fetch daily OHLCV from Binance public API — no key needed."""
    url = "https://api.binance.com/api/v3/klines"
    try:
        resp = requests.get(url, params={
            "symbol": symbol, "interval": "1d", "limit": 60
        }, timeout=10)
        resp.raise_for_status()
        closes = [float(k[4]) for k in resp.json()]  # index 4 = close price
        return pd.Series(closes)
    except Exception:
        return None


# ── Per-asset signal ───────────────────────────────────────────────────────────

def _signal_for(symbol: str, asset_class: str) -> Optional[dict]:
    """Compute RSI + MACD + decision for one symbol. Returns None on failure."""
    if asset_class == "crypto":
        close = _candles_binance(symbol)
    elif asset_class == "commodities":
        # Friendly name → ticker (reverse the COMMODITY_SYMBOLS map)
        ticker = next((k for k, v in COMMODITY_SYMBOLS.items() if v == symbol), symbol)
        close  = _candles_yfinance(ticker)
    else:
        close = _candles_yfinance(symbol)

    if close is None or len(close) < 30:
        return None

    rsi_val  = _rsi(close)
    macd_val = _macd(close)
    signal   = _decide(rsi_val, macd_val["direction"])

    return {
        "symbol":     symbol,
        "asset_class": asset_class,
        "signal":     signal,           # BUY / SELL / HOLD
        "rsi":        rsi_val,
        "macd":       macd_val,
        "computed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# ── Compute signals for all assets ────────────────────────────────────────────

def compute_all_signals() -> list[dict]:
    """
    Compute RSI + MACD signals for every tracked asset.
    Returns only actionable signals (BUY or SELL) by default.
    """
    results = []

    all_assets = (
        [(s, "crypto")      for s in CRYPTO_SYMBOLS] +
        [(s, "asx")         for s in ASX_SYMBOLS]    +
        [(s, "us_stocks")   for s in US_SYMBOLS]     +
        [(v, "commodities") for v in COMMODITY_SYMBOLS.values()]
    )

    for symbol, asset_class in all_assets:
        sig = _signal_for(symbol, asset_class)
        if sig:
            results.append(sig)

    return results


def get_actionable(signals: list[dict]) -> list[dict]:
    """Filter to only BUY or SELL signals."""
    return [s for s in signals if s["signal"] != "HOLD"]


# ── Smoke test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Computing signals for all assets (takes ~20s)...\n")
    sigs = compute_all_signals()
    actionable = get_actionable(sigs)

    print(f"{'SYMBOL':<20} {'CLASS':<12} {'SIGNAL':<6} {'RSI':>6} {'MACD DIR'}")
    print("-" * 64)
    for s in sigs:
        marker = " ◄" if s["signal"] != "HOLD" else ""
        print(f"{s['symbol']:<20} {s['asset_class']:<12} {s['signal']:<6} "
              f"{s['rsi']:>6.1f}  {s['macd']['direction']}{marker}")

    print(f"\nActionable signals: {len(actionable)}")
    for s in actionable:
        print(f"  {s['signal']} {s['symbol']} — RSI {s['rsi']}, MACD {s['macd']['direction']}")
