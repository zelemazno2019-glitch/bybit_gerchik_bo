# Python
import sqlite3
import statistics
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DB_PATH = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"

# ===== Indicators (match your TV defaults) =====
FAST = 12
SLOW = 26
SIGNAL_SMA = 9

BB_LEN = 20
BB_MULT = 2.0
EPS = 0.003  # 0.30%

# ===== Strategy =====
TIMEFRAME_MIN = 15
FEE_ROUNDTRIP = 0.0006

TIME_STOP_GRID_MIN = [30, 45, 60, 90]
BAN_K_GRID = [0, 2, 3, 5]

# Walk-forward settings:
# We'll split ALL evaluated trades by signal timestamp into N folds.
N_FOLDS = 4
MIN_TRAIN_TRADES = 20  # skip early folds with too few train trades
MIN_TEST_TRADES = 5  # skip folds with too few test trades
MIN_TRADES_PER_SYMBOL_TRAIN = 5  # for banning symbols based on train stats


@dataclass(frozen=True)
class Candle1m:
    ts: int
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class CandleTf:
    ts: int
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Trade:
    ts: int
    symbol: str
    entry: float


def ema(values: List[float], length: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < length:
        return out
    sma0 = sum(values[:length]) / length
    out[length - 1] = sma0
    alpha = 2.0 / (length + 1.0)
    prev = sma0
    for i in range(length, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out


def sma_float(values: List[float], length: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    s = 0.0
    buf: List[float] = []
    for i, v in enumerate(values):
        s += v
        buf.append(v)
        if len(buf) > length:
            s -= buf.pop(0)
        if len(buf) == length:
            out[i] = s / length
    return out


def sma_optional(values: List[Optional[float]], length: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    buf: List[float] = []
    s = 0.0
    for i, v in enumerate(values):
        if v is None:
            buf = []
            s = 0.0
            continue
        fv = float(v)
        buf.append(fv)
        s += fv
        if len(buf) > length:
            s -= buf.pop(0)
        if len(buf) == length:
            out[i] = s / length
    return out


def stdev(values: List[float], length: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    buf: List[float] = []
    for i, v in enumerate(values):
        buf.append(v)
        if len(buf) > length:
            buf.pop(0)
        if len(buf) == length:
            mu = sum(buf) / length
            var = sum((x - mu) ** 2 for x in buf) / length  # TV ta.stdev population
            out[i] = var**0.5
    return out


def floor_to_tf(ts_ms: int, tf_min: int) -> int:
    step = tf_min * 60_000
    return (ts_ms // step) * step


def resample_1m_to_tf(candles: List[Candle1m], tf_min: int) -> List[CandleTf]:
    if not candles:
        return []
    out: List[CandleTf] = []
    cur_start = floor_to_tf(candles[0].ts, tf_min)
    o, h, l, c = candles[0].open, candles[0].high, candles[0].low, candles[0].close

    for cd in candles[1:]:
        start = floor_to_tf(cd.ts, tf_min)
        if start != cur_start:
            out.append(CandleTf(cur_start, o, h, l, c))
            cur_start = start
            o, h, l, c = cd.open, cd.high, cd.low, cd.close
        else:
            h = max(h, cd.high)
            l = min(l, cd.low)
            c = cd.close

    out.append(CandleTf(cur_start, o, h, l, c))
    return out


def load_1m_candles(conn: sqlite3.Connection, symbol: str) -> List[Candle1m]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close
        FROM candles_1m
        WHERE symbol = ?
        ORDER BY ts ASC
        """,
        (symbol,),
    )
    return [
        Candle1m(int(ts), float(o), float(h), float(l), float(c))
        for ts, o, h, l, c in cur.fetchall()
    ]


def compute_macd(
    closes: List[float],
) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    fast = ema(closes, FAST)
    slow = ema(closes, SLOW)
    macd: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if fast[i] is None or slow[i] is None:
            macd[i] = None
        else:
            macd[i] = float(fast[i]) - float(slow[i])
    signal = sma_optional(macd, SIGNAL_SMA)  # SMA per your script
    return macd, signal


def compute_bb_upper(closes: List[float]) -> List[Optional[float]]:
    basis = sma_float(closes, BB_LEN)
    dev = stdev(closes, BB_LEN)
    upper: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if basis[i] is None or dev[i] is None:
            upper[i] = None
        else:
            upper[i] = float(basis[i]) + BB_MULT * float(dev[i])
    return upper


def build_short_trades(symbol: str, tf: List[CandleTf]) -> List[Trade]:
    """
    SHORT signal:
      crossDown(macd, signal) & signal>0 & high>=upper*(1-eps)
    Entry: close of signal bar
    """
    closes = [c.close for c in tf]
    macd, sig = compute_macd(closes)
    upper = compute_bb_upper(closes)

    trades: List[Trade] = []
    for i in range(1, len(tf)):
        m0, s0 = macd[i - 1], sig[i - 1]
        m1, s1 = macd[i], sig[i]
        up1 = upper[i]
        if None in (m0, s0, m1, s1, up1):
            continue

        cross_down = (m0 >= s0) and (m1 < s1)
        if not cross_down:
            continue
        if float(s1) <= 0:
            continue

        up = float(up1)
        if tf[i].high < up * (1.0 - EPS):
            continue

        trades.append(Trade(ts=tf[i].ts, symbol=symbol, entry=tf[i].close))

    return trades


def simulate_time_stop(
    tf: List[CandleTf], trades: List[Trade], time_stop_min: int
) -> List[Tuple[int, str, float]]:
    idx = {c.ts: i for i, c in enumerate(tf)}
    hold = max(1, time_stop_min // TIMEFRAME_MIN)
    out: List[Tuple[int, str, float]] = []  # (ts, symbol, pnl_net)

    for t in trades:
        i = idx.get(t.ts)
        if i is None:
            continue
        j = i + hold
        if j >= len(tf):
            continue
        exit_price = tf[j].close
        pnl = (t.entry - exit_price) / t.entry  # SHORT
        out.append((t.ts, t.symbol, pnl - FEE_ROUNDTRIP))

    return out


def summarize_pnls(pnls: List[float]) -> Dict[str, float]:
    if not pnls:
        return {"n": 0, "avg": 0.0, "wr": 0.0, "med": 0.0}
    n = len(pnls)
    return {
        "n": n,
        "avg": statistics.mean(pnls),
        "wr": sum(1 for x in pnls if x > 0) / n,
        "med": statistics.median(pnls),
    }


def make_folds_by_time(
    sorted_results: List[Tuple[int, str, float]], n_folds: int
) -> List[Tuple[int, int]]:
    """
    Return list of (start_idx, end_idx) for test folds,
    splitting the timeline into n_folds contiguous blocks.
    """
    N = len(sorted_results)
    if N == 0:
        return []
    edges = [int(round(i * N / n_folds)) for i in range(n_folds + 1)]
    folds = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        if b > a:
            folds.append((a, b))
    return folds


def pick_banlist_from_train(train: List[Tuple[int, str, float]], k: int) -> List[str]:
    if k <= 0:
        return []
    per: Dict[str, List[float]] = {}
    for _ts, sym, pnl in train:
        per.setdefault(sym, []).append(pnl)

    rows = []
    for sym, arr in per.items():
        if len(arr) < MIN_TRADES_PER_SYMBOL_TRAIN:
            continue
        rows.append((sym, len(arr), statistics.mean(arr)))

    rows.sort(key=lambda x: x[2])  # worst first
    return [sym for sym, _n, _avg in rows[:k]]


def filter_by_banlist(
    results: List[Tuple[int, str, float]], banned: List[str]
) -> List[Tuple[int, str, float]]:
    if not banned:
        return results
    bad = set(banned)
    return [r for r in results if r[1] not in bad]


def walk_forward_eval(
    results: List[Tuple[int, str, float]], ban_k: int
) -> Dict[str, float]:
    """
    results must be sorted by time.
    Returns aggregated test metrics across folds.
    """
    folds = make_folds_by_time(results, N_FOLDS)

    test_pnls_all: List[float] = []
    used_folds = 0

    for a, b in folds:
        train = results[:a]
        test = results[a:b]
        if len(train) < MIN_TRAIN_TRADES or len(test) < MIN_TEST_TRADES:
            continue

        banned = pick_banlist_from_train(train, ban_k)
        test_f = filter_by_banlist(test, banned)
        test_pnls_all.extend([p for _t, _s, p in test_f])
        used_folds += 1

    out = summarize_pnls(test_pnls_all)
    out["folds_used"] = used_folds
    return out


def main() -> None:
    # Load symbols
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT symbol FROM candles_1m")
    symbols = sorted([r[0] for r in cur.fetchall()])

    # Precompute 15m candles & signal trades once per symbol
    tf_by_symbol: Dict[str, List[CandleTf]] = {}
    trades_by_symbol: Dict[str, List[Trade]] = {}

    for sym in symbols:
        c1m = load_1m_candles(conn, sym)
        if len(c1m) < 3000:
            continue
        tf = resample_1m_to_tf(c1m, TIMEFRAME_MIN)
        tf_by_symbol[sym] = tf
        trades_by_symbol[sym] = build_short_trades(sym, tf)

    conn.close()

    print("=== WALK-FORWARD on ALL available history (evaluated trades) ===")
    print("Strategy: SHORT-only MACD dots + BB soft filter")
    print(f"TF=15m eps={EPS*100:.2f}% fee={FEE_ROUNDTRIP*100:.3f}%")
    print(
        f"Walk-forward folds: {N_FOLDS}  (min train {MIN_TRAIN_TRADES}, min test {MIN_TEST_TRADES})"
    )
    print(f"time_stop grid: {TIME_STOP_GRID_MIN}")
    print(f"BAN_K grid (picked inside each fold on TRAIN): {BAN_K_GRID}")
    print()

    # Evaluate every time_stop, produce a sorted results list once, then WF across BAN_K
    summary_rows = []  # for choosing best

    for ts_min in TIME_STOP_GRID_MIN:
        # Build results for this time_stop across all symbols
        results_all: List[Tuple[int, str, float]] = []
        for sym, tf in tf_by_symbol.items():
            results_all.extend(
                simulate_time_stop(tf, trades_by_symbol.get(sym, []), ts_min)
            )
        results_all.sort(key=lambda x: x[0])

        base_wf = walk_forward_eval(results_all, ban_k=0)
        print(f"--- time_stop={ts_min}m ---")
        print(
            f"BASE WF: folds={int(base_wf['folds_used'])}  "
            f"TEST n={int(base_wf['n'])}  "
            f"avg={base_wf['avg']*100:.3f}%  wr={base_wf['wr']:.3f}"
        )

        for k in BAN_K_GRID:
            wf = walk_forward_eval(results_all, ban_k=k)
            if k == 0:
                continue
            delta = (wf["avg"] - base_wf["avg"]) * 100.0
            print(
                f"BAN{k} WF: folds={int(wf['folds_used'])}  "
                f"TEST n={int(wf['n'])}  "
                f"avg={wf['avg']*100:.3f}%  wr={wf['wr']:.3f}  "
                f"delta_vs_base={delta:+.3f}%"
            )

            summary_rows.append(
                (ts_min, k, wf["folds_used"], wf["n"], wf["avg"], wf["wr"], delta)
            )

        print()

    # Pick best by WF avg (and require at least some minimum test samples)
    summary_rows.sort(key=lambda x: x[4], reverse=True)
    print("=== BEST configs by WF TEST avg ===")
    for ts_min, k, folds_used, n, avg, wr, delta in summary_rows[:10]:
        print(
            f"time_stop={ts_min:3d}m BAN{k}  folds={int(folds_used)}  TESTn={int(n):4d}  "
            f"avg={avg*100:7.3f}%  wr={wr:5.3f}  delta_vs_base={delta:+.3f}%"
        )


if __name__ == "__main__":
    main()
