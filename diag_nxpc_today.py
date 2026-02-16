# Python
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("marketdata.sqlite")


def fmt_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def main():
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    try:
        now = datetime.now(timezone.utc)
        day_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        day_ms = int(day_start.timestamp() * 1000)

        sig = conn.execute(
            """
            SELECT id, symbol, trend, entry, sl, tp,
                   signal_candle_ts, status, entry_fill_ts, exit_ts, exit_reason
            FROM signals
            WHERE symbol='NXPCUSDT' AND signal_candle_ts >= ?
            ORDER BY signal_candle_ts DESC
            LIMIT 1
            """,
            (day_ms,),
        ).fetchone()

        if not sig:
            print("No NXPCUSDT signals today (UTC).")
            return

        sid = sig["id"]
        entry = float(sig["entry"])
        sl = float(sig["sl"])
        tp = float(sig["tp"])
        entry_fill_ts = sig["entry_fill_ts"]

        print(f"signal_id: {sid}")
        print(f"status: {sig['status']}  trend: {sig['trend']}")
        print(
            f"signal_candle_ts: {sig['signal_candle_ts']} ({fmt_ms(int(sig['signal_candle_ts']))})"
        )
        print(f"entry: {entry}  sl: {sl}  tp: {tp}")
        print(
            f"entry_fill_ts: {entry_fill_ts} ({fmt_ms(int(entry_fill_ts)) if entry_fill_ts else 'n/a'})"
        )
        print(f"exit_ts: {sig['exit_ts']}  exit_reason: {sig['exit_reason']}")
        print("-" * 80)

        if entry_fill_ts is None:
            print("Entry not filled yet -> no 1m path analysis.")
            return

        a = int(entry_fill_ts)
        b = a + 180 * 60 * 1000  # 180 min after entry

        rows = conn.execute(
            """
            SELECT ts, open, high, low, close
            FROM candles_1m
            WHERE symbol='NXPCUSDT' AND ts>=? AND ts<=?
            ORDER BY ts ASC
            """,
            (a, b),
        ).fetchall()

        if not rows:
            print("No 1m candles found after entry_fill_ts in DB.")
            return

        max_high = max(float(r["high"]) for r in rows)
        min_low = min(float(r["low"]) for r in rows)
        last_close = float(rows[-1]["close"])
        last_ts = int(rows[-1]["ts"])

        adverse_pct = (max_high - entry) / entry * 100.0  # against short
        favorable_pct = (entry - min_low) / entry * 100.0  # in favor of short

        print(f"1m rows analyzed: {len(rows)}")
        print(f"range: {fmt_ms(int(rows[0]['ts']))} -> {fmt_ms(last_ts)}")
        print(f"max_high_after_entry: {max_high}  ({adverse_pct:.3f}% against)")
        print(f"min_low_after_entry: {min_low}   ({favorable_pct:.3f}% in favor)")
        print(f"last_close: {last_close} at {fmt_ms(last_ts)}")

        sl_hit = max_high >= sl
        tp_hit = min_low <= tp

        print(f"SL hit by 1m high? {sl_hit}")
        print(f"TP hit by 1m low?  {tp_hit}")

        sl_hit_min = None
        tp_hit_min = None
        for r in rows:
            t = int(r["ts"])
            if sl_hit_min is None and float(r["high"]) >= sl:
                sl_hit_min = (t - a) // 60000
            if tp_hit_min is None and float(r["low"]) <= tp:
                tp_hit_min = (t - a) // 60000

        if sl_hit_min is not None:
            print(f"first SL touch minute: {sl_hit_min}m after entry")
        if tp_hit_min is not None:
            print(f"first TP touch minute: {tp_hit_min}m after entry")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
