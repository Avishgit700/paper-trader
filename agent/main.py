"""
main.py — Paper Trading Agent main loop.

What it does every tick (every 15 minutes by default):
  1. Fetch live prices for all assets
  2. Compute RSI + MACD signals
  3. For each BUY/SELL signal, open a paper position (if not already holding that symbol)
  4. Update all open positions with latest prices (auto-closes TP/SL hits)
  5. Take an equity snapshot
  6. Persist everything to Supabase (or local JSON fallback)
  7. Send Telegram alerts for opens/closes
  8. Serve a JSON API on port 8080 for the Next.js dashboard

Run:
  python main.py           ← normal mode, ticks every 15 min
  python main.py --fast    ← test mode, ticks every 60 seconds
"""

import load_env  # loads .env before any os.getenv calls
import os
import sys
import time
import json
import threading
from datetime import datetime, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler

from data_feed      import fetch_all
from signals        import compute_all_signals, get_actionable
from portfolio      import Portfolio
from db             import (upsert_position, save_equity_snapshot,
                             save_signal, get_open_positions, get_equity_curve,
                             get_trade_history)
from telegram_alerts import alert_trade_opened, alert_trade_closed, alert_daily_summary

# ── Config ─────────────────────────────────────────────────────────────────────

TICK_INTERVAL     = 60 if "--fast" in sys.argv else 900   # 15 min default
MAX_OPEN_TRADES   = 5       # max concurrent paper positions
SIZE_PER_TRADE    = float(os.getenv("SIZE_PER_TRADE",  "1000"))
TAKE_PROFIT_PCT   = float(os.getenv("TAKE_PROFIT_PCT", "0.04"))   # 4%
STOP_LOSS_PCT     = float(os.getenv("STOP_LOSS_PCT",   "0.02"))   # 2%
API_PORT          = int(os.getenv("API_PORT",           "8080"))

# ── Global state (shared between agent loop and HTTP API) ──────────────────────

portfolio      = Portfolio(starting_balance=10_000.0)
last_snapshot  = {}
last_signals   = []
_last_daily_alert = ""
_tick_count = 0
_last_tick_at = ""
_started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# ── Restore open positions from DB at startup ─────────────────────────────────

def _restore_positions():
    open_pos = get_open_positions()
    if open_pos:
        print(f"[main] Restoring {len(open_pos)} open positions from DB")
        portfolio.pm.positions.extend(open_pos)


# ── One agent tick ─────────────────────────────────────────────────────────────

def tick():
    global last_snapshot, last_signals, _tick_count, _last_tick_at
    _tick_count += 1
    _last_tick_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"\n[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] ── TICK ──")

    # 1. Fetch prices
    price_bars = fetch_all()
    if not price_bars:
        print("[main] No price data — skipping tick")
        return

    # 2. Compute signals
    print("[main] Computing signals...")
    signals     = compute_all_signals()
    actionable  = get_actionable(signals)
    last_signals = signals

    # Save all actionable signals to DB
    open_syms = {p["symbol"] for p in portfolio.pm.open_positions}
    for sig in actionable:
        acted = (sig["symbol"] not in open_syms
                 and len(portfolio.pm.open_positions) < MAX_OPEN_TRADES)
        save_signal(sig, acted_on=acted)

    # 3. Open new positions for actionable signals
    for sig in actionable:
        if len(portfolio.pm.open_positions) >= MAX_OPEN_TRADES:
            break
        if sig["symbol"] in open_syms:
            continue   # already holding this symbol

        price_bar = next((b for b in price_bars if b["symbol"] == sig["symbol"]), None)
        if not price_bar:
            continue

        direction = "LONG" if sig["signal"] == "BUY" else "SHORT"
        pos = portfolio.open_trade(
            symbol      = sig["symbol"],
            asset_class = sig["asset_class"],
            direction   = direction,
            price       = price_bar["price"],
            size_usd    = SIZE_PER_TRADE,
            tp_pct      = TAKE_PROFIT_PCT,
            sl_pct      = STOP_LOSS_PCT,
        )
        print(f"  + Opened {direction} {sig['symbol']} @ {price_bar['price']:.4f}")
        upsert_position(pos)
        alert_trade_opened(pos)
        open_syms.add(sig["symbol"])

    # 4. Update open positions + catch TP/SL closes
    closed_this_tick = portfolio.tick(price_bars)
    for pos in closed_this_tick:
        print(f"  × Closed {pos['symbol']} [{pos['close_reason']}] "
              f"P&L: ${pos['realised_pnl']:+.2f}")
        upsert_position(pos)
        alert_trade_closed(pos)

    # Also persist all still-open positions (price update)
    for pos in portfolio.pm.open_positions:
        upsert_position(pos)

    # 5. Equity snapshot
    snap = portfolio.snapshot()
    last_snapshot = snap
    save_equity_snapshot(snap)

    print(f"  Equity: ${snap['equity']:,.2f}  |  "
          f"Return: {snap['total_return_pct']:+.2f}%  |  "
          f"Open: {snap['open_positions']}  |  "
          f"Win rate: {snap['win_rate']:.1f}%")

    # 6. Daily summary at midnight UTC
    global _last_daily_alert
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if today != _last_daily_alert and datetime.now(timezone.utc).hour == 0:
        alert_daily_summary(snap)
        _last_daily_alert = today


# ── HTTP API for the Next.js dashboard ────────────────────────────────────────
#
# Simple JSON endpoints — no framework needed.
#
# GET /api/snapshot     → current equity + stats
# GET /api/positions    → all open positions
# GET /api/history      → closed trades
# GET /api/equity-curve → time-series for chart
# GET /api/signals      → latest signals

class APIHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # silence default HTTP logs

    def _json(self, data: dict | list):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")  # allow Next.js dev server
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]

        if path == "/api/snapshot":
            self._json(last_snapshot or portfolio.snapshot())

        elif path == "/api/positions":
            self._json(portfolio.pm.open_positions)

        elif path == "/api/history":
            self._json(get_trade_history(limit=50))

        elif path == "/api/equity-curve":
            self._json(get_equity_curve(limit=200))

        elif path == "/api/signals":
            self._json(last_signals)

        elif path == "/health":
            self._json({
                "status":       "ok",
                "tick_interval": TICK_INTERVAL,
                "tick_count":   _tick_count,
                "last_tick_at": _last_tick_at,
                "started_at":   _started_at,
                "next_tick_in": max(0, TICK_INTERVAL - (
                    int((datetime.now(timezone.utc) -
                         datetime.strptime(_last_tick_at, "%Y-%m-%dT%H:%M:%SZ")
                         .replace(tzinfo=timezone.utc)).total_seconds())
                    if _last_tick_at else TICK_INTERVAL
                )),
            })

        else:
            self.send_response(404)
            self.end_headers()


def _start_api():
    server = HTTPServer(("0.0.0.0", API_PORT), APIHandler)
    print(f"[main] API server running on http://localhost:{API_PORT}")
    server.serve_forever()


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 52)
    print("  Paper Trading Agent — Phase 4")
    print(f"  Tick interval : {TICK_INTERVAL}s")
    print(f"  Max positions : {MAX_OPEN_TRADES}")
    print(f"  Size / trade  : ${SIZE_PER_TRADE:,.0f}")
    print(f"  TP / SL       : {TAKE_PROFIT_PCT*100:.0f}% / {STOP_LOSS_PCT*100:.0f}%")
    print("=" * 52)

    # Restore any positions that were open when the agent last stopped
    _restore_positions()

    # Start the API server on a background thread
    threading.Thread(target=_start_api, daemon=True).start()

    # Run the first tick immediately, then loop
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[main] Tick error: {e}")
        print(f"[main] Next tick in {TICK_INTERVAL}s...")
        time.sleep(TICK_INTERVAL)
