# Python
import sqlite3

DB_PATH = "marketdata.sqlite"


def side_from_trend(trend: str) -> str:
    return "LONG" if trend == "UP" else "SHORT"


def simulate_trade_1m(candles_1m, side: str, entry: float, sl: float, tp: float):
    for o, h, l, c in candles_1m:  # noqa: E741
        if side == "LONG":
            if l <= sl:
                return "loss"
            if h >= tp:
                return "win"
        else:  # SHORT
            if h >= sl:
                return "loss"
            if l <= tp:
                return "win"
    return "no_hit"


def main():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    trades = cur.execute(
        """
        SELECT id, symbol, trend, entry, sl, tp, entry_fill_ts, exit_ts, status, exit_reason
        FROM signals
        WHERE status IN ('win','loss')
        ORDER BY entry_fill_ts
    """
    ).fetchall()

    q_candles = """
        SELECT open, high, low, close
        FROM candles_1m
        WHERE symbol = ? AND ts BETWEEN ? AND ?
        ORDER BY ts ASC
    """

    mism = []
    for sid, symbol, trend, entry, sl, tp, t0, t1, status_db, exit_reason in trades:
        side = side_from_trend(trend)
        candles = cur.execute(q_candles, (symbol, int(t0), int(t1))).fetchall()
        sim = simulate_trade_1m(candles, side, float(entry), float(sl), float(tp))
        if sim != status_db:
            mism.append(
                (
                    sid,
                    symbol,
                    trend,
                    status_db,
                    sim,
                    exit_reason,
                    float(entry),
                    float(sl),
                    float(tp),
                    int(t0),
                    int(t1),
                )
            )

    print("mismatches:", len(mism))
    for row in mism[:50]:
        print(row)

    con.close()


if __name__ == "__main__":
    main()
