import logging
import random
import sqlite3
import time
from typing import Optional, Tuple

from db import get_candles_range, get_conn, upsert_signal_stats, get_candle_1m

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")

ONE_MIN_MS = 60_000

TIME_STOP_MINUTES = 1440  # 24h, как в твоём тесте
TIME_STOP_MS = TIME_STOP_MINUTES * 60 * 1000


# ------------------------- utils -------------------------

def _is_locked(e: Exception) -> bool:
    s = str(e).lower()
    return "locked" in s or "busy" in s

def commit_with_retry(conn, retries: int = 10, base_sleep_s: float = 0.12) -> None:
    last = None
    for attempt in range(1, retries + 1):
        try:
            conn.commit()
            return
        except Exception as e:
            last = e
            if not _is_locked(e) or attempt == retries:
                raise
            time.sleep(base_sleep_s * (2 ** (attempt - 1)) + random.random() * 0.05)
    raise last


def update_signal(conn: sqlite3.Connection, signal_id: str, **fields) -> None:
    if not fields:
        return
    sets = ", ".join([f"{k}=?" for k in fields.keys()])
    params = list(fields.values()) + [signal_id]
    conn.execute(f"UPDATE signals SET {sets} WHERE id=?", params)


def get_signal_by_id(conn: sqlite3.Connection, signal_id: str) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT * FROM signals WHERE id=? LIMIT 1", (signal_id,))
    row = cur.fetchone()
    if not row:
        return {}
    keys = [d[0] for d in cur.description]
    return dict(zip(keys, row))


# ------------------------- direction / prices -------------------------

def side_from_trend_reversed(trend: str) -> str:
    """
    РЕВЕРС как в твоём тесте:
    trend=UP -> SHORT
    trend=DOWN -> LONG
    """
    t = (trend or "").upper()
    if t == "UP":
        return "SHORT"
    if t == "DOWN":
        return "LONG"
    return "UNKNOWN"


def calc_sl_tp(entry: float, side: str) -> Tuple[Optional[float], Optional[float]]:
    """TP=3%, SL=1%"""
    if side == "LONG":
        return entry * 0.99, entry * 1.03
    if side == "SHORT":
        return entry * 1.01, entry * 0.97
    return None, None


# ------------------------- stats -------------------------

def compute_and_store_stats(conn: sqlite3.Connection, signal_row: dict) -> None:
    if not signal_row:
        return

    entry_fill_ts = signal_row.get("entry_fill_ts")
    exit_ts = signal_row.get("exit_ts")
    if entry_fill_ts is None or exit_ts is None:
        return

    signal_id = signal_row["id"]
    symbol = signal_row["symbol"]
    trend = signal_row["trend"]
    entry = float(signal_row["entry"])
    sl = float(signal_row["sl"])
    exit_reason = (signal_row.get("exit_reason") or "").lower()

    rows = get_candles_range(conn, symbol, int(entry_fill_ts), int(exit_ts))
    if not rows:
        return

    min_low = min(r[3] for r in rows)
    max_high = max(r[2] for r in rows)

    risk = abs(entry - sl)
    if risk <= 0:
        return

    side = side_from_trend_reversed(trend)
    if side == "SHORT":
        mfe = entry - min_low
        mae = max_high - entry
    else:  # LONG
        mfe = max_high - entry
        mae = entry - min_low

    exit_price = None
    if "time_stop" in exit_reason:
        candle = get_candle_1m(conn, symbol, int(exit_ts))
        if candle:
            exit_price = float(candle[4])

    upsert_signal_stats(
        conn,
        {
            "signal_id": signal_id,
            "entry_fill_price": entry,
            "exit_price": exit_price,
            "bars_to_entry": 0,
            "bars_in_trade": int((int(exit_ts) - int(entry_fill_ts)) // ONE_MIN_MS),
            "mfe": mfe,
            "mae": mae,
            "mfe_r": (mfe / risk) if risk else None,
            "mae_r": (mae / risk) if risk else None,
            "tp1_reached": 0,
            "tp2_reached": 0,
            "tp_reached": 1 if (signal_row.get("exit_reason") == "tp_hit") else 0,
            "min_low": min_low,
            "max_high": max_high,
            "calc_ts": int(time.time() * 1000),
        },
    )


# ------------------------- DB fetch -------------------------

def fetch_trackable_signals(conn: sqlite3.Connection, limit: int = 2000):
    """
    Берём всё, что еще не закрыто win/loss/expired.
    pending_entry тоже берём — мы его активируем сразу.
    """
    cur = conn.cursor()
    cur.execute(
        """
        SELECT
            id, symbol, trend,
            signal_candle_ts,
            status,
            entry_fill_ts,
            entry, sl, tp
        FROM signals
        WHERE COALESCE(status,'') NOT IN ('win','loss','expired')
        ORDER BY signal_candle_ts ASC
        LIMIT ?
        """,
        (limit,),
    )
    return cur.fetchall()


# ------------------------- core logic -------------------------

def activate_if_needed(conn: sqlite3.Connection, signal_id: str, trend: str, sig_ts: int) -> Optional[dict]:
    """
    Активируем сделку СРАЗУ по цене entry, которая уже записана из CSV/сигнала.
    НЕ ждём свечу.
    """
    sig = get_signal_by_id(conn, signal_id)
    if not sig:
        return None

    if sig.get("status") in ("win", "loss", "expired"):
        return sig
    if sig.get("status") == "active" and sig.get("entry_fill_ts") is not None:
        return sig

    entry = sig.get("entry")
    if entry is None:
        # entry не пришёл — активировать нельзя, иначе не посчитаем SL/TP
        return sig

    try:
        entry = float(entry)
    except Exception:
        return sig

    side = side_from_trend_reversed(trend)
    sl, tp = calc_sl_tp(entry, side)
    if side == "UNKNOWN" or sl is None or tp is None:
        update_signal(conn, signal_id, status="expired", exit_ts=int(time.time() * 1000), exit_reason="unknown_trend")
        return get_signal_by_id(conn, signal_id)

    update_signal(
        conn,
        signal_id,
        status="active",
        # entry оставляем как есть (из сигнала)
        sl=float(sl),
        tp=float(tp),
        entry_fill_ts=int(sig_ts),
        exit_ts=None,
        exit_reason=None,
        # отключаем FBR поля
        tp1=None,
        tp2=None,
        sl_be=0,
        tp1_hit=0,
        tp1_hit_ts=None,
    )
    return get_signal_by_id(conn, signal_id)


def process_active_from_entry(conn: sqlite3.Connection, sig: dict, now_ms: int) -> None:
    signal_id = sig["id"]
    symbol = sig["symbol"]
    trend = sig["trend"]

    entry_fill_ts = sig.get("entry_fill_ts")
    if entry_fill_ts is None:
        return

    entry = float(sig["entry"])
    sl = float(sig["sl"])
    tp = float(sig["tp"])

    side = side_from_trend_reversed(trend)
    if side == "UNKNOWN":
        update_signal(conn, signal_id, status="expired", exit_ts=now_ms, exit_reason="unknown_trend")
        compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))
        return

    end_ts = min(int(now_ms), int(entry_fill_ts + TIME_STOP_MS))
    rows = get_candles_range(conn, symbol, int(entry_fill_ts), int(end_ts))
    if not rows:
        return

    for ts, o, h, l, c, v in rows:
        ts = int(ts)
        h = float(h)
        l = float(l)

        if side == "LONG":
            if h >= tp:
                update_signal(conn, signal_id, status="win", exit_ts=ts, exit_reason="tp_hit")
                compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))
                return
            if l <= sl:
                update_signal(conn, signal_id, status="loss", exit_ts=ts, exit_reason="sl_hit")
                compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))
                return
        else:  # SHORT
            if l <= tp:
                update_signal(conn, signal_id, status="win", exit_ts=ts, exit_reason="tp_hit")
                compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))
                return
            if h >= sl:
                update_signal(conn, signal_id, status="loss", exit_ts=ts, exit_reason="sl_hit")
                compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))
                return

    if now_ms >= int(entry_fill_ts + TIME_STOP_MS):
        update_signal(
            conn,
            signal_id,
            status="expired",
            exit_ts=int(entry_fill_ts + TIME_STOP_MS),
            exit_reason="time_stop_24h",
        )
        compute_and_store_stats(conn, get_signal_by_id(conn, signal_id))


# ------------------------- main loop -------------------------

def main():
    logging.info("Signal tracker started (instant-entry via signals.entry, TP=3%, SL=1%, BE=OFF)")
    last_minute = 0

    while True:
        now_ms = int(time.time() * 1000)
        conn = get_conn()
        processed = 0

        try:
            rows = fetch_trackable_signals(conn)
            for r in rows:
                processed += 1
                (signal_id, symbol, trend, sig_ts, status, entry_fill_ts, entry, sl, tp) = r

                if sig_ts is None:
                    update_signal(conn, signal_id, status="expired", exit_ts=now_ms, exit_reason="missing_signal_candle_ts")
                    continue

                sig_ts = int(sig_ts)

                # 1) Активируем сразу по entry из сигнала
                sig = activate_if_needed(conn, signal_id, trend, sig_ts)
                if not sig:
                    continue

                # 2) Если активен — трекаем
                if sig.get("status") == "active":
                    process_active_from_entry(conn, sig, now_ms)

            commit_with_retry(conn)

        finally:
            conn.close()

        minute = int(time.time() // 60)
        if minute != last_minute:
            last_minute = minute
            logging.info(f"tracker alive | processed={processed}")

        time.sleep(10)


if __name__ == "__main__":
    main()