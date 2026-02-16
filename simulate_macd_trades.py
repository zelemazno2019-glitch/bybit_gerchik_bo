# Python
import sqlite3
from typing import List, Dict

DB_PATH = "marketdata.sqlite"  # <-- проверь
TP_PCT = 0.03
SL_PCT = 0.01
MAX_HOLD_CANDLES = 10


def load_1m_after(conn, symbol: str, ts_from: int) -> List[Dict]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close
        FROM candles_1m
        WHERE symbol = ?
          AND ts > ?
        ORDER BY ts ASC
        """,
        (symbol, ts_from),
    )
    rows = cur.fetchall()
    return [
        {
            "ts": r[0],
            "open": r[1],
            "high": r[2],
            "low": r[3],
            "close": r[4],
        }
        for r in rows
    ]


def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute(
        """
        SELECT id, symbol, timeframe, signal_candle_ts, direction
        FROM macd_signals
        ORDER BY signal_candle_ts ASC
        """
    )
    signals = cur.fetchall()

    print(f"Simulating {len(signals)} signals")

    for sig_id, symbol, tf, sig_ts, direction in signals:
        trade_id = sig_id
        cur.execute(
            "SELECT 1 FROM macd_trade_results WHERE trade_id = ?",
            (trade_id,),
        )
        if cur.fetchone():
            continue

        candles = load_1m_after(conn, symbol, sig_ts)
        if not candles:
            continue

        entry_price = candles[0]["open"]

        if direction == "UP":
            tp = entry_price * (1 + TP_PCT)
            sl = entry_price * (1 - SL_PCT)
        else:
            tp = entry_price * (1 - TP_PCT)
            sl = entry_price * (1 + SL_PCT)

        result = "TIMEOUT"
        exit_price = candles[min(len(candles) - 1, MAX_HOLD_CANDLES * tf)]["close"]
        exit_ts = candles[min(len(candles) - 1, MAX_HOLD_CANDLES * tf)]["ts"]

        for i, c in enumerate(candles):
            if i > MAX_HOLD_CANDLES * tf:
                break

            if direction == "UP":
                if c["low"] <= sl:
                    result = "LOSS"
                    exit_price = sl
                    exit_ts = c["ts"]
                    break
                if c["high"] >= tp:
                    result = "WIN"
                    exit_price = tp
                    exit_ts = c["ts"]
                    break
            else:
                if c["high"] >= sl:
                    result = "LOSS"
                    exit_price = sl
                    exit_ts = c["ts"]
                    break
                if c["low"] <= tp:
                    result = "WIN"
                    exit_price = tp
                    exit_ts = c["ts"]
                    break

        ret = (
            (exit_price - entry_price) / entry_price
            if direction == "UP"
            else (entry_price - exit_price) / entry_price
        )

        cur.execute(
            """
            INSERT INTO macd_trade_results VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade_id,
                symbol,
                tf,
                direction,
                sig_ts,
                exit_ts,
                entry_price,
                exit_price,
                result,
                ret,
            ),
        )

    conn.commit()
    conn.close()
    print("✅ Simulation finished")


if __name__ == "__main__":
    main()
