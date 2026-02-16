# Python
# candle_archiver.py  (ПОЛНОСТЬЮ ЗАМЕНИ ФАЙЛ ЭТИМ КОДОМ)
import logging
import random
import sqlite3
import time
import traceback
from typing import Any, List, Sequence, Tuple

from bybit_api import get_candles
from config import WATCHLIST
from db import get_conn, get_last_candle_ts

print("[BOOT] candle_archiver.py reached after imports", flush=True)
logging.basicConfig(
    level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s"
)

ONE_MIN_MS = 60_000

BATCH_LIMIT = 1000
REQUEST_SLEEP = 0.12
SYMBOL_SLEEP = 0.05
LOOP_SLEEP = 15
MAX_PAGES_PER_SYMBOL = 50


def _to_ts_ms(x: Any) -> int:
    ts = int(float(x))
    if ts < 10_000_000_000:
        ts *= 1000
    return ts


def _parse_candle(item: Any) -> Tuple[int, float, float, float, float, float]:
    if isinstance(item, dict):
        ts_val = (
            item.get("ts")
            or item.get("start")
            or item.get("startTime")
            or item.get("timestamp")
        )
        if ts_val is None:
            raise ValueError(f"Bad candle dict (no ts): {item}")
        ts = _to_ts_ms(ts_val)
        o = float(item["open"])
        h = float(item["high"])
        lo = float(item["low"])
        c = float(item["close"])
        v_raw = item.get("volume", item.get("vol"))
        if v_raw is None:
            raise ValueError(f"Bad candle dict (no volume/vol): {item}")
        v = float(v_raw)
        return ts, o, h, lo, c, v

    if isinstance(item, (list, tuple)):
        if len(item) < 6:
            raise ValueError(f"Bad candle row (len<6): {item}")
        ts = _to_ts_ms(item[0])
        o = float(item[1])
        h = float(item[2])
        lo = float(item[3])
        c = float(item[4])
        v = float(item[5])
        return ts, o, h, lo, c, v

    raise TypeError(f"Unsupported candle item type: {type(item)}")


def _extract_ts(item: Any) -> int:
    if isinstance(item, dict):
        ts_val = (
            item.get("ts")
            or item.get("start")
            or item.get("startTime")
            or item.get("timestamp")
        )
        if ts_val is None:
            raise ValueError(f"No ts in candle: {item}")
        return _to_ts_ms(ts_val)
    if isinstance(item, (list, tuple)):
        if not item:
            raise ValueError(f"Empty candle row: {item}")
        return _to_ts_ms(item[0])
    raise TypeError(f"Unsupported candle type: {type(item)}")


def _extract_range_ts(raw: Sequence[Any]) -> Tuple[int, int]:
    return _extract_ts(raw[0]), _extract_ts(raw[-1])


def _is_locked(e: Exception) -> bool:
    s = str(e).lower()
    return (
        ("database is locked" in s)
        or ("database table is locked" in s)
        or ("locked" in s)
    )


def upsert_candles(conn: sqlite3.Connection, symbol: str, raw: Sequence[Any]) -> int:
    if not raw:
        return 0

    rows: List[Tuple[str, int, float, float, float, float, float]] = []
    for item in raw:
        ts, o, h, lo, c, v = _parse_candle(item)
        rows.append((symbol, ts, o, h, lo, c, v))

    sql = """
    INSERT INTO candles_1m (symbol, ts, open, high, low, close, volume)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(symbol, ts) DO UPDATE SET
        open   = excluded.open,
        high   = excluded.high,
        low    = excluded.low,
        close  = excluded.close,
        volume = excluded.volume
    """

    conn.execute("BEGIN IMMEDIATE;")
    try:
        conn.executemany(sql, rows)
        conn.execute("COMMIT;")
        return len(rows)
    except Exception:
        try:
            conn.execute("ROLLBACK;")
        except Exception:
            pass
        raise


def upsert_candles_with_retry(
    conn: sqlite3.Connection,
    symbol: str,
    raw: Sequence[Any],
    retries: int = 10,
    base_sleep_s: float = 0.12,
) -> int:
    last = None
    for attempt in range(1, retries + 1):
        try:
            return upsert_candles(conn, symbol, raw)
        except sqlite3.OperationalError as e:
            last = e
            if (not _is_locked(e)) or attempt == retries:
                raise
            time.sleep(base_sleep_s * (2 ** (attempt - 1)) + random.random() * 0.05)
    raise last


def archive_symbol(symbol: str) -> None:
    conn = get_conn()
    try:
        last_ts = get_last_candle_ts(conn, symbol)

        if last_ts is None:
            raw = get_candles(symbol, timeframe="1", limit=BATCH_LIMIT)
            if raw:
                upsert_candles_with_retry(conn, symbol, raw)
                a, b = _extract_range_ts(raw)
                logging.info(
                    f"{symbol}: initial insert {len(raw)} 1m candles [{a}..{b}]"
                )
            else:
                logging.info(f"{symbol}: initial fetch returned empty")
            return

        pages = 0
        while pages < MAX_PAGES_PER_SYMBOL:
            pages += 1

            start = int(last_ts) + ONE_MIN_MS
            raw = get_candles(symbol, timeframe="1", limit=BATCH_LIMIT, start_ms=start)
            time.sleep(REQUEST_SLEEP)

            if not raw:
                logging.info(f"{symbol}: no new candles (start={start})")
                break

            upsert_candles_with_retry(conn, symbol, raw)

            a, b = _extract_range_ts(raw)
            logging.info(f"{symbol}: page {pages} insert {len(raw)} candles [{a}..{b}]")

            last_ts = b
            if len(raw) < BATCH_LIMIT:
                break
    finally:
        conn.close()


def main() -> None:
    # init_db()
    logging.info("1m Candle Archiver started")

    while True:
        for sym in WATCHLIST:
            try:
                archive_symbol(sym)
            except Exception as e:
                logging.warning(
                    "%s: archiver error: %s\n%s", sym, e, traceback.format_exc()
                )
            time.sleep(SYMBOL_SLEEP)

        time.sleep(LOOP_SLEEP)


if __name__ == "__main__":
    main()
