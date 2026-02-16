# Python
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("marketdata.sqlite")


def main():
    now = datetime.now(timezone.utc)
    day_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    day_ms = int(day_start.timestamp() * 1000)

    conn = sqlite3.connect(str(DB))
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*) FROM signals WHERE signal_candle_ts >= ?", (day_ms,)
        )
        n = cur.fetchone()[0]
        print("signals today (UTC):", n)

        cur.execute(
            """
            SELECT id, symbol, trend, signal_candle_ts, status
            FROM signals
            WHERE signal_candle_ts >= ?
            ORDER BY signal_candle_ts DESC
            LIMIT 10
        """,
            (day_ms,),
        )
        rows = cur.fetchall()
        for r in rows:
            print(r)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
