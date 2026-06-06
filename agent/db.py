"""
db.py — Supabase persistence layer.

Saves positions, equity snapshots, and signals to Supabase.
Falls back to local JSON file if Supabase isn't configured,
so the agent still works during development without a DB.
"""

import os
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False


# ── Config ─────────────────────────────────────────────────────────────────────

# Local fallback file when Supabase isn't configured
LOCAL_DB_PATH = Path(__file__).parent.parent / "local_db.json"

_supabase_client = None  # cached after first successful connect


def _get_client() -> Optional["Client"]:
    global _supabase_client
    if _supabase_client:
        return _supabase_client

    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_KEY", "").strip()

    if not SUPABASE_AVAILABLE or not url or not key:
        return None
    if "your-project" in url:   # still a placeholder
        return None
    try:
        _supabase_client = create_client(url, key)
        print("[db] Connected to Supabase")
        return _supabase_client
    except Exception as e:
        print(f"[db] Supabase connection failed: {e}")
        return None


# ── Local JSON fallback ────────────────────────────────────────────────────────

def _load_local() -> dict:
    if LOCAL_DB_PATH.exists():
        return json.loads(LOCAL_DB_PATH.read_text())
    return {"positions": [], "equity_snapshots": [], "signals_log": []}


def _save_local(data: dict):
    LOCAL_DB_PATH.write_text(json.dumps(data, indent=2))


# ── Public API ─────────────────────────────────────────────────────────────────

def upsert_position(position: dict):
    """Insert or update a position row."""
    client = _get_client()
    if client:
        try:
            client.table("positions").upsert(position).execute()
            return
        except Exception as e:
            print(f"[db] upsert_position failed: {e}")

    # Fallback to local JSON
    data = _load_local()
    existing = next((p for p in data["positions"] if p["id"] == position["id"]), None)
    if existing:
        existing.update(position)
    else:
        data["positions"].append(position)
    _save_local(data)


def save_equity_snapshot(snap: dict):
    """Append an equity snapshot row."""
    client = _get_client()
    row = {
        "equity":         snap["equity"],
        "realised_pnl":   snap["realised_pnl"],
        "unrealised_pnl": snap["unrealised_pnl"],
        "open_positions": snap["open_positions"],
        "timestamp":      snap["timestamp"],
    }
    if client:
        try:
            client.table("equity_snapshots").insert(row).execute()
            return
        except Exception as e:
            print(f"[db] save_equity_snapshot failed: {e}")

    data = _load_local()
    data["equity_snapshots"].append(row)
    _save_local(data)


def save_signal(signal: dict, acted_on: bool = False):
    """Log a computed signal."""
    client = _get_client()
    row = {
        "symbol":      signal["symbol"],
        "asset_class": signal["asset_class"],
        "signal":      signal["signal"],
        "rsi":         signal["rsi"],
        "macd_value":  signal["macd"]["macd"],
        "macd_dir":    signal["macd"]["direction"],
        "acted_on":    acted_on,
        "computed_at": signal["computed_at"],
    }
    if client:
        try:
            client.table("signals_log").insert(row).execute()
            return
        except Exception as e:
            print(f"[db] save_signal failed: {e}")

    data = _load_local()
    data["signals_log"].append(row)
    _save_local(data)


def get_open_positions() -> list[dict]:
    """Load all open positions (used at startup to restore state)."""
    client = _get_client()
    if client:
        try:
            res = client.table("positions").select("*").eq("status", "open").execute()
            return res.data
        except Exception as e:
            print(f"[db] get_open_positions failed: {e}")

    data = _load_local()
    return [p for p in data["positions"] if p["status"] == "open"]


def get_equity_curve(limit: int = 100) -> list[dict]:
    """Fetch latest equity snapshots for the chart."""
    client = _get_client()
    if client:
        try:
            res = (client.table("equity_snapshots")
                   .select("timestamp,equity")
                   .order("timestamp", desc=True)
                   .limit(limit)
                   .execute())
            return list(reversed(res.data))
        except Exception as e:
            print(f"[db] get_equity_curve failed: {e}")

    data = _load_local()
    snaps = data["equity_snapshots"][-limit:]
    return [{"timestamp": s["timestamp"], "equity": s["equity"]} for s in snaps]


def get_trade_history(limit: int = 50) -> list[dict]:
    """Fetch recently closed trades."""
    client = _get_client()
    if client:
        try:
            res = (client.table("positions")
                   .select("*")
                   .eq("status", "closed")
                   .order("closed_at", desc=True)
                   .limit(limit)
                   .execute())
            return res.data
        except Exception as e:
            print(f"[db] get_trade_history failed: {e}")

    data = _load_local()
    closed = [p for p in data["positions"] if p["status"] == "closed"]
    return sorted(closed, key=lambda p: p.get("closed_at", ""), reverse=True)[:limit]
