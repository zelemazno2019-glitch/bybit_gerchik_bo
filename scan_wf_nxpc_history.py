# Python
import sqlite3
import math
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Tuple, Optional

from indicators import macd, bollinger

DB = Path("marketdata.sqlite")

SYMBOL = "NXPCUSDT"
EPS = 0.003  # 0.30%
TF_MIN = 15
HORIZON_MIN = 90

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
BB_PERIOD = 20
BB_MULT = 2.0

# как в твоём временном скрипте (пока): SL/TP +-1% от entry
SL_PCT = 0.01
TP_PCT = 0.01

DAYS_BACK = 30  # поменяй на 60/90 если хочешь (будет дольше)

def floor_tf(ts_ms: int, tf_min: int) -> int:
    tf_ms = tf_min * 60_000
    return (ts_ms // tf_ms) * tf_ms

def build_15m_from_1m(rows: List[sqlite3.Row], tf_min: int = 15) -> List[Dict]:
    tf_ms = tf_min * 60_000
    buckets: Dict[int, List[sqlite3.Row]] = {}
    for r in rows:
        b = floor_tf(int(r["ts"]), tf_min)
        buckets.setdefault(b, []).append(r)

    out = []
    for b in sorted(buckets.keys()):
        xs = buckets[b]
        xs.sort(key=lambda z: int(z["ts"]))
        o = float(xs[0]["open"])
        h = max(float(z["high"]) for z in xs)
        l = min(float(z["low"]) for z in xs)
        c = float(xs[-1]["close"])
        v = sum(float(z["volume"]) for z in xs)
        out.append({"ts": b, "open": o, "high": h, "low": l, "close": c, "volume": v})
    return out

def is_signal_at(i: int, candles15: List[Dict]) -> bool:
    # сигнал на закрытии candles15[i] (i должен быть >= 1)
    if i < 1:
        return False
    c_prev = candles15[:i]      # до i-1 включительно
    c_last = candles15[:i+1]    # до i включительно

    try:
        m1, s1, _ = macd(c_last, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        m0, s0, _ = macd(c_prev, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    except Exception:
        return False

    cross_down = (m0 >= s0) and (m1 < s1)
    if not cross_down:
        return False
    if float(s1) <= 0:
        return False

    try:
        _mid, upper, _low, _w = bollinger(c_last, BB_PERIOD, BB_MULT)
    except Exception:
        return False

    last = candles15[i]
    return float(last["high"]) >= float(upper) * (1.0 - EPS)

def outcome_after_entry(ts_entry: int, entry: float, conn: sqlite3.Connection) -> Tuple[Optional[str], float, float]:
    """
    Возвращает:
      outcome: "tp" / "sl" / None (если ни то ни то в горизонте)
      max_high, min_low за 90 минут после входа (для диагностики)
    """
    a = ts_entry
    b = a + HORIZON_MIN * 60_000
    rows = conn.execute(
        """
        SELECT ts, high, low
        FROM candles_1m
        WHERE symbol=? AND ts>=? AND ts<=?
        ORDER BY ts ASC
        """,
        (SYMBOL, a, b),
    ).fetchall()
    if not rows:
        return None, float("nan"), float("nan")

    sl = entry * (1.0 + SL_PCT)
    tp = entry * (1.0 - TP_PCT)

    max_high = max(float(r["high"]) for r in rows)
    min_low = min(float(r["low"]) for r in rows)

    # кто раньше достигнут (по времени)
    for r in rows:
        if float(r["high"]) >= sl:
            return "sl", max_high, min_low
        if float(r["low"]) <= tp:
            return "tp", max_high, min_low

    return None, max_high, min_low

def main():
    if not DB.exists():
        raise SystemExit(f"DB not found: {DB.resolve()}")

    since = datetime.now(timezone.utc) - timedelta(days=DAYS_BACK)
    since_ms = int(since.timestamp() * 1000)

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    try:
        rows1m = conn.execute(
            """
            SELECT ts, open, high, low, close, volume
            FROM candles_1m
            WHERE symbol=? AND ts>=?
            ORDER BY ts ASC
            """,
            (SYMBOL, since_ms),
        ).fetchall()

        print(f"1m rows loaded: {len(rows1m)} since {since.isoformat()}")
        candles15 = build_15m_from_1m(rows1m, TF_MIN)
        print(f"15m candles built: {len(candles15)}")

        total = 0
        tp = 0
        sl = 0
        none = 0

        examples = []

        for i in range(len(candles15)):
            if not is_signal_at(i, candles15):
                continue
            total += 1
            last = candles15[i]
            entry = float(last["close"])
            ts_entry = int(last["ts"]) + TF_MIN * 60_000  # вход "после закрытия" условно со следующей минуты/свечи
            out, max_h, min_l = outcome_after_entry(ts_entry, entry, conn)
            if out == "tp":
                tp += 1
            elif out == "sl":
                sl += 1
            else:
                none += 1

            if len(examples) < 10:
                examples.append((last["ts"], entry, out, max_h, min_l))

        print("-" * 80)
        print(f"WF signals found: {total}")
        if total:
            print(f"TP first: {tp} ({tp/total:.1%})")
            print(f"SL first: {sl} ({sl/total:.1%})")
            print(f"None within {HORIZON_MIN}m: {none} ({none/total:.1%})")
        print("-" * 80)
        print("Examples (ts, entry, outcome, max_high, min_low):")
        for e in examples:
            print(e)

        print("\nNOTE: this uses placeholder SL/TP +-1% like wf_shortonly_live.py currently.")
    finally:
        conn.close()

if __name__ == "__main__":
    main()