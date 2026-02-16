# Python
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Tuple

DB_PATH = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"

# Диапазон и шаг
MINUTES_START = 360  # 6 часов
MINUTES_END = 10080  # 7 дней (поставь 43200 для 30 дней)
COARSE_STEP = 30  # 30 минут

TOP_N = 10

# tie-break если TP и SL могли быть в одной минутной свече
TIE_BREAK = "loss"  # "loss" или "win"

# Метрика:
METRIC = "expectancy_R"  # "winrate" или "expectancy_R"
WIN_R = 2.0
LOSS_R = -1.0
TIME_STOP_R = 0.0


@dataclass(frozen=True)
class Signal:
    id: str
    symbol: str
    trend: str
    entry: float
    sl: float
    tp: float
    entry_fill_ts: int  # ms


@dataclass(frozen=True)
class Candle:
    ts: int
    high: float
    low: float
    close: float


def iter_signals(conn: sqlite3.Connection) -> List[Signal]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, symbol, trend, entry, sl, tp, entry_fill_ts
        FROM signals
        WHERE entry_fill_ts IS NOT NULL
          AND entry IS NOT NULL AND sl IS NOT NULL AND tp IS NOT NULL
        """
    )
    out: List[Signal] = []
    for row in cur.fetchall():
        out.append(
            Signal(
                id=row[0],
                symbol=row[1],
                trend=row[2],
                entry=float(row[3]),
                sl=float(row[4]),
                tp=float(row[5]),
                entry_fill_ts=int(row[6]),
            )
        )
    return out


def score(win: int, loss: int, time_stop: int) -> float:
    if METRIC == "winrate":
        denom = win + loss
        return (win / denom) if denom else 0.0
    if METRIC == "expectancy_R":
        total = win + loss + time_stop
        if total == 0:
            return 0.0
        return (win * WIN_R + loss * LOSS_R + time_stop * TIME_STOP_R) / total
    raise ValueError(f"Unknown METRIC: {METRIC}")


def load_candles_for_symbols(
    conn: sqlite3.Connection,
    symbols: List[str],
    min_ts: int,
    max_ts: int,
) -> Dict[str, List[Candle]]:
    """
    Загружаем ВСЕ свечи для нужных символов в нужном диапазоне одним проходом.
    """
    cur = conn.cursor()
    out: Dict[str, List[Candle]] = {s: [] for s in symbols}

    # Чтобы не упереться в лимит переменных SQLite, грузим символы чанками
    CHUNK = 200
    for i in range(0, len(symbols), CHUNK):
        chunk = symbols[i : i + CHUNK]
        placeholders = ",".join(["?"] * len(chunk))
        sql = f"""
            SELECT symbol, ts, high, low, close
            FROM candles_1m
            WHERE symbol IN ({placeholders})
              AND ts >= ?
              AND ts <= ?
            ORDER BY symbol ASC, ts ASC
        """
        cur.execute(sql, (*chunk, min_ts, max_ts))
        for sym, ts, high, low in cur.fetchall():
            out[sym].append(Candle(int(ts), float(high), float(low)))

    return out


def outcome_for_window_from_list(
    candles: List[Candle],
    trend: str,
    tp: float,
    sl: float,
    start_ts: int,
    end_ts: int,
    tie_break: str,
) -> str:
    # candles отсортированы по ts
    up = trend.upper() == "UP"

    # линейный проход по нужному диапазону (можно ускорить bisect'ом, но пока ок)
    for c in candles:
        if c.ts < start_ts:
            continue
        if c.ts > end_ts:
            break

        if up:
            tp_hit = c.high >= tp
            sl_hit = c.low <= sl
        else:
            tp_hit = c.low <= tp
            sl_hit = c.high >= sl

        if tp_hit and sl_hit:
            return "win" if tie_break == "win" else "loss"
        if tp_hit:
            return "win"
        if sl_hit:
            return "loss"

    return "time_stop"


def main() -> None:
    conn = sqlite3.connect(DB_PATH)

    signals = iter_signals(conn)
    print(f"Signals with entry_fill_ts: {len(signals)}", flush=True)

    if not signals:
        return

    # Готовим диапазон свечей, который нужен для ВСЕХ сигналов на максимальный тайм-стоп
    max_window_ms = MINUTES_END * 60_000
    min_needed_ts = min(s.entry_fill_ts for s in signals)
    max_needed_ts = max(s.entry_fill_ts + max_window_ms for s in signals)

    symbols = sorted({s.symbol for s in signals})
    print(f"Unique symbols: {len(symbols)}", flush=True)
    print("Loading candles...", flush=True)
    candles_by_symbol = load_candles_for_symbols(
        conn, symbols, min_needed_ts, max_needed_ts
    )
    print("Candles loaded.", flush=True)

    # Проверим, что по всем символам есть свечи
    missing = [sym for sym in symbols if not candles_by_symbol.get(sym)]
    if missing:
        print(
            f"WARNING: no candles for {len(missing)} symbols (examples: {missing[:10]})",
            flush=True,
        )

    results: List[Tuple[int, int, int, int, float]] = (
        []
    )  # (minutes, win, loss, ts, score)

    total_steps = ((MINUTES_END - MINUTES_START) // COARSE_STEP) + 1
    for idx, minutes in enumerate(
        range(MINUTES_START, MINUTES_END + 1, COARSE_STEP), start=1
    ):
        if idx == 1 or idx % 20 == 0:
            print(f"Step {idx}/{total_steps}: {minutes}m", flush=True)

        win = loss = time_stop = 0
        end_delta = minutes * 60_000

        for s in signals:
            candles = candles_by_symbol.get(s.symbol, [])
            if not candles:
                # если свечей нет, считаем как time_stop (или можно пропускать)
                time_stop += 1
                continue

            out = outcome_for_window_from_list(
                candles=candles,
                trend=s.trend,
                tp=s.tp,
                sl=s.sl,
                start_ts=s.entry_fill_ts,
                end_ts=s.entry_fill_ts + end_delta,
                tie_break=TIE_BREAK,
            )
            if out == "win":
                win += 1
            elif out == "loss":
                loss += 1
            else:
                time_stop += 1

        sc = score(win, loss, time_stop)
        results.append((minutes, win, loss, time_stop, sc))

    results.sort(key=lambda x: x[4], reverse=True)

    print(f"\nTop {TOP_N} by {METRIC} (tie_break={TIE_BREAK}):")
    for minutes, win, loss, ts, sc in results[:TOP_N]:
        denom = win + loss
        wr = (win / denom) if denom else 0.0
        print(
            f"{minutes:5d}m  score={sc:8.4f}  win={win:3d} loss={loss:3d} ts={ts:3d}  winrate={wr:6.3f}"
        )

    conn.close()


if __name__ == "__main__":
    main()
