# Python
import sqlite3
from pathlib import Path

DB = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"

def q(sql, params=()):
    with sqlite3.connect(DB) as conn:
        return conn.execute(sql, params).fetchall()

print("DB exists:", Path(DB).exists())

print("\nStatuses last 24h:")
rows = q("""
SELECT status, COUNT(*)
FROM signals
WHERE created_ts_utc >= datetime('now','-1 day')
GROUP BY status
ORDER BY COUNT(*) DESC
""")
for status, cnt in rows:
    print(f"  {status:14} {cnt}")

print("\nLast 20 signals:")
rows = q("""
SELECT created_ts_utc, symbol, trend, entry_mode, status
FROM signals
ORDER BY created_ts_utc DESC
LIMIT 20
""")
for r in rows:
    print("  ", r)

print("\nLast 20 raw_text prefixes:")
rows = q("""
SELECT created_ts_utc, symbol, status, substr(raw_text, 1, 120)
FROM signals
ORDER BY created_ts_utc DESC
LIMIT 20
""")
for r in rows:
    print("  ", r[0], r[1], r[2], " | ", r[3].replace("\n"," "))