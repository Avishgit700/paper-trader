"""
position_manager.py — Open, track, and close paper trade positions.

A "position" is one simulated trade:
  - We "buy" at current market price (entry_price)
  - Every tick we mark it to market: unrealised_pnl = (current - entry) * size
  - We close it when TP or SL is hit, or manually

Position shape:
  {
    "id":            "uuid",
    "symbol":        "BTCUSDT",
    "asset_class":   "crypto",
    "direction":     "LONG" | "SHORT",
    "entry_price":   66000.0,
    "size_usd":      1000.0,       ← how many USD worth we bought
    "qty":           0.01515,      ← size_usd / entry_price
    "tp_price":      68640.0,      ← take profit (entry * 1.04)
    "sl_price":      64680.0,      ← stop loss   (entry * 0.98)
    "current_price": 66500.0,
    "unrealised_pnl": 7.58,
    "realised_pnl":  None,         ← set when closed
    "status":        "open" | "closed",
    "opened_at":     "2026-06-03T10:00:00Z",
    "closed_at":     None,
    "close_reason":  None,         ← "TP" | "SL" | "manual"
  }
"""

import uuid
from datetime import datetime, timezone
from typing import Optional


# ── Default risk settings (can be overridden per trade) ───────────────────────

DEFAULT_SIZE_USD   = 1000.0   # paper dollars per trade
DEFAULT_TP_PCT     = 0.04     # take profit at +4%
DEFAULT_SL_PCT     = 0.02     # stop loss at  -2%


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── Open a position ────────────────────────────────────────────────────────────

def open_position(
    symbol:      str,
    asset_class: str,
    direction:   str,          # "LONG" or "SHORT"
    entry_price: float,
    size_usd:    float = DEFAULT_SIZE_USD,
    tp_pct:      float = DEFAULT_TP_PCT,
    sl_pct:      float = DEFAULT_SL_PCT,
) -> dict:
    """
    Create a new paper position.

    For LONG:  TP = entry * (1 + tp_pct),  SL = entry * (1 - sl_pct)
    For SHORT: TP = entry * (1 - tp_pct),  SL = entry * (1 + sl_pct)
    """
    qty = size_usd / entry_price

    if direction == "LONG":
        tp_price = entry_price * (1 + tp_pct)
        sl_price = entry_price * (1 - sl_pct)
    else:  # SHORT
        tp_price = entry_price * (1 - tp_pct)
        sl_price = entry_price * (1 + sl_pct)

    return {
        "id":             str(uuid.uuid4()),
        "symbol":         symbol,
        "asset_class":    asset_class,
        "direction":      direction,
        "entry_price":    round(entry_price, 8),
        "size_usd":       size_usd,
        "qty":            round(qty, 8),
        "tp_price":       round(tp_price, 8),
        "sl_price":       round(sl_price, 8),
        "current_price":  entry_price,
        "unrealised_pnl": 0.0,
        "realised_pnl":   None,
        "status":         "open",
        "opened_at":      _now(),
        "closed_at":      None,
        "close_reason":   None,
    }


# ── Mark to market ─────────────────────────────────────────────────────────────
#
# Called every agent tick with the latest price.
# Updates unrealised_pnl and checks if TP/SL was hit.

def update_position(position: dict, current_price: float) -> dict:
    """
    Update a position with the latest market price.
    Returns the updated position dict (mutates in place too).
    """
    if position["status"] != "open":
        return position

    position["current_price"] = current_price

    # P&L calculation:
    #   LONG:  profit when price goes UP   → (current - entry) * qty
    #   SHORT: profit when price goes DOWN → (entry - current) * qty
    if position["direction"] == "LONG":
        position["unrealised_pnl"] = round(
            (current_price - position["entry_price"]) * position["qty"], 4
        )
    else:
        position["unrealised_pnl"] = round(
            (position["entry_price"] - current_price) * position["qty"], 4
        )

    # Check TP / SL
    if _tp_hit(position, current_price):
        return close_position(position, current_price, reason="TP")
    if _sl_hit(position, current_price):
        return close_position(position, current_price, reason="SL")

    return position


def _tp_hit(pos: dict, price: float) -> bool:
    if pos["direction"] == "LONG":
        return price >= pos["tp_price"]
    return price <= pos["tp_price"]


def _sl_hit(pos: dict, price: float) -> bool:
    if pos["direction"] == "LONG":
        return price <= pos["sl_price"]
    return price >= pos["sl_price"]


# ── Close a position ───────────────────────────────────────────────────────────

def close_position(position: dict, close_price: float, reason: str = "manual") -> dict:
    """
    Close a position at close_price. Moves unrealised → realised P&L.
    """
    if position["status"] == "closed":
        return position

    # Final P&L
    if position["direction"] == "LONG":
        pnl = (close_price - position["entry_price"]) * position["qty"]
    else:
        pnl = (position["entry_price"] - close_price) * position["qty"]

    position["status"]        = "closed"
    position["current_price"] = close_price
    position["realised_pnl"]  = round(pnl, 4)
    position["unrealised_pnl"] = 0.0
    position["closed_at"]     = _now()
    position["close_reason"]  = reason
    return position


# ── Position manager class ─────────────────────────────────────────────────────
#
# Wraps a list of positions with helper methods.
# The agent's main loop uses this to manage all open trades.

class PositionManager:
    def __init__(self):
        self.positions: list[dict] = []

    def open(self, symbol, asset_class, direction, entry_price,
             size_usd=DEFAULT_SIZE_USD, tp_pct=DEFAULT_TP_PCT,
             sl_pct=DEFAULT_SL_PCT) -> dict:
        pos = open_position(symbol, asset_class, direction, entry_price,
                            size_usd, tp_pct, sl_pct)
        self.positions.append(pos)
        return pos

    def tick(self, price_bars: list[dict]) -> list[dict]:
        """
        Update all open positions with latest prices.
        Returns list of positions that were closed this tick.
        """
        price_map = {b["symbol"]: b["price"] for b in price_bars}
        closed_this_tick = []

        for pos in self.positions:
            if pos["status"] != "open":
                continue
            current = price_map.get(pos["symbol"])
            if current is None:
                continue
            prev_status = pos["status"]
            update_position(pos, current)
            if pos["status"] == "closed" and prev_status == "open":
                closed_this_tick.append(pos)

        return closed_this_tick

    def close_all(self, price_bars: list[dict], reason: str = "manual") -> list[dict]:
        price_map = {b["symbol"]: b["price"] for b in price_bars}
        closed = []
        for pos in self.open_positions:
            price = price_map.get(pos["symbol"], pos["current_price"])
            close_position(pos, price, reason)
            closed.append(pos)
        return closed

    @property
    def open_positions(self) -> list[dict]:
        return [p for p in self.positions if p["status"] == "open"]

    @property
    def closed_positions(self) -> list[dict]:
        return [p for p in self.positions if p["status"] == "closed"]

    @property
    def total_unrealised_pnl(self) -> float:
        return round(sum(p["unrealised_pnl"] for p in self.open_positions), 4)

    @property
    def total_realised_pnl(self) -> float:
        return round(sum(p["realised_pnl"] for p in self.closed_positions
                         if p["realised_pnl"] is not None), 4)

    def summary(self) -> dict:
        closed = self.closed_positions
        wins   = [p for p in closed if (p["realised_pnl"] or 0) > 0]
        return {
            "open_count":       len(self.open_positions),
            "closed_count":     len(closed),
            "win_rate":         round(len(wins) / len(closed) * 100, 1) if closed else 0.0,
            "total_realised":   self.total_realised_pnl,
            "total_unrealised": self.total_unrealised_pnl,
            "net_pnl":          round(self.total_realised_pnl + self.total_unrealised_pnl, 4),
        }


# ── Smoke test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    pm = PositionManager()

    # Simulate opening a LONG BTC position at $66,000
    pos = pm.open("BTCUSDT", "crypto", "LONG", 66000.0, size_usd=1000)
    print(f"Opened: {pos['symbol']} LONG @ ${pos['entry_price']:,.2f}")
    print(f"  TP: ${pos['tp_price']:,.2f}  |  SL: ${pos['sl_price']:,.2f}")
    print(f"  Qty: {pos['qty']} BTC\n")

    # Simulate price moving up
    for price in [66500, 67000, 67500, 68000, 68640, 69000]:
        update_position(pos, price)
        status = pos["status"]
        pnl    = pos["unrealised_pnl"] if status == "open" else pos["realised_pnl"]
        print(f"  Price: ${price:>8,}  |  P&L: ${pnl:>+8.2f}  |  Status: {status}"
              + (f"  [{pos['close_reason']}]" if status == "closed" else ""))
        if status == "closed":
            break

    print(f"\nSummary: {pm.summary()}")
