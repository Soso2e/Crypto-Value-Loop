"""Collector: Binance *public* market data only.

Read-only REST (klines). No API key, no signed endpoints, no order endpoints
exist anywhere in this codebase by design.
Endpoint verified live 2026-12-07: https://data-api.binance.vision
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.error

from .models import Candle

USER_AGENT = "cvl-research/0.1 (paper-only; public market data)"


def fetch_klines(base_url: str, symbol: str, interval: str, limit: int = 200,
                 timeout: float = 20.0, end_time: int | None = None) -> list[Candle]:
    """Fetch klines via curl, not urllib.

    Why: on this VM, urllib's HTTPS CONNECT through the egress proxy stalls
    indefinitely under guest systemd (every fetch hit the 20s timeout, while
    the identical request via curl -- and urllib from an agent shell -- took
    ~1.5s). curl honours the proxy env vars and its --max-time is a hard
    wall, so a stalled fetch fails fast instead of hanging a cycle.
    """
    url = f"{base_url}/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}"
    if end_time is not None:
        url += f"&endTime={int(end_time)}"
    try:
        proc = subprocess.run(
            ["curl", "-sS", "-A", USER_AGENT, "--max-time", str(int(timeout)), url],
            capture_output=True, timeout=timeout + 5, check=False)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise urllib.error.URLError(f"curl failed: {e}") from e
    if proc.returncode != 0:
        raise urllib.error.URLError(
            f"curl rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()[:200]}")
    raw = json.loads(proc.stdout.decode("utf-8"))
    return parse_klines(raw, symbol, interval)


def parse_klines(raw, symbol: str, interval: str) -> list[Candle]:
    """Parse a Binance klines payload into Candles.

    Binance error responses are JSON objects ({"code": ..., "msg": ...}),
    not arrays. Iterating one yields its string keys, which used to die
    as ``invalid literal for int() with base 10: 'c'`` (from "code") in
    the audit log -- 4 occurrences on 2026-12-11/12 -- hiding the actual
    API error. Validate the shape and surface code/msg instead.
    """
    if not isinstance(raw, list):
        if isinstance(raw, dict):
            raise urllib.error.URLError(
                f"binance error code={raw.get('code')} msg={raw.get('msg')}")
        raise urllib.error.URLError(
            f"unexpected klines payload type: {type(raw).__name__}")
    candles: list[Candle] = []
    for k in raw:
        if not isinstance(k, (list, tuple)) or len(k) < 9:
            raise urllib.error.URLError(
                f"malformed kline row: {str(k)[:120]}")
        candles.append(Candle(
            symbol=symbol, interval=interval,
            open_time=int(k[0]), open=float(k[1]), high=float(k[2]),
            low=float(k[3]), close=float(k[4]), volume=float(k[5]),
            close_time=int(k[6]), quote_volume=float(k[7]), trades=int(k[8]),
        ))
    return candles


def backfill_history(conn, cfg: dict, target_per_series: int,
                     page_limit: int = 1000) -> dict:
    """Page backwards (endTime) until each (symbol, interval) series holds at
    least `target_per_series` candles or the API runs out of history.

    Binance klines limit is capped at 1000 per request; older data is reached
    by passing endTime = (earliest stored open_time - 1). Idempotent: rows are
    insert-or-ignore, so re-running only fills gaps.
    """
    from . import db as dbmod
    summary: dict = {"target_per_series": target_per_series, "series": [],
                     "total_new": 0, "errors": []}
    for symbol in cfg["symbols"]:
        for interval in cfg["intervals"]:
            row = conn.execute(
                "SELECT COUNT(*) AS n, MIN(open_time) AS earliest FROM candles"
                " WHERE symbol=? AND interval=?", (symbol, interval)).fetchone()
            have = int(row["n"] or 0)
            earliest = row["earliest"]
            new_rows = 0
            pages = 0
            while have + new_rows < target_per_series:
                end_time = (int(earliest) - 1) if earliest is not None else None
                try:
                    page = fetch_klines(cfg["base_url"], symbol, interval,
                                        limit=page_limit, end_time=end_time)
                except (urllib.error.URLError, TimeoutError, ValueError) as e:
                    summary["errors"].append(f"{symbol}/{interval}: {e}")
                    dbmod.audit(conn, "collect_error", symbol, interval, str(e))
                    break
                pages += 1
                if not page:
                    break  # no older history available
                added = dbmod.upsert_candles(conn, page)
                new_rows += added
                earliest = page[0].open_time
                if added == 0 and len(page) < page_limit:
                    break
                time.sleep(float(cfg.get("request_sleep_sec", 0.25)))
            total = conn.execute(
                "SELECT COUNT(*) AS n, MIN(open_time) AS mn, MAX(open_time) AS mx"
                " FROM candles WHERE symbol=? AND interval=?",
                (symbol, interval)).fetchone()
            summary["series"].append({
                "symbol": symbol, "interval": interval, "pages": pages,
                "new_rows": new_rows, "total": int(total["n"]),
                "earliest_open_time": total["mn"], "latest_open_time": total["mx"]})
            summary["total_new"] += new_rows
            dbmod.audit(conn, "backfill", symbol, interval,
                        f"pages={pages} new={new_rows} total={total['n']}",
                        {"pages": pages, "new": new_rows, "total": int(total["n"])})
    return summary


def collect_all(conn, cfg: dict, intervals: list[str] | None = None,
                now_ms: int | None = None) -> dict:
    """Fetch every (symbol, interval) pair; audit the run. Returns summary.

    `intervals` overrides cfg["intervals"] (the runner passes the union
    of config intervals and per-strategy intervals, e.g. D's 1d).

    Request-weight reduction (cycle #13): Binance spot klines weight is
    a flat 2 per request regardless of limit, so weight is cut by
    making fewer requests, not by lowering the limit. A series whose
    latest stored bar is still forming (close_time > now) is skipped:
    upsert_candles is INSERT OR IGNORE, so re-fetching could add zero
    new rows (the forming bar is already stored and never updated),
    making the skip behaviour-identical for stored data. In practice
    15m is fetched every cycle, 1h hourly, 1d daily (~7.6 of 18
    requests per 15-minute cycle). A failed boundary fetch self-heals:
    the forming bar stays unstored, so the next cycle retries."""
    from . import db as dbmod
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    total_new, total_fetched, errors, skipped_fresh = 0, 0, [], 0
    for symbol in cfg["symbols"]:
        for interval in (intervals or cfg["intervals"]):
            row = conn.execute(
                "SELECT MAX(close_time) FROM candles"
                " WHERE symbol=? AND interval=?",
                (symbol, interval)).fetchone()
            latest_close = row[0] if row else None
            if latest_close is not None and int(latest_close) > now_ms:
                skipped_fresh += 1
                dbmod.audit(conn, "collect_skip", symbol, interval,
                            "forming_bar_already_stored",
                            {"latest_close_time": int(latest_close),
                             "now_ms": now_ms})
                continue
            try:
                candles = fetch_klines(cfg["base_url"], symbol, interval,
                                       int(cfg.get("klines_limit", 200)))
            except (urllib.error.URLError, TimeoutError, ValueError) as e:
                errors.append(f"{symbol}/{interval}: {e}")
                dbmod.audit(conn, "collect_error", symbol, interval, str(e))
                continue
            new = dbmod.upsert_candles(conn, candles)
            total_new += new
            total_fetched += len(candles)
            dbmod.audit(conn, "collect", symbol, interval,
                        f"fetched={len(candles)} new={new}",
                        {"fetched": len(candles), "new": new})
            time.sleep(float(cfg.get("request_sleep_sec", 0.25)))  # be polite / rate limits
    return {"fetched": total_fetched, "new_rows": total_new,
            "errors": errors, "skipped_fresh": skipped_fresh}
