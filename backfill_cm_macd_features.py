# Python
from datetime import datetime
from db import get_conn
from bybit_api import get_candles
from indicators_cm_macd import cm_macd, macd_cross, macd_hist_state

TIMEFRAME = 15
LOOKBACK = 120  # свечей достаточно

conn = get_conn()
cur = conn.cursor()

signals = cur.execute(
    """
SELECT id, symbol, signal_candle_ts
FROM signals
"""
).fetchall()

for signal_id, symbol, sig_ts in signals:
    candles = get_candles(symbol, TIMEFRAME, limit=LOOKBACK)
    if not candles:
        continue

    # берём свечи ДО сигнала
    candles = [c for c in candles if int(c["ts"]) <= sig_ts]
    if len(candles) < 50:
        continue

    m1, s1, h1 = cm_macd(candles)
    m0, s0, h0 = cm_macd(candles[:-1])

    cross_up, cross_down = macd_cross(m0, s0, m1, s1)
    hist_state = macd_hist_state(h0, h1)

    cur.execute(
        """
    UPDATE signal_features
    SET macd_cross_up = ?,
        macd_cross_down = ?,
        macd_hist_state = ?
    WHERE signal_id = ?
    """,
        (int(cross_up), int(cross_down), hist_state, signal_id),
    )

conn.commit()
conn.close()

print("✅ CM MACD features backfilled")
