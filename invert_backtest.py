# Python
import sqlite3

DB_PATH = "marketdata.sqlite"

def side_from_trend(trend: str) -> str:
    return "LONG" if trend == "UP" else "SHORT"

def invert_side(side: str) -> str:
    return "SHORT" if side == "LONG" else "LONG"

def simulate_trade_1m(candles_1m, side: str, entry: float, sl: float, tp: float) -> str:
    """
    Проверяем по 1m OHLC, что произошло раньше: SL или TP.
    Если в одной 1m свече задело и SL и TP — считаем SL first (консервативно).
    """
    for (o, h, l, c) in candles_1m:
        if side == "LONG":
            hit_sl = l <= sl
            hit_tp = h >= tp
            if hit_sl and hit_tp:
                return "loss"
            if hit_sl:
                return "loss"
            if hit_tp:
                return "win"
        else:  # SHORT
            hit_sl = h >= sl
            hit_tp = l <= tp
            if hit_sl and hit_tp:
                return "loss"
            if hit_sl:
                return "loss"
            if hit_tp:
                return "win"
    return "no_hit"

def inverted_levels(entry: float, sl: float, tp: float, orig_side: str):
    """
    Инвертируем сделку, сохраняя геометрию:
    R = расстояние от entry до SL
    T = расстояние от entry до TP
    """
    R = abs(entry - sl)
    T = abs(tp - entry)

    inv_side = invert_side(orig_side)

    if inv_side == "LONG":
        inv_sl = entry - R
        inv_tp = entry + T
    else:  # SHORT
        inv_sl = entry + R
        inv_tp = entry - T

    return inv_side, inv_sl, inv_tp

def main():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    trades = cur.execute("""
        SELECT id, symbol, trend, entry, sl, tp, entry_fill_ts, exit_ts, status
        FROM signals
        WHERE status IN ('win','loss')
        ORDER BY entry_fill_ts
    """).fetchall()

    total = len(trades)
    if total == 0:
        print("No closed trades (win/loss) found.")
        return

    q_candles = """
        SELECT open, high, low, close
        FROM candles_1m
        WHERE symbol = ? AND ts BETWEEN ? AND ?
        ORDER BY ts ASC
    """

    # Проверка соответствия симуляции и БД (должно стать почти идеально)
    match_ok = 0
    match_bad = 0
    match_nohit = 0
    ambiguous_count = 0

    # Оригинал (по симуляции)
    sim_orig_win = 0
    sim_orig_loss = 0
    sim_orig_nohit = 0

    # Инверсия
    inv_win = 0
    inv_loss = 0
    inv_nohit = 0

    for (sid, symbol, trend, entry, sl, tp, t0, t1, status_db) in trades:
        entry = float(entry)
        sl = float(sl)
        tp = float(tp)
        t0 = int(t0)
        t1 = int(t1)

        orig_side = side_from_trend(trend)

        candles = cur.execute(q_candles, (symbol, t0, t1)).fetchall()
        if not candles:
            # на твоих данных быть не должно, но пусть будет защита
            sim = "no_hit"
        else:
            # ambiguous detector (коснулись SL и TP в одной 1m)
            for (o, h, l, c) in candles:
                if orig_side == "LONG":
                    if l <= sl and h >= tp:
                        ambiguous_count += 1
                        break
                else:
                    if h >= sl and l <= tp:
                        ambiguous_count += 1
                        break

            sim = simulate_trade_1m(candles, orig_side, entry, sl, tp)

        # оригинал статистика
        if sim == "win":
            sim_orig_win += 1
        elif sim == "loss":
            sim_orig_loss += 1
        else:
            sim_orig_nohit += 1

        # сравнение с БД
        if sim == status_db:
            match_ok += 1
        elif sim == "no_hit":
            match_nohit += 1
        else:
            match_bad += 1

        # инверсия
        inv_side, inv_sl, inv_tp = inverted_levels(entry, sl, tp, orig_side)
        sim_inv = simulate_trade_1m(candles, inv_side, entry, inv_sl, inv_tp)

        if sim_inv == "win":
            inv_win += 1
        elif sim_inv == "loss":
            inv_loss += 1
        else:
            inv_nohit += 1

    db_wl = cur.execute(
        "SELECT SUM(status='win'), SUM(status='loss') FROM signals WHERE status IN ('win','loss')"
    ).fetchone()

    print("=== ORIGINAL (DB) ===")
    print("closed trades:", total)
    print("DB wins/losses:", db_wl)

    print("\n=== ORIGINAL (1m simulation, per-symbol) ===")
    print("sim wins:", sim_orig_win, "sim losses:", sim_orig_loss, "sim no_hit:", sim_orig_nohit)

    print("\n=== CONSISTENCY CHECK (sim vs DB) ===")
    print("match_ok:", match_ok, "match_bad:", match_bad, "match_nohit:", match_nohit)
    print("ambiguous candles (touched SL and TP in same 1m bar):", ambiguous_count)

    print("\n=== INVERTED (mirrored R and T, per-symbol) ===")
    denom = inv_win + inv_loss
    winrate = (inv_win / denom) if denom else 0.0
    print("inv wins:", inv_win, "inv losses:", inv_loss, "inv no_hit:", inv_nohit)
    print(f"inv winrate (excluding no_hit): {winrate:.2%}")

    con.close()

if __name__ == "__main__":
    main()