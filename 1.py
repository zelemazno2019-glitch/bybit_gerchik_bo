# Python
from datetime import datetime, timezone
from db import get_conn


def utc_day_bounds_ms():
    now = datetime.now(timezone.utc)
    start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    end = start.replace(hour=23, minute=59, second=59, microsecond=999000)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


day_start, day_end = utc_day_bounds_ms()

conn = get_conn()
cur = conn.cursor()

cur.execute(
    "SELECT COUNT(*) FROM signals WHERE signal_candle_ts BETWEEN ? AND ?",
    (day_start, day_end),
)
print("signals today UTC (no filter):", cur.fetchone()[0])

cur.execute(
    "SELECT id, symbol, trend, signal_candle_ts, created_ts_utc, raw_text "
    "FROM signals ORDER BY signal_candle_ts DESC LIMIT 5"
)
rows = cur.fetchall()

print("\nlast 5 signals:")
for r in rows:
    _id, sym, tr, ts, created, raw = r
    print(_id, sym, tr, ts, created)
    raw = raw or ""
    print("raw_text:", raw[:140].replace("\n", " "))
    print("---")

conn.close()
