# Python
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("marketdata.sqlite")
OUT = Path("nxpc_today_dump.txt")


def utc_day_start_ms():
    now = datetime.now(timezone.utc)
    start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    return int(start.timestamp() * 1000), start


def main():
    if not DB.exists():
        raise SystemExit(f"DB not found: {DB.resolve()}")

    day_ms, day_dt = utc_day_start_ms()

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    try:
        # 1) Сигналы NXPCUSDT за сегодня (UTC)
        sigs = conn.execute(
            """
            SELECT id, created_ts_utc, symbol, trend, entry_mode,
                   entry, sl, tp,
                   signal_candle_ts, status, entry_fill_ts, exit_ts, exit_reason,
                   raw_text
            FROM signals
            WHERE symbol = 'NXPCUSDT'
              AND COALESCE(signal_candle_ts, 0) >= ?
            ORDER BY signal_candle_ts ASC
            LIMIT 50
            """,
            (day_ms,),
        ).fetchall()

        lines = []
        lines.append(f"UTC day start: {day_dt.isoformat()}  ms={day_ms}")
        lines.append(f"DB: {DB.resolve()}")
        lines.append(f"signals_found: {len(sigs)}")
        lines.append("")

        for r in sigs:
            lines.append("=" * 90)
            lines.append(f"id: {r['id']}")
            for k in [
                "created_ts_utc",
                "trend",
                "entry_mode",
                "entry",
                "sl",
                "tp",
                "signal_candle_ts",
                "status",
                "entry_fill_ts",
                "exit_ts",
                "exit_reason",
            ]:
                lines.append(f"{k}: {r[k]}")
            raw = r["raw_text"] or ""
            lines.append("\nraw_text (first 1500 chars):")
            lines.append(raw[:1500])

            # 2) Если есть entry_fill_ts — выгрузим 1m свечи за 3 часа после входа
            if r["entry_fill_ts"] is not None:
                a = int(r["entry_fill_ts"])
                b = a + 3 * 60 * 60 * 1000
                rows = conn.execute(
                    """
                    SELECT ts, open, high, low, close, volume
                    FROM candles_1m
                    WHERE symbol='NXPCUSDT' AND ts>=? AND ts<=?
                    ORDER BY ts ASC
                    """,
                    (a, b),
                ).fetchall()
                lines.append(f"\n1m candles after entry_fill_ts (rows={len(rows)}):")
                for x in rows[:10]:
                    lines.append(str(dict(x)))
                if len(rows) > 20:
                    lines.append("...")
                for x in rows[-10:]:
                    lines.append(str(dict(x)))

            lines.append("")

        OUT.write_text("\n".join(lines), encoding="utf-8")
        print(f"OK: wrote {OUT.resolve()}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
