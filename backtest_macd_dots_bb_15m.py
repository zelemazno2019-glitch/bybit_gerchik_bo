# Python
import sqlite3
import statistics
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DB_PATH = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"

# ===== Fixed signal settings =====
TIMEFRAME_MIN = 15
FEE_ROUNDTRIP = 0.0006
TRAIN_FRAC = 0.70

# MACD (TradingView script)
FAST = 12
SLOW = 26
SIGNAL_SMA = 9

# BB (TradingView defaults)
BB_LEN = 20
BB_MULT = 2.0
EPS = 0.003  # 0.30%

# Experiments
TIME_STOP_GRID_MIN = [30, 45, 60, 90]
BAN_K_GRID = [0, 2, 3, 5]  # you can adjust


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
class Sig:
    ts: int
    entry: float
    side: str  # "SHORT" only here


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
            var = (
                sum((x - mu) ** 2 for x in buf) / length
            )  # population stdev like TV ta.stdev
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


def load_1m(conn: sqlite3.Connection, symbol: str) -> List[Candle1m]:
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
    sig = sma_optional(macd, SIGNAL_SMA)  # SMA per your TV script
    return macd, sig


def compute_bb(
    closes: List[float],
) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    basis = sma_float(closes, BB_LEN)
    dev = stdev(closes, BB_LEN)
    upper: List[Optional[float]] = [None] * len(closes)
    lower: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if basis[i] is None or dev[i] is None:
            upper[i] = None
            lower[i] = None
        else:
            d = BB_MULT * float(dev[i])
            upper[i] = float(basis[i]) + d
            lower[i] = float(basis[i]) - d
    return upper, lower


def build_short_signals(tf: List[CandleTf]) -> List[Sig]:
    closes = [c.close for c in tf]
    macd, sig = compute_macd(closes)
    upper, _lower = compute_bb(closes)

    out: List[Sig] = []
    for i in range(1, len(tf)):
        m0, s0 = macd[i - 1], sig[i - 1]
        m1, s1 = macd[i], sig[i]
        up1 = upper[i]
        if None in (m0, s0, m1, s1, up1):
            continue

        cross_down = (m0 >= s0) and (m1 < s1)
        # SHORT rule:
        # crossDown & signal>0 & high>=upper*(1-eps)
        bb_short_ok = tf[i].high >= float(up1) * (1.0 - EPS)

        if cross_down and float(s1) > 0 and bb_short_ok:
            out.append(Sig(ts=tf[i].ts, entry=tf[i].close, side="SHORT"))
    return out


def simulate_time_stop(
    tf: List[CandleTf], sigs: List[Sig], time_stop_min: int
) -> List[Tuple[int, float]]:
    idx = {c.ts: i for i, c in enumerate(tf)}
    hold = max(1, time_stop_min // TIMEFRAME_MIN)
    out: List[Tuple[int, float]] = []
    for s in sigs:
        i = idx.get(s.ts)
        if i is None:
            continue
        j = i + hold
        if j >= len(tf):
            continue
        exit_price = tf[j].close
        pnl = (s.entry - exit_price) / s.entry  # SHORT
        out.append((s.ts, pnl - FEE_ROUNDTRIP))
    return out


def split_train_test(
    results: List[Tuple[int, float]],
) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
    srt = sorted(results, key=lambda x: x[0])
    cut = max(1, int(len(srt) * TRAIN_FRAC))
    return srt[:cut], srt[cut:]


def summarize(pnls: List[float]) -> Tuple[int, float, float, float]:
    if not pnls:
        return 0, 0.0, 0.0, 0.0
    wr = sum(1 for x in pnls if x > 0) / len(pnls)
    avg = statistics.mean(pnls)
    med = statistics.median(pnls)
    return len(pnls), wr, avg, med


def mean_safe(arr: List[float]) -> float:
    return statistics.mean(arr) if arr else 0.0


def pick_worst_symbols_by_train(
    per_symbol_train: Dict[str, List[float]], k: int
) -> List[str]:
    rows = []
    for sym, pnls in per_symbol_train.items():
        if not pnls:
            continue
        rows.append((sym, len(pnls), mean_safe(pnls)))
    # sort by avg asc (worst first)
    rows.sort(key=lambda x: x[2])
    return [sym for sym, n, avg in rows[:k]]


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT symbol FROM candles_1m")
    symbols = sorted([r[0] for r in cur.fetchall()])

    # Preload TF candles & precompute signals once per symbol (time_stop changes only exits)
    tf_by_symbol: Dict[str, List[CandleTf]] = {}
    sig_by_symbol: Dict[str, List[Sig]] = {}

    for sym in symbols:
        c1m = load_1m(conn, sym)
        if len(c1m) < 3000:
            continue
        tf = resample_1m_to_tf(c1m, TIMEFRAME_MIN)
        sigs = build_short_signals(tf)
        if not sigs:
            continue
        tf_by_symbol[sym] = tf
        sig_by_symbol[sym] = sigs

    conn.close()

    print("=== SHORT-only: MACD dots + BB soft filter (eps=0.30%) ===")
    print("SHORT rule: crossDown(macd,signal) & signal>0 & high>=upper*(1-eps)")
    print(
        f"TF={TIMEFRAME_MIN}m  fee={FEE_ROUNDTRIP*100:.3f}% roundtrip  BB_len={BB_LEN} mult={BB_MULT}  MACD=EMA({FAST})-EMA({SLOW}), signal=SMA({SIGNAL_SMA})"
    )
    print("")

    for tstop in TIME_STOP_GRID_MIN:
        # collect results per symbol
        all_results_by_symbol: Dict[str, List[Tuple[int, float]]] = {}
        for sym, tf in tf_by_symbol.items():
            res = simulate_time_stop(tf, sig_by_symbol[sym], tstop)
            if res:
                all_results_by_symbol[sym] = res

        # flatten for baseline
        baseline_all = [
            (ts, pnl) for sym, res in all_results_by_symbol.items() for ts, pnl in res
        ]
        tr_res, te_res = split_train_test(baseline_all)

        # per symbol train pnls for ban picking
        per_symbol_train: Dict[str, List[float]] = {}
        for sym, res in all_results_by_symbol.items():
            # keep only those in train by time cut (global cut), simplest consistent approach:
            # build a set of train timestamps for quick membership
            pass

        # Build train/test timestamp sets from split
        train_ts_set = set(ts for ts, _ in tr_res)
        test_ts_set = set(ts for ts, _ in te_res)

        for sym, res in all_results_by_symbol.items():
            pnls_train = [pnl for ts, pnl in res if ts in train_ts_set]
            if pnls_train:
                per_symbol_train[sym] = pnls_train

        # Print baseline
        b_all = [p for _, p in baseline_all]
        b_tr = [p for _, p in tr_res]
        b_te = [p for _, p in te_res]
        n_all, wr_all, avg_all, med_all = summarize(b_all)
        n_tr, wr_tr, avg_tr, med_tr = summarize(b_tr)
        n_te, wr_te, avg_te, med_te = summarize(b_te)

        print(f"--- time_stop={tstop}m ---")
        print(
            f"BASE  ALL n={n_all:4d} avg={avg_all*100:7.3f}% wr={wr_all:5.3f} | TRAIN n={n_tr:4d} avg={avg_tr*100:7.3f}% | TEST n={n_te:4d} avg={avg_te*100:7.3f}%"
        )

        for k in BAN_K_GRID:
            if k == 0:
                continue
            banned = pick_worst_symbols_by_train(per_symbol_train, k)

            filt_all = [
                (ts, pnl)
                for sym, res in all_results_by_symbol.items()
                if sym not in banned
                for ts, pnl in res
            ]
            ftr, fte = split_train_test(filt_all)
            f_all = [p for _, p in filt_all]
            f_tr = [p for _, p in ftr]
            f_te = [p for _, p in fte]

            n_all2, wr_all2, avg_all2, _ = summarize(f_all)
            n_te2, wr_te2, avg_te2, _ = summarize(f_te)

            print(
                f"BAN{k:1d}  banned={banned}  -> ALL n={n_all2:4d} avg={avg_all2*100:7.3f}% wr={wr_all2:5.3f} | TEST n={n_te2:4d} avg={avg_te2*100:7.3f}% wr={wr_te2:5.3f}"
            )
        print("")


if __name__ == "__main__":
    main()
