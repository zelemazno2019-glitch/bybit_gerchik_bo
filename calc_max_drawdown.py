# Python
import sqlite3

DB_PATH = "marketdata.sqlite"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute(
    """
SELECT return_pct
FROM macd_trade_results
WHERE timeframe = 240
ORDER BY entry_ts
"""
)

rows = cur.fetchall()

equity = 100.0
peak = equity
max_dd = 0.0

for (r,) in rows:
    equity *= 1 + r
    peak = max(peak, equity)
    dd = (equity - peak) / peak
    max_dd = min(max_dd, dd)

conn.close()

print(f"Max Drawdown: {max_dd * 100:.2f}%")
