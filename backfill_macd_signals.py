# Python
import sqlite3
from datetime import datetime, timezone
from typing import List, Dict

from indicators_cm_macd import cm_macd, macd_cross, macd_hist_state


DB_PATH = "trading.db"  # <-- проверь имя БД
TIMEFRAME = 15


def load_candles(conn: sqlite3.Connection, symbol: str, timeframe: int) -> List[Dict]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close, volume
        FROM candles
        WHERE symbol = ? AND timeframe = ?
        ORDER BY ts ASC
        """,
        (symbol, timeframe),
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


def get_symbols(conn: sqlite3.Connection) -> List[str]:
    cur = conn.cursor()
    cur.execute(
        "SELECT DISTINCT symbol FROM candles WHERE timeframe = ?",
        (TIMEFRAME,),
    )
    return [r[0] for r in cur.fetchall()]


def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    symbols = get_symbols(conn)
    print(f"Found symbols: {symbols}")

    for symbol in symbols:
        candles = load_candles(conn, symbol, TIMEFRAME)
        if len(candles) < 40:
            continue

        for i in range(30, len(candles)):
            c_prev = candles[:i]
            c_curr = candles[: i + 1]

            m1, s1, h1 = cm_macd(c_curr)
            m0, s0, h0 = cm_macd(c_prev)

            cross_up, cross_down = macd_cross(m0, s0, m1, s1)
            if not (cross_up or cross_down):
                continue

            direction = "UP" if cross_up else "DOWN"
            ts = candles[i]["ts"]

            hist_state = macd_hist_state(h0, h1)

            signal_id = f"{symbol}|{TIMEFRAME}|{ts}|MACD"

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
                    TIMEFRAME,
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
    print("✅ MACD backfill finished")


if __name__ == "__main__":
    main()
