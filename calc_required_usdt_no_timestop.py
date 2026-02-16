# Python
import sqlite3
from datetime import datetime, timezone

from db import get_conn, get_candles_range

TAG = "WF_MACD_BB_EPS003_TS90"
MARGIN_PER_TRADE_USDT = 20.0

MAX_HORIZON_MS = 48 * 60 * 60 * 1000  # cap


def utc_day_bounds_ms(dt_utc: datetime):
    day = dt_utc.date()
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start.replace(hour=23, minute=59, second=59, microsecond=999000)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def fetch_today_signals(conn: sqlite3.Connection, day_start_ms: int, day_end_ms: int):
    cur = conn.cursor()
    sql = (
        "SELECT id, symbol, trend, entry, sl, tp, tp1, tp2, sl_be, "
        "signal_candle_ts, entry_fill_ts, status "
        "FROM signals "
        "WHERE signal_candle_ts BETWEEN ? AND ? "
        "AND (id LIKE ? OR raw_text LIKE ?) "
        "ORDER BY signal_candle_ts ASC"
    )
    like = f"%{TAG}%"
    cur.execute(sql, (day_start_ms, day_end_ms, like, like))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def simulate_exit_ts_no_timestop(conn, s: dict, now_ms: int):
    """
    Return exit_ts (ms) if SL/TP hit, else None (no_exit).
    Uses conservative rule: SL first if both in same 1m candle.
    """
    trend = s["trend"]
    sl = float(s["sl"])
    tp = s["tp"]

    entry_fill_ts = s["entry_fill_ts"]
    if entry_fill_ts is None:
        return None  # no entry -> not opened in reality

    if tp is None:
        return None

    entry_fill_ts = int(entry_fill_ts)
    scan_from = entry_fill_ts
    scan_to = min(now_ms, entry_fill_ts + MAX_HORIZON_MS)

    rows = get_candles_range(conn, s["symbol"], scan_from, scan_to)
    if not rows:
        return None

    tp_f = float(tp)

    for ts, o, h, l, c, v in rows:
        ts = int(ts)
        h = float(h)
        l = float(l)

        if trend == "UP":
            tp_hit = h >= tp_f
            sl_hit = l <= sl
        else:
            tp_hit = l <= tp_f
            sl_hit = h >= sl

        if tp_hit and sl_hit:
            return ts  # sl-first, но exit_ts один и тот же 1m — считаем закрытие здесь
        if sl_hit:
            return ts
        if tp_hit:
            return ts

    return None


def main():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    day_start_ms, day_end_ms = utc_day_bounds_ms(datetime.now(timezone.utc))

    conn = get_conn()
    try:
        signals = fetch_today_signals(conn, day_start_ms, day_end_ms)
        print(f"Today UTC signals (tag={TAG}): {len(signals)}")

        # Build intervals [entry_fill_ts, exit_ts_sim_or_now]
        intervals = []
        for s in signals:
            if s["entry_fill_ts"] is None:
                continue  # no entry -> no position

            start = int(s["entry_fill_ts"])
            exit_ts = simulate_exit_ts_no_timestop(conn, s, now_ms=now_ms)

            end = (
                exit_ts if exit_ts is not None else now_ms
            )  # hanging -> still open until now
            if end < start:
                end = start
            intervals.append((start, end, s["id"]))

        print(f"Filled entries today: {len(intervals)}")

        # Sweep line to find max concurrent
        events = []
        for start, end, _id in intervals:
            events.append((start, +1))
            events.append((end, -1))
        events.sort(key=lambda x: (x[0], -x[1]))  # start before end at same ts

        cur = 0
        max_conc = 0
        for ts, delta in events:
            cur += delta
            if cur > max_conc:
                max_conc = cur

        required_usdt = max_conc * MARGIN_PER_TRADE_USDT
        print("\n=== REQUIRED USDT (NO TIME-STOP) ===")
        print(f"max_concurrent_positions: {max_conc}")
        print(f"margin_per_trade_usdt: {MARGIN_PER_TRADE_USDT}")
        print(f"required_balance_usdt (approx): {required_usdt:.2f}")

        print("\nNote:")
        print("- no_exit сделки считаются открытыми до текущего времени (now)")
        print(
            "- если хочешь считать 'до конца дня', можно заменить now_ms на day_end_ms"
        )

    finally:
        conn.close()


if __name__ == "__main__":
    main()
