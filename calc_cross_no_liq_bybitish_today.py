# Python
import sqlite3
from datetime import datetime, timezone

from db import get_conn, get_candles_range

TAG = "WF_MACD_BB_EPS003_TS90"

LEVERAGE = 20.0
NOTIONAL_PER_TRADE = 5.0  # USDT notional
TAKER_FEE = 0.00055  # ~0.055% regular Bybit
MM_BUFFER_RATE = 0.005  # 0.5% of open notional as maintenance buffer (tunable)

MAX_HORIZON_MS = 48 * 60 * 60 * 1000
ONE_MIN_MS = 60_000


def utc_day_bounds_ms(dt_utc: datetime):
    day = dt_utc.date()
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start.replace(hour=23, minute=59, second=59, microsecond=999000)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def fetch_today_signals(conn: sqlite3.Connection, day_start_ms: int, day_end_ms: int):
    cur = conn.cursor()
    sql = (
        "SELECT id, symbol, trend, entry, sl, tp, signal_candle_ts, entry_fill_ts, raw_text "
        "FROM signals "
        "WHERE signal_candle_ts BETWEEN ? AND ? "
        "AND (id LIKE ? OR raw_text LIKE ?) "
        "ORDER BY signal_candle_ts ASC"
    )
    like = f"%{TAG}%"
    cur.execute(sql, (day_start_ms, day_end_ms, like, like))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def simulate_exit_ts_no_timestop(conn, s: dict, now_ms: int):
    trend = s["trend"]
    sl = float(s["sl"])
    tp = s["tp"]
    if tp is None:
        return None
    tp = float(tp)

    entry_fill_ts = s["entry_fill_ts"]
    if entry_fill_ts is None:
        return None

    entry_fill_ts = int(entry_fill_ts)
    scan_from = entry_fill_ts
    scan_to = min(now_ms, entry_fill_ts + MAX_HORIZON_MS)

    rows = get_candles_range(conn, s["symbol"], scan_from, scan_to)
    if not rows:
        return None

    for ts, o, h, l, c, v in rows:
        ts = int(ts)
        h = float(h)
        l = float(l)

        if trend == "UP":
            tp_hit = h >= tp
            sl_hit = l <= sl
        else:
            tp_hit = l <= tp
            sl_hit = h >= sl

        # conservative: if both hit in same candle, treat as exit here
        if tp_hit and sl_hit:
            return ts
        if sl_hit:
            return ts
        if tp_hit:
            return ts

    return None


def pnl_unrealized_usdt(
    trend: str, entry: float, price: float, notional_usdt: float
) -> float:
    qty = notional_usdt / entry
    if trend == "UP":
        return (price - entry) * qty
    else:
        return (entry - price) * qty


def main():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    day_start_ms, day_end_ms = utc_day_bounds_ms(datetime.now(timezone.utc))

    conn = get_conn()
    try:
        signals = fetch_today_signals(conn, day_start_ms, day_end_ms)
        print(f"Today UTC signals (tag={TAG}): {len(signals)}")

        positions = []
        for s in signals:
            if s["entry_fill_ts"] is None:
                continue

            open_ts = int(s["entry_fill_ts"])
            exit_ts = simulate_exit_ts_no_timestop(conn, s, now_ms=now_ms)
            close_ts = exit_ts if exit_ts is not None else now_ms

            positions.append(
                {
                    "id": s["id"],
                    "symbol": s["symbol"],
                    "trend": s["trend"],
                    "entry": float(s["entry"]),
                    "open_ts": open_ts,
                    "close_ts": close_ts,
                    "has_exit": exit_ts is not None,
                }
            )

        print(f"Filled entries today: {len(positions)}")
        if not positions:
            return

        t0 = min(p["open_ts"] for p in positions)
        t1 = max(p["close_ts"] for p in positions)

        symbols = sorted(set(p["symbol"] for p in positions))
        closes_by_symbol = {}
        for sym in symbols:
            rows = get_candles_range(conn, sym, t0, t1)
            closes_by_symbol[sym] = {int(ts): float(c) for ts, o, h, l, c, v in rows}

        pos_by_symbol = {}
        for p in positions:
            pos_by_symbol.setdefault(p["symbol"], []).append(p)

        # Sweep time: compute worst total unrealized pnl, max concurrent, max open notional
        worst_pnl = 0.0
        worst_ts = None
        max_conc = 0
        max_open_notional = 0.0

        ts = t0 - (t0 % ONE_MIN_MS)
        end = t1 - (t1 % ONE_MIN_MS)

        while ts <= end:
            total_pnl = 0.0
            conc = 0

            for sym, plist in pos_by_symbol.items():
                price = closes_by_symbol.get(sym, {}).get(ts)
                if price is None:
                    continue

                for p in plist:
                    if p["open_ts"] <= ts <= p["close_ts"]:
                        conc += 1
                        total_pnl += pnl_unrealized_usdt(
                            p["trend"], p["entry"], price, NOTIONAL_PER_TRADE
                        )

            if conc > max_conc:
                max_conc = conc
            open_notional = conc * NOTIONAL_PER_TRADE
            if open_notional > max_open_notional:
                max_open_notional = open_notional

            if total_pnl < worst_pnl:
                worst_pnl = total_pnl
                worst_ts = ts

            ts += ONE_MIN_MS

        margin_per_trade = NOTIONAL_PER_TRADE / LEVERAGE
        open_initial_margin = max_conc * margin_per_trade

        # Fees: taker on entry for all positions; taker on exit only for those that exited in simulation
        entry_fees = len(positions) * (NOTIONAL_PER_TRADE * TAKER_FEE)
        exit_fees = sum(1 for p in positions if p["has_exit"]) * (
            NOTIONAL_PER_TRADE * TAKER_FEE
        )
        total_fees = entry_fees + exit_fees

        # Maintenance buffer (approx)
        mm_buffer = max_open_notional * MM_BUFFER_RATE

        min_balance = open_initial_margin + (-worst_pnl) + total_fees + mm_buffer

        print("\n=== BYBIT-ISH ESTIMATE (cross, market/taker) ===")
        print(f"max_concurrent_positions: {max_conc}")
        print(f"max_open_notional: {max_open_notional:.2f} USDT")
        print(f"open_initial_margin: {open_initial_margin:.4f} USDT")

        print(f"worst_total_unrealized_pnl: {worst_pnl:.4f} USDT at ts={worst_ts}")

        print(f"taker_fee: {TAKER_FEE} (fraction)")
        print(f"entry_fees: {entry_fees:.6f} USDT")
        print(f"exit_fees (only where exited): {exit_fees:.6f} USDT")
        print(f"total_fees: {total_fees:.6f} USDT")

        print(f"mm_buffer_rate: {MM_BUFFER_RATE*100:.2f}%")
        print(f"mm_buffer: {mm_buffer:.6f} USDT")

        print("\n=== MIN BALANCE (approx) ===")
        print(
            f"min_balance ~= margin + abs(worst_pnl) + fees + mm_buffer = {min_balance:.4f} USDT"
        )

        # add extra practical buffer
        practical = min_balance * 2.0
        print(f"practical_safety_x2: {practical:.4f} USDT")

        print("\nNotes:")
        print("- Это всё ещё приближение, но ближе: комиссии учтены, есть MM буфер.")
        print("- Funding не учтён (на горизонте < 48h обычно небольшой).")
        print(
            "- Для 100% точности нужны MMR по каждому символу и точная формула Bybit."
        )

    finally:
        conn.close()


if __name__ == "__main__":
    main()
