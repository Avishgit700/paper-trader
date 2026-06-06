"""
portfolio.py — Tracks overall portfolio performance over time.

Builds an equity curve, computes:
  - Total equity = starting cash + realised PnL + unrealised PnL
  - Drawdown = how far below the peak we currently are
  - Win rate = % of closed trades that were profitable
  - Sharpe ratio = risk-adjusted return
  - Best / worst trade
"""

import math
from datetime import datetime, timezone
from typing import Optional
from position_manager import PositionManager


STARTING_BALANCE = 10_000.0   # paper dollars we start with


class Portfolio:
    def __init__(self, starting_balance: float = STARTING_BALANCE):
        self.starting_balance = starting_balance
        self.pm               = PositionManager()

        # Equity curve: list of { timestamp, equity } snapshots
        # Saved every tick so we can chart it in the dashboard
        self.equity_curve: list[dict] = []
        self._peak_equity = starting_balance

    # ── Equity ────────────────────────────────────────────────────────────────

    @property
    def equity(self) -> float:
        """Current total equity = cash + all P&L."""
        return round(
            self.starting_balance
            + self.pm.total_realised_pnl
            + self.pm.total_unrealised_pnl,
            2
        )

    @property
    def total_return_pct(self) -> float:
        return round((self.equity - self.starting_balance) / self.starting_balance * 100, 2)

    # ── Drawdown ──────────────────────────────────────────────────────────────
    #
    # Drawdown = how much we've fallen from the highest equity point.
    # Max drawdown tells you the worst losing streak the strategy has had.

    @property
    def drawdown_pct(self) -> float:
        if self._peak_equity <= 0:
            return 0.0
        dd = (self._peak_equity - self.equity) / self._peak_equity * 100
        return round(max(dd, 0.0), 2)

    def _update_peak(self):
        if self.equity > self._peak_equity:
            self._peak_equity = self.equity

    # ── Sharpe ratio ──────────────────────────────────────────────────────────
    #
    # Sharpe = mean(returns) / std(returns)
    # > 1.0  = good  (earning more per unit of risk than you're losing)
    # > 2.0  = great
    # < 0    = worse than holding cash

    def _sharpe(self) -> Optional[float]:
        if len(self.equity_curve) < 2:
            return None
        equities = [e["equity"] for e in self.equity_curve]
        returns  = [(equities[i] - equities[i-1]) / equities[i-1]
                    for i in range(1, len(equities))]
        if len(returns) < 2:
            return None
        mean = sum(returns) / len(returns)
        std  = math.sqrt(sum((r - mean)**2 for r in returns) / len(returns))
        if std == 0:
            return None
        return round(mean / std * math.sqrt(252), 2)  # annualised

    # ── Snapshot (called every agent tick) ────────────────────────────────────

    def snapshot(self) -> dict:
        """Record current equity and return a full portfolio summary."""
        self._update_peak()
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.equity_curve.append({"timestamp": ts, "equity": self.equity})

        closed  = self.pm.closed_positions
        wins    = [p for p in closed if (p["realised_pnl"] or 0) > 0]
        losses  = [p for p in closed if (p["realised_pnl"] or 0) < 0]

        best_trade  = max((p["realised_pnl"] for p in closed), default=0.0)
        worst_trade = min((p["realised_pnl"] for p in closed), default=0.0)

        avg_win  = (sum(p["realised_pnl"] for p in wins)   / len(wins)   if wins   else 0.0)
        avg_loss = (sum(p["realised_pnl"] for p in losses) / len(losses) if losses else 0.0)

        # Profit factor = gross_wins / abs(gross_losses)
        gross_wins   = sum(p["realised_pnl"] for p in wins)
        gross_losses = abs(sum(p["realised_pnl"] for p in losses))
        profit_factor = round(gross_wins / gross_losses, 2) if gross_losses else None

        return {
            "equity":           self.equity,
            "starting_balance": self.starting_balance,
            "total_return_pct": self.total_return_pct,
            "drawdown_pct":     self.drawdown_pct,
            "peak_equity":      round(self._peak_equity, 2),
            "sharpe":           self._sharpe(),
            "profit_factor":    profit_factor,

            "open_positions":   len(self.pm.open_positions),
            "closed_trades":    len(closed),
            "win_rate":         round(len(wins) / len(closed) * 100, 1) if closed else 0.0,
            "avg_win":          round(avg_win, 2),
            "avg_loss":         round(avg_loss, 2),
            "best_trade":       round(best_trade, 2),
            "worst_trade":      round(worst_trade, 2),

            "realised_pnl":     self.pm.total_realised_pnl,
            "unrealised_pnl":   self.pm.total_unrealised_pnl,

            "timestamp":        ts,
        }

    def open_trade(self, symbol, asset_class, direction, price, **kwargs) -> dict:
        return self.pm.open(symbol, asset_class, direction, price, **kwargs)

    def tick(self, price_bars: list[dict]) -> list[dict]:
        """Update all positions, return any that closed this tick."""
        return self.pm.tick(price_bars)


# ── Smoke test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    pf = Portfolio(starting_balance=10_000)

    # Open 3 paper trades
    pf.open_trade("BTCUSDT",  "crypto",    "LONG",  66000)
    pf.open_trade("AAPL",     "us_stocks", "LONG",  315)
    pf.open_trade("Gold",     "commodities", "LONG", 4500)

    print(f"Starting equity: ${pf.equity:,.2f}")
    snap = pf.snapshot()
    print(f"Open positions:  {snap['open_positions']}")

    # Simulate prices moving
    fake_prices = [
        {"symbol": "BTCUSDT", "price": 68640, "change_pct": 4.0,  "asset_class": "crypto"},
        {"symbol": "AAPL",    "price": 327,   "change_pct": 3.8,  "asset_class": "us_stocks"},
        {"symbol": "Gold",    "price": 4518,  "change_pct": 0.4,  "asset_class": "commodities"},
    ]
    closed = pf.tick(fake_prices)
    snap   = pf.snapshot()

    print(f"\nAfter price move:")
    print(f"  Equity:      ${snap['equity']:,.2f}")
    print(f"  Return:      {snap['total_return_pct']:+.2f}%")
    print(f"  Drawdown:    {snap['drawdown_pct']:.2f}%")
    print(f"  Unrealised:  ${snap['unrealised_pnl']:+,.2f}")
    print(f"  Closed:      {len(closed)} trades this tick")
