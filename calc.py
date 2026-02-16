# Python
import sqlite3
from datetime import datetime, timezone

from db import get_conn, get_candles_range

TAG = "WF_MACD_BB_EPS003_TS90"

LEVERAGE = 20.0
NOTIONAL_PER_TRADE = 5.0  # USDT notional per position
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
    """
    Return exit_ts (ms) when TP or SL hits first (conservative SL-first in same candle),
    else None if neither hit until now/cap.
    """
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

        if tp_hit and sl_hit:
            return ts  # SL-first but same timestamp
        if sl_hit:
            return ts
        if tp_hit:
            return ts

    return None


def pnl_unrealized_usdt(
    trend: str, entry: float, price: float, notional_usdt: float
) -> float:
    """
    Linear USDT PnL approximation:
    qty ~= notional/entry
    pnl ~= (price-entry)*qty for long, (entry-price)*qty for short
    """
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

        # Build positions with open/close boundaries
        positions = []
        for s in signals:
            if s["entry_fill_ts"] is None:
                continue
            entry_fill_ts = int(s["entry_fill_ts"])
            exit_ts = simulate_exit_ts_no_timestop(conn, s, now_ms=now_ms)
            close_ts = exit_ts if exit_ts is not None else now_ms

            positions.append(
                {
                    "id": s["id"],
                    "symbol": s["symbol"],
                    "trend": s["trend"],
                    "entry": float(s["entry"]),
                    "open_ts": entry_fill_ts,
                    "close_ts": close_ts,
                }
            )

        print(f"Filled entries today: {len(positions)}")

        if not positions:
            print("No positions to simulate.")
            return

        # Determine simulation time grid
        t0 = min(p["open_ts"] for p in positions)
        t1 = max(p["close_ts"] for p in positions)

        # Preload 1m closes per symbol for [t0, t1]
        symbols = sorted(set(p["symbol"] for p in positions))
        closes_by_symbol = {}

        for sym in symbols:
            rows = get_candles_range(conn, sym, t0, t1)
            # map ts->close
            closes_by_symbol[sym] = {int(ts): float(c) for ts, o, h, l, c, v in rows}

        # Sweep minute by minute and compute total unrealized PnL across open positions
        worst_pnl = 0.0
        worst_ts = None
        max_conc = 0

        # For speed: group positions by symbol
        pos_by_symbol = {}
        for p in positions:
            pos_by_symbol.setdefault(p["symbol"], []).append(p)

        # Iterate timeline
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

            if total_pnl < worst_pnl:
                worst_pnl = total_pnl
                worst_ts = ts

            ts += ONE_MIN_MS

        margin_per_trade = NOTIONAL_PER_TRADE / LEVERAGE
        min_open_margin = max_conc * margin_per_trade

        # To "not get liquidated" in cross, equity should survive worst drawdown.
        # Approx minimal balance ignoring maintenance/fees:
        # balance >= open_margin + (-worst_pnl)
        min_balance_no_buffer = min_open_margin + (-worst_pnl)

        # add safety buffer
        buffer_mult = 1.3
        min_balance_buffered = min_balance_no_buffer * buffer_mult

        print("\n=== OPENING REQUIREMENTS ===")
        print(f"notional_per_trade: {NOTIONAL_PER_TRADE} USDT, leverage: x{LEVERAGE}")
        print(f"margin_per_trade ~= {margin_per_trade:.4f} USDT")
        print(f"max_concurrent_positions (sim): {max_conc}")
        print(f"min_margin_to_open_all (approx): {min_open_margin:.4f} USDT")

        print("\n=== CROSS 'NO LIQ' ESTIMATE (from today's worst unrealized PnL) ===")
        print(f"worst_total_unrealized_pnl: {worst_pnl:.4f} USDT at ts={worst_ts}")
        print(
            f"min_balance_no_buffer ~= open_margin + abs(worst_pnl) = {min_balance_no_buffer:.4f} USDT"
        )
        print(
            f"min_balance_with_{int((buffer_mult-1)*100)}%_buffer ~= {min_balance_buffered:.4f} USDT"
        )

        print("\nNotes:")
        print(
            "- Это приближение: комиссии, funding, maintenance margin Bybit не учтены."
        )
        print(
            "- Если хочешь точнее: добавим комиссии taker/maker и грубый maintenance margin."
        )
        print("- no_exit позиции считаются открытыми до now (как и раньше).")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
