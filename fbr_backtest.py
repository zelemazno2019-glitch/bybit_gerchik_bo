# Python
import sqlite3

DB_PATH = "marketdata.sqlite"

CONFIRM_CLOSES = 2
BUFFER = 0.0
BE_BUFFER_PCT = 0.0  # выключено
SPLIT_PCT_TP1 = 0.6

TIME_STOP_MINUTES = 120
MOVE_SL_TO_BE_AFTER_TP1 = True


def simulate_fbr_on_window(
    candles, trend, level, entry_fill_ts, exit_ts, be_buffer_pct: float = 0.0
):
    """
    trend: 'UP'/'DOWN' — направление breakout в текущей стратегии
    level: уровень пробоя (берем entry из signals как proxy уровня)
    candles: список (ts, open, high, low, close) 1m отсортированный
    """
    if not candles:
        return {"result": "no_data"}

    swept = False
    sweep_extreme = None
    confirm_count = 0
    entry_price = None
    entry_ts = None

    # 1) Поиск sweep + 2 close подтверждения
    for ts, o, h, l, c in candles:  # noqa: E741
        ts = int(ts)

        if trend == "DOWN":
            if not swept:
                if l <= level - BUFFER:
                    swept = True
                    sweep_extreme = l
                    confirm_count = 0
                continue
            else:
                if l < sweep_extreme:
                    sweep_extreme = l

                if c >= level + BUFFER:
                    confirm_count += 1
                    if confirm_count >= CONFIRM_CLOSES:
                        entry_price = c
                        entry_ts = ts
                        break
                else:
                    confirm_count = 0

        else:  # trend == "UP"
            if not swept:
                if h >= level + BUFFER:
                    swept = True
                    sweep_extreme = h
                    confirm_count = 0
                continue
            else:
                if h > sweep_extreme:
                    sweep_extreme = h

                if c <= level - BUFFER:
                    confirm_count += 1
                    if confirm_count >= CONFIRM_CLOSES:
                        entry_price = c
                        entry_ts = ts
                        break
                else:
                    confirm_count = 0

    if entry_price is None:
        return {"result": "no_entry"}

    # 2) SL/TP по R
    if trend == "DOWN":
        side = "LONG"
        sl_initial = sweep_extreme - BUFFER
        R = entry_price - sl_initial
        if R <= 0:
            return {"result": "bad_R"}
        tp1 = entry_price + 1.0 * R
        tp2 = entry_price + 2.0 * R
    else:
        side = "SHORT"
        sl_initial = sweep_extreme + BUFFER
        R = sl_initial - entry_price
        if R <= 0:
            return {"result": "bad_R"}
        tp1 = entry_price - 1.0 * R
        tp2 = entry_price - 2.0 * R

    sl = sl_initial
    hit_tp1 = False
    pnl_R = 0.0

    # 3) Симуляция после входа, с time stop
    time_stop_ts = entry_ts + TIME_STOP_MINUTES * 60_000

    post = [
        (int(ts), o, h, l, c) for (ts, o, h, l, c) in candles if int(ts) >= entry_ts
    ]  # noqa: E741
    if not post:
        return {
            "result": "no_exit",
            "entry_ts": entry_ts,
            "entry": entry_price,
            "pnl_R": 0.0,
        }

    last_close = post[-1][4]

    for ts, o, h, l, c in post:  # noqa: E741
        # time stop: как только пересекли время — закрываем по close этой свечи
        if ts >= time_stop_ts:
            if side == "LONG":
                rem_R = (c - entry_price) / R
            else:
                rem_R = (entry_price - c) / R

            pnl_R_total = pnl_R + (1.0 - SPLIT_PCT_TP1) * rem_R
            return {
                "result": "time_stop",
                "entry_ts": entry_ts,
                "entry": entry_price,
                "sl": sl,
                "tp1": tp1,
                "tp2": tp2,
                "exit_ts": ts,
                "exit_reason": "time_stop",
                "pnl_R": pnl_R_total,
            }

        if side == "LONG":
            # SL (консервативно: если в свече и SL и TP — считаем SL первым)
            if l <= sl:
                return {
                    "result": "loss" if not hit_tp1 else "partial",
                    "entry_ts": entry_ts,
                    "entry": entry_price,
                    "sl": sl,
                    "tp1": tp1,
                    "tp2": tp2,
                    "exit_ts": ts,
                    "exit_reason": "sl_hit",
                    "pnl_R": (pnl_R - 1.0) if not hit_tp1 else pnl_R,
                }

            # TP1
            if (not hit_tp1) and (h >= tp1):
                hit_tp1 = True
                pnl_R += SPLIT_PCT_TP1 * 1.0
                if MOVE_SL_TO_BE_AFTER_TP1:
                    sl = entry_price * (1.0 + be_buffer_pct)

            # TP2
            if h >= tp2:
                pnl_R += (1.0 - SPLIT_PCT_TP1) * 2.0
                return {
                    "result": "win",
                    "entry_ts": entry_ts,
                    "entry": entry_price,
                    "sl": sl,
                    "tp1": tp1,
                    "tp2": tp2,
                    "exit_ts": ts,
                    "exit_reason": "tp2_hit",
                    "pnl_R": pnl_R,
                }

        else:  # SHORT
            if h >= sl:
                return {
                    "result": "loss" if not hit_tp1 else "partial",
                    "entry_ts": entry_ts,
                    "entry": entry_price,
                    "sl": sl,
                    "tp1": tp1,
                    "tp2": tp2,
                    "exit_ts": ts,
                    "exit_reason": "sl_hit",
                    "pnl_R": (pnl_R - 1.0) if not hit_tp1 else pnl_R,
                }

            # TP1
            if (not hit_tp1) and (l <= tp1):
                hit_tp1 = True
                pnl_R += SPLIT_PCT_TP1 * 1.0
                if MOVE_SL_TO_BE_AFTER_TP1:
                    sl = entry_price * (1.0 - be_buffer_pct)

            # TP2
            if l <= tp2:
                pnl_R += (1.0 - SPLIT_PCT_TP1) * 2.0
                return {
                    "result": "win",
                    "entry_ts": entry_ts,
                    "entry": entry_price,
                    "sl": sl,
                    "tp1": tp1,
                    "tp2": tp2,
                    "exit_ts": ts,
                    "exit_reason": "tp2_hit",
                    "pnl_R": pnl_R,
                }

        last_close = c

    # если свечи закончились раньше time stop — закрываем по последнему close
    if side == "LONG":
        rem_R = (last_close - entry_price) / R
    else:
        rem_R = (entry_price - last_close) / R

    pnl_R_total = pnl_R + (1.0 - SPLIT_PCT_TP1) * rem_R
    return {
        "result": "time_stop_eow",
        "entry_ts": entry_ts,
        "entry": entry_price,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "exit_ts": int(post[-1][0]),
        "exit_reason": "end_of_window",
        "pnl_R": pnl_R_total,
    }


# Python
def run_backtest(time_stop_minutes: int, be_buffer_pct: float):
    global TIME_STOP_MINUTES
    TIME_STOP_MINUTES = int(time_stop_minutes)

    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    trades = cur.execute(
        """
        SELECT id, symbol, trend, entry, entry_fill_ts, exit_ts, status
        FROM signals
        WHERE status IN ('win','loss')
        ORDER BY entry_fill_ts
        """
    ).fetchall()

    q_candles = """
        SELECT ts, open, high, low, close
        FROM candles_1m
        WHERE symbol = ? AND ts BETWEEN ? AND ?
        ORDER BY ts ASC
    """

    total = len(trades)
    stats = {
        "win": 0,
        "loss": 0,
        "partial": 0,
        "no_entry": 0,
        "no_exit": 0,
        "no_data": 0,
        "bad_R": 0,
        "time_stop": 0,
        "time_stop_eow": 0,
    }
    pnl_R_sum = 0.0

    for sid, symbol, trend, entry_level, t0, t1, status_db in trades:
        t0 = int(t0)
        t1 = int(t1)

        # ВАЖНО: расширяем окно свечей на time_stop_minutes
        t1_ext = t1 + int(time_stop_minutes) * 60_000

        candles = cur.execute(q_candles, (symbol, t0, t1_ext)).fetchall()
        out = simulate_fbr_on_window(
            candles, trend, float(entry_level), t0, t1, be_buffer_pct=be_buffer_pct
        )

        r = out["result"]
        pr = float(out.get("pnl_R", 0.0))

        stats[r] = stats.get(r, 0) + 1
        pnl_R_sum += pr

    con.close()

    avg = (pnl_R_sum / total) if total else 0.0
    return total, avg, stats


def main():
    processed = 0

    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    trades = cur.execute(
        """
        SELECT id, symbol, trend, entry, entry_fill_ts, exit_ts, status
        FROM signals
        WHERE status IN ('win','loss')
        ORDER BY entry_fill_ts
        """
    ).fetchall()

    q_candles = """
        SELECT ts, open, high, low, close
        FROM candles_1m
        WHERE symbol = ? AND ts BETWEEN ? AND ?
        ORDER BY ts ASC
    """

    total = len(trades)
    stats = {
        "win": 0,
        "loss": 0,
        "partial": 0,
        "no_entry": 0,
        "no_exit": 0,
        "no_data": 0,
        "bad_R": 0,
        "time_stop": 0,
        "time_stop_eow": 0,
    }
    pnl_R_sum = 0.0

    for sid, symbol, trend, entry_level, t0, t1, status_db in trades:
        t0 = int(t0)
        t1 = int(t1)
        processed += 1

        # расширяем окно свечей, чтобы time stop отрабатывал нормально
        t1_ext = t1 + TIME_STOP_MINUTES * 60_000

        candles = cur.execute(q_candles, (symbol, t0, t1_ext)).fetchall()

        out = simulate_fbr_on_window(
            candles, trend, float(entry_level), t0, t1, be_buffer_pct=BE_BUFFER_PCT
        )

        r = out["result"]
        pr = float(out.get("pnl_R", 0.0))

        stats[r] = stats.get(r, 0) + 1
        pnl_R_sum += pr

    con.close()

    print("processed:", processed)
    print("=== FBR backtest on existing trade windows ===")
    print("trades:", total)
    print("stats:", stats)
    if total:
        print(
            f"avg pnl_R per trade (including no_entry/no_exit as 0): {pnl_R_sum/total:.4f}"
        )


if __name__ == "__main__":
    main()
