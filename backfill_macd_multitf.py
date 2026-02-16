# Python
import sqlite3
from datetime import datetime, timezone
from typing import Dict, List

from indicators_cm_macd import cm_macd, macd_cross, macd_hist_state


DB_PATH = "marketdata.sqlite"  # <-- проверь имя БД
TIMEFRAMES = {
    15: 15,
    60: 60,
    240: 240,
    1440: 1440,
}


def load_1m_candles(conn: sqlite3.Connection, symbol: str) -> List[Dict]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close, volume
        FROM candles_1m
        WHERE symbol = ?
        ORDER BY ts ASC
        """,
        (symbol,),
    )

    rows = cur.fetchall()
    candles = []
    for r in rows:
        candles.append(
            {
                "ts": int(r[0]),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[5] or 0),
            }
        )
    return candles


def aggregate_tf(candles_1m: List[Dict], tf_min: int) -> List[Dict]:
    tf_ms = tf_min * 60 * 1000
    buckets: Dict[int, List[Dict]] = {}

    for c in candles_1m:
        bucket_ts = (c["ts"] // tf_ms) * tf_ms
        buckets.setdefault(bucket_ts, []).append(c)

    candles_tf = []
    for ts in sorted(buckets.keys()):
        group = buckets[ts]
        candles_tf.append(
            {
                "ts": ts,
                "open": group[0]["open"],
                "high": max(x["high"] for x in group),
                "low": min(x["low"] for x in group),
                "close": group[-1]["close"],
                "volume": sum(x["volume"] for x in group),
            }
        )

    return candles_tf


def get_symbols(conn: sqlite3.Connection) -> List[str]:
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT symbol FROM candles_1m")
    return [r[0] for r in cur.fetchall()]


def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    symbols = get_symbols(conn)
    print(f"Found symbols: {symbols}")

    for symbol in symbols:
        candles_1m = load_1m_candles(conn, symbol)
        if len(candles_1m) < 200:
            continue

        for tf, _ in TIMEFRAMES.items():
            candles_tf = aggregate_tf(candles_1m, tf)
            if len(candles_tf) < 40:
                continue

            for i in range(30, len(candles_tf)):
                c_prev = candles_tf[:i]
                c_curr = candles_tf[: i + 1]

                m1, s1, h1 = cm_macd(c_curr)
                m0, s0, h0 = cm_macd(c_prev)

                cross_up, cross_down = macd_cross(m0, s0, m1, s1)
                if not (cross_up or cross_down):
                    continue

                direction = "UP" if cross_up else "DOWN"
                ts = candles_tf[i]["ts"]
                hist_state = macd_hist_state(h0, h1)

                signal_id = f"{symbol}|{tf}|{ts}|MACD"

                cur.execute(
                    """
                    INSERT OR IGNORE INTO macd_signals (
                        id,
                        symbol,
                        timeframe,
                        signal_candle_ts,
                        direction,
                        macd,
                        macd_signal,
                        macd_hist,
                        macd_hist_state,
                        created_ts_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        signal_id,
                        symbol,
                        tf,
                        ts,
                        direction,
                        float(m1),
                        float(s1),
                        float(h1),
                        hist_state,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )

        conn.commit()
        print(f"{symbol}: done")

    conn.close()
    print("✅ MACD multi‑TF backfill finished")


if __name__ == "__main__":
    main()
