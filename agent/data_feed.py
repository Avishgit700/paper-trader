"""
data_feed.py — Live price fetcher for all 4 asset classes.

How it works:
  - Crypto  → Binance public REST API (no API key needed for prices)
  - ASX     → yfinance (Yahoo Finance wrapper)
  - US stocks → yfinance
  - Commodities → yfinance (Gold, Oil etc. are traded as futures on Yahoo)

Everything returns a list of PriceBar dicts so the rest of the
agent doesn't care where the data came from.
"""

import requests
import yfinance as yf
from datetime import datetime, timezone
from typing import Optional


# ── What a "price bar" looks like everywhere in this project ──────────────────
#
#   {
#     "symbol":    "BTC/USDT",
#     "price":     67400.0,      ← current market price
#     "change_pct": 1.23,        ← % change vs 24h ago (positive = up)
#     "asset_class": "crypto",   ← "crypto" | "asx" | "us_stocks" | "commodities"
#     "fetched_at": "2026-06-03T10:00:00Z"
#   }
#
# Keeping a consistent shape means signals.py, position_manager.py etc.
# can all work with the same structure without any translation.

PRICE_BAR_KEYS = {"symbol", "price", "change_pct", "asset_class", "fetched_at"}


# ── Asset lists ───────────────────────────────────────────────────────────────

CRYPTO_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
    "ADAUSDT", "DOGEUSDT", "AVAXUSDT", "LINKUSDT", "DOTUSDT",
    "MATICUSDT", "UNIUSDT", "ATOMUSDT", "LTCUSDT", "NEARUSDT",
    "FILUSDT", "AAVEUSDT", "APTUSDT", "ARBUSDT", "OPUSDT",
]

# ASX tickers need ".AX" suffix for Yahoo Finance
ASX_SYMBOLS = [
    "CBA.AX", "BHP.AX", "CSL.AX", "ANZ.AX", "WBC.AX",
    "NAB.AX", "WES.AX", "MQG.AX", "RIO.AX", "TLS.AX",
    "WOW.AX", "FMG.AX", "GMG.AX", "REA.AX", "TCL.AX",
    "ALL.AX", "COL.AX", "IAG.AX", "QBE.AX", "STO.AX",
]

# Top US stocks
US_SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN",
    "META", "TSLA", "BRK-B", "JPM", "V",
    "UNH", "XOM", "LLY", "JNJ", "WMT",
    "MA", "PG", "HD", "ORCL", "COST",
]

# Commodities trade as futures on Yahoo Finance
COMMODITY_SYMBOLS = {
    "GC=F":  "Gold",
    "SI=F":  "Silver",
    "CL=F":  "Crude Oil",
    "NG=F":  "Natural Gas",
    "HG=F":  "Copper",
    "ZW=F":  "Wheat",
    "ZC=F":  "Corn",
    "KC=F":  "Coffee",
    "CC=F":  "Cocoa",
    "SB=F":  "Sugar",
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_bar(symbol: str, price: float, change_pct: float, asset_class: str) -> dict:
    return {
        "symbol":     symbol,
        "price":      round(price, 6),
        "change_pct": round(change_pct, 4),
        "asset_class": asset_class,
        "fetched_at": _now_utc(),
    }


# ── Crypto via Binance public API ─────────────────────────────────────────────
#
# Binance /api/v3/ticker/24hr returns price + 24h change% for one or all pairs.
# We fetch all pairs in ONE request (bulk) then filter — much faster than
# calling the API once per symbol.

def fetch_crypto() -> list[dict]:
    """Return a PriceBar for each symbol in CRYPTO_SYMBOLS."""
    url = "https://api.binance.com/api/v3/ticker/24hr"
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        all_tickers = {t["symbol"]: t for t in resp.json()}
    except Exception as e:
        print(f"[data_feed] Binance fetch failed: {e}")
        return []

    bars = []
    for sym in CRYPTO_SYMBOLS:
        t = all_tickers.get(sym)
        if not t:
            continue
        bars.append(_make_bar(
            symbol=sym,
            price=float(t["lastPrice"]),
            change_pct=float(t["priceChangePercent"]),
            asset_class="crypto",
        ))
    return bars


# ── Stocks (ASX + US) via yfinance ────────────────────────────────────────────
#
# yfinance.download() fetches OHLCV bars. We grab the last 2 days so we
# can calculate the 24h change ourselves:
#   change% = (today_close - yesterday_close) / yesterday_close * 100
#
# We batch all symbols in one download() call — much faster than one per symbol.

def _fetch_yfinance(symbols: list[str], asset_class: str) -> list[dict]:
    if not symbols:
        return []
    try:
        # period="2d" = last 2 trading days, interval="1d" = daily bars
        raw = yf.download(
            tickers=symbols,
            period="2d",
            interval="1d",
            progress=False,
            auto_adjust=True,
            threads=True,
        )
    except Exception as e:
        print(f"[data_feed] yfinance fetch failed ({asset_class}): {e}")
        return []

    # raw["Close"] is a DataFrame: rows = dates, columns = symbols
    close = raw["Close"]
    if close.shape[0] < 2:
        # Not enough rows to compute change — use whatever we have
        close_today = close.iloc[-1]
        close_prev  = close.iloc[-1]
    else:
        close_today = close.iloc[-1]
        close_prev  = close.iloc[-2]

    bars = []
    for sym in symbols:
        if sym not in close.columns:
            continue
        price = float(close_today[sym])
        prev  = float(close_prev[sym])
        if prev == 0 or price != price:  # price != price catches NaN
            continue
        change_pct = (price - prev) / prev * 100
        bars.append(_make_bar(sym, price, change_pct, asset_class))
    return bars


def fetch_asx() -> list[dict]:
    return _fetch_yfinance(ASX_SYMBOLS, "asx")


def fetch_us_stocks() -> list[dict]:
    return _fetch_yfinance(US_SYMBOLS, "us_stocks")


def fetch_commodities() -> list[dict]:
    """Commodities use the same yfinance path but we rename symbols for clarity."""
    bars = _fetch_yfinance(list(COMMODITY_SYMBOLS.keys()), "commodities")
    # Replace the ticker code (e.g. "GC=F") with the friendly name ("Gold")
    for bar in bars:
        bar["symbol"] = COMMODITY_SYMBOLS.get(bar["symbol"], bar["symbol"])
    return bars


# ── Main fetch: all asset classes at once ─────────────────────────────────────

def fetch_all() -> list[dict]:
    """
    Fetch live prices for every asset class.
    Returns a flat list of PriceBars sorted by asset_class then symbol.
    """
    print("[data_feed] Fetching crypto (Binance)...")
    crypto = fetch_crypto()

    print("[data_feed] Fetching ASX stocks (yfinance)...")
    asx = fetch_asx()

    print("[data_feed] Fetching US stocks (yfinance)...")
    us = fetch_us_stocks()

    print("[data_feed] Fetching commodities (yfinance)...")
    comms = fetch_commodities()

    all_bars = crypto + asx + us + comms
    print(f"[data_feed] Total bars fetched: {len(all_bars)}")
    return all_bars


# ── Quick smoke test: run this file directly ──────────────────────────────────

if __name__ == "__main__":
    bars = fetch_all()
    print(f"\n{'SYMBOL':<20} {'CLASS':<12} {'PRICE':>12} {'CHG%':>8}")
    print("-" * 56)
    for b in bars:
        print(f"{b['symbol']:<20} {b['asset_class']:<12} {b['price']:>12,.4f} {b['change_pct']:>+8.2f}%")
