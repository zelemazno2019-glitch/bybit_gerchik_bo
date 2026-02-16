# Python
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("marketdata.sqlite")


def fmt(ts):
    return datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()


def main():
    conn = sqlite3.connect(str(DB))
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), MAX(ts) FROM candles_1m WHERE symbol='NXPCUSDT'")
        cnt, mx = cur.fetchone()
        print("NXPCUSDT 1m rows:", cnt)
        print("last ts:", mx, fmt(mx) if mx else None)

        cur.execute("SELECT COUNT(*), MAX(ts) FROM candles_1m")
        cnt2, mx2 = cur.fetchone()
        print("ALL 1m rows:", cnt2)
        print("last ts:", mx2, fmt(mx2) if mx2 else None)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
