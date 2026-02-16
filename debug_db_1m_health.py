# Python
import sqlite3
import time
from datetime import datetime, timezone

DB_PATH = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"
ONE_MIN_MS = 60_000


def utc_ms_to_str(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def table_info(conn, table: str):
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table})")
    return cur.fetchall()


def list_tables(conn):
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    return [r[0] for r in cur.fetchall()]


def has_cols(cols, required):
    s = {c.lower() for c in cols}
    return all(r.lower() in s for r in required)


def detect_candle_tables(conn):
    """
    Heuristic: tables that look like candle storage:
      - have 'symbol'
      - have 'ts' or 'timestamp'
      - have open/high/low/close columns (o/h/l/c or open/high/low/close)
    """
    candidates = []
    for t in list_tables(conn):
        info = table_info(conn, t)
        cols = [row[1] for row in info]  # name
        if not cols:
            continue

        if "symbol" not in [c.lower() for c in cols]:
            continue

        has_ts = ("ts" in [c.lower() for c in cols]) or (
            "timestamp" in [c.lower() for c in cols]
        )
        if not has_ts:
            continue

        # allow both naming styles
        ohlc_ok = has_cols(cols, ["open", "high", "low", "close"]) or has_cols(
            cols, ["o", "h", "l", "c"]
        )
        if not ohlc_ok:
            continue

        candidates.append((t, cols))
    return candidates


def pick_ts_col(cols):
    lower = [c.lower() for c in cols]
    if "ts" in lower:
        return cols[lower.index("ts")]
    if "timestamp" in lower:
        return cols[lower.index("timestamp")]
    return None


def pick_symbol_col(cols):
    lower = [c.lower() for c in cols]
    if "symbol" in lower:
        return cols[lower.index("symbol")]
    return None


def pick_tf_col(cols):
    # optional: timeframe/minutes/interval
    for name in cols:
        if name.lower() in {"timeframe", "tf", "interval", "minutes"}:
            return name
    return None


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        cur = conn.cursor()
        cur.execute("PRAGMA database_list")
        print("DB:", cur.fetchall())
        cur.execute("PRAGMA journal_mode")
        print("journal_mode:", cur.fetchone()[0])
        cur.execute("PRAGMA busy_timeout = 3000")
        cur.execute("PRAGMA synchronous")
        print("synchronous:", cur.fetchone()[0])

        tables = detect_candle_tables(conn)
        if not tables:
            print("\nNo candle-like tables detected by heuristic.")
            print("All tables:", list_tables(conn))
            return

        print("\nCandle-like tables detected:")
        for t, cols in tables:
            print(f"  - {t}  (cols: {', '.join(cols)})")

        # Analyze each candidate
        now_ms = int(time.time() * 1000)
        print("\n=== Freshness check (max ts) ===")
        for t, cols in tables:
            ts_col = pick_ts_col(cols)
            sym_col = pick_symbol_col(cols)

            q = f"SELECT MAX({ts_col}) AS max_ts, COUNT(*) AS n FROM {t}"
            cur.execute(q)
            row = cur.fetchone()
            max_ts = row["max_ts"]
            n = row["n"]
            if max_ts is None:
                print(f"{t:20} rows={n:10}  max_ts=None")
                continue

            age_min = (now_ms - int(max_ts)) / 60_000
            print(
                f"{t:20} rows={n:10}  max_ts={max_ts} ({utc_ms_to_str(int(max_ts))}), age={age_min:.1f} min"
            )

            # show top symbols by recency
            q2 = f"""
                SELECT {sym_col} AS symbol, MAX({ts_col}) AS max_ts, COUNT(*) AS n
                FROM {t}
                GROUP BY {sym_col}
                ORDER BY max_ts DESC
                LIMIT 10
            """
            cur.execute(q2)
            top = cur.fetchall()
            print("   top10 by recency:")
            for r in top:
                age_m = (now_ms - int(r["max_ts"])) / 60_000
                print(
                    f"     {r['symbol']:14} max_ts={int(r['max_ts'])} age={age_m:6.1f}m rows={r['n']}"
                )

        # Gap check on the "best" table (most recent max_ts)
        best = None
        best_max = -1
        for t, cols in tables:
            ts_col = pick_ts_col(cols)
            cur.execute(f"SELECT MAX({ts_col}) AS max_ts FROM {t}")
            mx = cur.fetchone()["max_ts"]
            if mx is not None and int(mx) > best_max:
                best_max = int(mx)
                best = (t, cols)

        if best is None:
            return

        t, cols = best
        ts_col = pick_ts_col(cols)
        sym_col = pick_symbol_col(cols)

        print(f"\n=== Gap check on most-recent table: {t} ===")
        # choose a few symbols with newest data
        cur.execute(
            f"""
            SELECT {sym_col} AS symbol, MAX({ts_col}) AS max_ts
            FROM {t}
            GROUP BY {sym_col}
            ORDER BY max_ts DESC
            LIMIT 5
        """
        )
        syms = [r["symbol"] for r in cur.fetchall()]
        print("Symbols checked:", syms)

        # check last 6 hours per symbol for gaps
        window_ms = 6 * 60 * 60 * 1000
        since = now_ms - window_ms

        for s in syms:
            cur.execute(
                f"""
                SELECT {ts_col} AS ts
                FROM {t}
                WHERE {sym_col} = ? AND {ts_col} >= ?
                ORDER BY {ts_col} ASC
                """,
                (s, since),
            )
            ts_list = [int(r["ts"]) for r in cur.fetchall()]
            if len(ts_list) < 3:
                print(f"  {s:14} not enough rows in last 6h: {len(ts_list)}")
                continue

            gaps = 0
            biggest = 0
            for a, b in zip(ts_list, ts_list[1:]):
                diff = b - a
                if diff > ONE_MIN_MS:
                    gaps += 1
                    biggest = max(biggest, diff)

            age_min = (now_ms - ts_list[-1]) / 60_000
            print(
                f"  {s:14} rows_6h={len(ts_list):5} last_age={age_min:6.1f}m gaps={gaps:4} biggest_gap={biggest/60_000:.1f}m"
            )

    finally:
        conn.close()


if __name__ == "__main__":
    main()
