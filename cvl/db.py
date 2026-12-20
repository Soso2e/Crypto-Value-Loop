"""SQLite storage. Idempotent candle upserts + audit log."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .models import Candle

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
  symbol TEXT NOT NULL,
  interval TEXT NOT NULL,
  open_time INTEGER NOT NULL,
  open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
  volume REAL NOT NULL, close_time INTEGER NOT NULL,
  quote_volume REAL NOT NULL, trades INTEGER NOT NULL,
  PRIMARY KEY (symbol, interval, open_time)
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,               -- ms epoch when the event was recorded
  event_type TEXT NOT NULL,          -- candidate|approved|rejected|skipped|collect|info
  symbol TEXT,
  interval TEXT,
  reason TEXT,                       -- short machine-readable reason / summary
  context_json TEXT                  -- full signal_context / decision detail (JSON)
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE TABLE IF NOT EXISTS paper_trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,                -- BUY / SELL (simulated only)
  qty REAL NOT NULL,
  price REAL NOT NULL,
  notional REAL NOT NULL,
  note TEXT
);
-- STEP 3: live paper runner state. One account per (strategy, version):
-- v1 backtest results and v2 live results are never mixed.
CREATE TABLE IF NOT EXISTS paper_accounts (
  strategy TEXT NOT NULL,            -- e.g. A_momentum_breakout
  version TEXT NOT NULL,             -- e.g. v2 (risk-gate version in force)
  balance REAL NOT NULL,
  initial_balance REAL NOT NULL,
  peak_balance REAL NOT NULL,
  day_key TEXT,                      -- UTC date the day_start_balance belongs to
  day_start_balance REAL,
  halted INTEGER NOT NULL DEFAULT 0,
  halt_reason TEXT,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (strategy, version)
);
CREATE TABLE IF NOT EXISTS paper_positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy TEXT NOT NULL,
  version TEXT NOT NULL,
  symbol TEXT NOT NULL,
  interval TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',   -- open | closed
  entry_candle_time INTEGER NOT NULL,    -- open_time of the signal candle (idempotency key)
  entry_time INTEGER NOT NULL,           -- ms epoch of the paper fill
  entry_price REAL NOT NULL,
  qty REAL NOT NULL,
  notional REAL NOT NULL,
  fee_in REAL NOT NULL,
  entry_volume REAL NOT NULL,
  exit_time INTEGER,
  exit_price REAL,
  exit_reason TEXT,
  net_pnl REAL,
  UNIQUE (strategy, version, symbol, interval, entry_candle_time)
);
CREATE INDEX IF NOT EXISTS idx_positions_open
  ON paper_positions(strategy, version, status);
CREATE TABLE IF NOT EXISTS paper_equity (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  strategy TEXT NOT NULL,
  version TEXT NOT NULL,
  equity REAL NOT NULL               -- cash + open positions marked to market
);
CREATE TABLE IF NOT EXISTS runner_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
-- Research cycle #11: F_funding_carry (delta-neutral funding carry).
-- Settled funding rates collected from OKX public API (cycle #10 route
-- measurement: OKX/Hyperliquid reachable, Binance fapi/Bybit geo-blocked).
CREATE TABLE IF NOT EXISTS funding_rates (
  source TEXT NOT NULL,             -- e.g. okx
  symbol TEXT NOT NULL,             -- e.g. BTCUSDT (internal naming)
  settlement_time INTEGER NOT NULL, -- ms epoch of the funding settlement
  rate REAL NOT NULL,               -- settled rate (fraction, 8h period)
  fetched_at INTEGER NOT NULL,      -- ms epoch when we collected it
  PRIMARY KEY (source, symbol, settlement_time)
);
-- One row = one symbol's two-leg position (spot long + perp short,
-- equal notional). Margin (50% of notional) stays earmarked inside the
-- account cash balance; see cvl/carry.py for the accounting identity.
CREATE TABLE IF NOT EXISTS paper_carry_positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  strategy TEXT NOT NULL,           -- F_funding_carry
  version TEXT NOT NULL,            -- live-f1
  symbol TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',  -- open | closed
  notional REAL NOT NULL,           -- per-leg notional (USDT)
  qty REAL NOT NULL,                -- base qty per leg (notional / entry px)
  spot_entry_price REAL NOT NULL,
  perp_entry_price REAL NOT NULL,
  margin REAL NOT NULL,             -- notional * 50%, earmarked in cash
  entry_fee REAL NOT NULL,          -- spot 0.1% + perp 0.05% of notional
  entry_time INTEGER NOT NULL,      -- ms epoch of the paper fill
  exit_time INTEGER,
  exit_fee REAL,
  net_pnl REAL,                     -- set only if ever closed
  funding_received REAL NOT NULL DEFAULT 0,  -- cumulative settled funding
  UNIQUE (strategy, version, symbol, entry_time)
);
CREATE INDEX IF NOT EXISTS idx_carry_open
  ON paper_carry_positions(strategy, version, status);
-- Funding settlement ledger. PRIMARY KEY makes crediting idempotent:
-- the same settlement can never be booked twice, even across restarts.
CREATE TABLE IF NOT EXISTS paper_funding_settlements (
  position_id INTEGER NOT NULL,
  settlement_time INTEGER NOT NULL, -- ms epoch of the funding settlement
  rate REAL NOT NULL,
  amount REAL NOT NULL,             -- rate * notional (signed)
  credited_at INTEGER NOT NULL,     -- ms epoch when booked
  PRIMARY KEY (position_id, settlement_time)
);
-- Research cycle #18 (2026-12-21, user-approved): F early rebalance
-- ledger (policy validated in cycle #17). One row per proportional
-- trim of both legs; fee is the only equity cost and enters the
-- carry accounting identity (see cvl/carry.py).
CREATE TABLE IF NOT EXISTS paper_carry_rebalances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  position_id INTEGER NOT NULL,
  ts INTEGER NOT NULL,              -- ms epoch of the trim
  price REAL NOT NULL,              -- mark price at the trim
  qty_before REAL NOT NULL,
  qty_after REAL NOT NULL,
  notional_before REAL NOT NULL,    -- per-leg notional before
  notional_after REAL NOT NULL,     -- per-leg notional after (qty_after*price)
  margin_before REAL NOT NULL,      -- posted margin before (at last reset)
  margin_remaining_before REAL NOT NULL, -- posted - unrealised perp loss
  margin_after REAL NOT NULL,       -- = 50% of notional_after
  ratio_before REAL NOT NULL,       -- margin_remaining_before / (qty_before*price)
  ratio_after REAL NOT NULL,        -- restored margin ratio (0.5)
  fee REAL NOT NULL,                -- 0.15% of trimmed notional
  reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_carry_rebalances_pos
  ON paper_carry_rebalances(position_id);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def upsert_candles(conn: sqlite3.Connection, candles: list[Candle]) -> int:
    """Insert-or-ignore: re-running collect never duplicates rows. Returns new rows."""
    before = conn.total_changes
    conn.executemany(
        """INSERT OR IGNORE INTO candles
           (symbol, interval, open_time, open, high, low, close, volume,
            close_time, quote_volume, trades)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        [(c.symbol, c.interval, c.open_time, c.open, c.high, c.low, c.close,
          c.volume, c.close_time, c.quote_volume, c.trades) for c in candles],
    )
    conn.commit()
    return conn.total_changes - before


def load_candles(conn: sqlite3.Connection, symbol: str, interval: str,
                 limit: int = 500) -> list[Candle]:
    rows = conn.execute(
        """SELECT * FROM (SELECT * FROM candles WHERE symbol=? AND interval=?
               ORDER BY open_time DESC LIMIT ?)
           ORDER BY open_time ASC""",
        (symbol, interval, limit)).fetchall()
    return [Candle(**dict(r)) for r in rows]


def audit(conn: sqlite3.Connection, event_type: str, symbol: str | None,
          interval: str | None, reason: str, context: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO audit_log (ts, event_type, symbol, interval, reason, context_json)"
        " VALUES (?,?,?,?,?,?)",
        (int(time.time() * 1000), event_type, symbol, interval, reason,
         json.dumps(context or {}, ensure_ascii=False)))
    conn.commit()
    return int(cur.lastrowid)


def stats(conn: sqlite3.Connection) -> dict:
    out: dict = {}
    out["candles_total"] = conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
    out["by_symbol_interval"] = [dict(r) for r in conn.execute(
        """SELECT symbol, interval, COUNT(*) AS n, MAX(open_time) AS latest_open_time
           FROM candles GROUP BY symbol, interval ORDER BY symbol, interval""")]
    out["audit_total"] = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    out["audit_by_type"] = [dict(r) for r in conn.execute(
        "SELECT event_type, COUNT(*) AS n FROM audit_log GROUP BY event_type ORDER BY event_type")]
    out["paper_trades"] = conn.execute("SELECT COUNT(*) FROM paper_trades").fetchone()[0]
    return out
