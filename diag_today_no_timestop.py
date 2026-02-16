# Python
import sqlite3
from datetime import datetime, timezone
from typing import Dict, Tuple

from db import get_conn, get_candles_range

MAX_HORIZON_MS = 48 * 60 * 60 * 1000  # 48h cap like tracker
TAG = "WF_MACD_BB_EPS003_TS90"


def utc_day_bounds_ms(dt_utc: datetime) -> Tuple[int, int]:
    day = dt_utc.date()
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start.replace(hour=23, minute=59, second=59, microsecond=999000)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def fetch_today_signals(conn: sqlite3.Connection, day_start_ms: int, day_end_ms: int):
    cur = conn.cursor()
    sql = (
        "SELECT id, symbol, trend, entry, sl, tp, tp1, tp2, sl_be, tp1_hit, tp1_hit_ts, "
        "signal_candle_ts, entry_fill_ts, status, exit_ts, exit_reason, raw_text "
        "FROM signals "
        "WHERE signal_candle_ts BETWEEN ? AND ? "
        "AND (id LIKE ? OR raw_text LIKE ?) "
        "ORDER BY signal_candle_ts ASC"
    )
    like = f"%{TAG}%"
    cur.execute(sql, (day_start_ms, day_end_ms, like, like))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def normalize_actual_outcome(s: dict) -> str:
    """
    Map DB status/exit_reason to: win/loss/partial/time_stop/active/pending/other_expired
    """
    status = s.get("status")
    reason = (s.get("exit_reason") or "").lower()

    if status == "active":
        return "active"
    if status == "pending_entry":
        return "pending"

    # closed/expired/loss/win etc.
    if "time_stop" in reason:
        return "time_stop"

    if reason in ("tp_hit", "tp2_hit"):
        return "win"
    if reason in ("sl_hit",):
        return "loss"
    if reason in ("sl_after_tp1_be",):
        return "partial"

    # sometimes status itself can be win/loss in your DB
    if status == "win":
        return "win"
    if status == "loss":
        return "loss"

    if status == "expired":
        return "other_expired"

    return "other_closed"


def decide_outcome_no_timestop(conn, s: dict, now_ms: int) -> dict:
    """
    Returns:
      outcome: 'win'/'loss'/'partial'/'no_exit'/'no_entry'/'no_candles'
      reason: text
      first_ts: int|None
    """
    symbol = s["symbol"]
    trend = s["trend"]
    sl = float(s["sl"])

    tp = s["tp"]
    tp1 = s["tp1"]
    tp2 = s["tp2"]
    sl_be = s["sl_be"]

    entry_fill_ts = s["entry_fill_ts"]
    if entry_fill_ts is None:
        return {
            "outcome": "no_entry",
            "reason": "entry_fill_ts is NULL",
            "first_ts": None,
        }

    entry_fill_ts = int(entry_fill_ts)
    scan_from = entry_fill_ts
    scan_to = min(now_ms, entry_fill_ts + MAX_HORIZON_MS)

    rows = get_candles_range(conn, symbol, scan_from, scan_to)
    if not rows:
        return {
            "outcome": "no_candles",
            "reason": "no 1m candles in range",
            "first_ts": None,
        }

    has_fbr = (tp1 is not None) and (tp2 is not None) and (sl_be is not None)

    tp1_hit = False

    for ts, o, h, l, c, v in rows:
        ts = int(ts)
        h = float(h)
        l = float(l)

        if not has_fbr:
            if tp is None:
                return {
                    "outcome": "no_exit",
                    "reason": "tp is NULL (no FBR, no TP)",
                    "first_ts": None,
                }
            tp_f = float(tp)

            if trend == "UP":
                tp_hit = h >= tp_f
                sl_hit = l <= sl
            else:
                tp_hit = l <= tp_f
                sl_hit = h >= sl

            # conservative: SL first if both in same 1m candle
            if tp_hit and sl_hit:
                return {
                    "outcome": "loss",
                    "reason": "tp&sl same 1m -> sl_first",
                    "first_ts": ts,
                }
            if sl_hit:
                return {"outcome": "loss", "reason": "sl_hit", "first_ts": ts}
            if tp_hit:
                return {"outcome": "win", "reason": "tp_hit", "first_ts": ts}

        else:
            tp1_f = float(tp1)
            tp2_f = float(tp2)
            sl_be_f = float(sl_be)

            curr_sl = sl_be_f if tp1_hit else sl

            if trend == "UP":
                sl_hit = l <= curr_sl
                tp1_now = h >= tp1_f
                tp2_now = h >= tp2_f
            else:
                sl_hit = h >= curr_sl
                tp1_now = l <= tp1_f
                tp2_now = l <= tp2_f

            # conservative: SL first
            if sl_hit:
                if tp1_hit:
                    return {
                        "outcome": "partial",
                        "reason": "sl_after_tp1_be",
                        "first_ts": ts,
                    }
                return {"outcome": "loss", "reason": "sl_hit", "first_ts": ts}

            if (not tp1_hit) and tp1_now:
                tp1_hit = True

            if tp2_now:
                return {"outcome": "win", "reason": "tp2_hit", "first_ts": ts}

    return {
        "outcome": "no_exit",
        "reason": "no tp/sl hit in scanned range",
        "first_ts": None,
    }


def inc(d: Dict[str, int], k: str, n: int = 1):
    d[k] = d.get(k, 0) + n


def main():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    day_start_ms, day_end_ms = utc_day_bounds_ms(datetime.now(timezone.utc))

    conn = get_conn()
    try:
        signals = fetch_today_signals(conn, day_start_ms, day_end_ms)
        print(f"Today UTC signals (tag={TAG}): {len(signals)}\n")

        counts_no = {}
        counts_actual = {}
        compare = {
            "time_stop_prevented_loss": 0,  # actual time_stop, but without TS would be loss
            "time_stop_missed_win": 0,  # actual time_stop, but without TS would be win
            "time_stop_would_still_hang": 0,  # actual time_stop, but without TS would be no_exit
            "time_stop_other": 0,
        }

        for s in signals:
            actual = normalize_actual_outcome(s)
            inc(counts_actual, actual)

            res = decide_outcome_no_timestop(conn, s, now_ms=now_ms)
            inc(counts_no, res["outcome"])

            # compare only when actual was time_stop
            if actual == "time_stop":
                if res["outcome"] == "loss":
                    compare["time_stop_prevented_loss"] += 1
                elif res["outcome"] == "win":
                    compare["time_stop_missed_win"] += 1
                elif res["outcome"] == "no_exit":
                    compare["time_stop_would_still_hang"] += 1
                else:
                    compare["time_stop_other"] += 1

        print("=== SUMMARY: ACTUAL (from DB) ===")
        for k in [
            "win",
            "loss",
            "partial",
            "time_stop",
            "active",
            "pending",
            "other_expired",
            "other_closed",
        ]:
            if k in counts_actual:
                print(f"{k}: {counts_actual[k]}")
        print()

        print("=== SUMMARY: NO TIME-STOP (simulated) ===")
        for k in ["win", "loss", "partial", "no_exit", "no_entry", "no_candles"]:
            print(f"{k}: {counts_no.get(k, 0)}")
        print()

        print("=== TIME-STOP IMPACT (only signals where actual=time_stop) ===")
        for k, v in compare.items():
            print(f"{k}: {v}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
