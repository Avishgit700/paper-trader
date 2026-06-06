"""
telegram_alerts.py — Send trade and portfolio alerts via Telegram bot.
"""

import os
import requests

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")


def _send(text: str):
    if not BOT_TOKEN or not CHAT_ID:
        print(f"[telegram] (no token) {text}")
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"},
            timeout=15,
        )
    except Exception as e:
        print(f"[telegram] Send failed: {e}")


def alert_trade_opened(pos: dict):
    emoji = "🟢" if pos["direction"] == "LONG" else "🔴"
    _send(
        f"{emoji} *PAPER TRADE OPENED*\n"
        f"Symbol: `{pos['symbol']}`\n"
        f"Direction: {pos['direction']}\n"
        f"Entry: `${pos['entry_price']:,.4f}`\n"
        f"Size: `${pos['size_usd']:,.0f}`\n"
        f"TP: `${pos['tp_price']:,.4f}` | SL: `${pos['sl_price']:,.4f}`"
    )


def alert_trade_closed(pos: dict):
    pnl    = pos["realised_pnl"] or 0
    emoji  = "✅" if pnl >= 0 else "❌"
    reason = pos.get("close_reason", "manual")
    _send(
        f"{emoji} *PAPER TRADE CLOSED [{reason}]*\n"
        f"Symbol: `{pos['symbol']}`\n"
        f"Entry: `${pos['entry_price']:,.4f}` → Exit: `${pos['current_price']:,.4f}`\n"
        f"P&L: `${pnl:+,.2f}`"
    )


def alert_daily_summary(snap: dict):
    _send(
        f"📊 *DAILY PAPER TRADING SUMMARY*\n"
        f"Equity: `${snap['equity']:,.2f}`\n"
        f"Return: `{snap['total_return_pct']:+.2f}%`\n"
        f"Realised P&L: `${snap['realised_pnl']:+,.2f}`\n"
        f"Win Rate: `{snap['win_rate']:.1f}%`\n"
        f"Trades: `{snap['closed_trades']}`\n"
        f"Drawdown: `{snap['drawdown_pct']:.2f}%`"
    )
