# Python
import csv
from typing import Dict, Any, Tuple, Optional

from bybit_api import get_candles
from import normalize_candles  # или перенеси normalize_candles в отдельный utils.py

def hits_level(trend: str, candle: Dict[str, Any], level: float) -> bool:
    if trend == "UP":
        return candle["high"] >= level
    else:
        return candle["low"] <= level

def hit_sl_tp_same_candle(trend: str, candle: Dict[str, Any], sl: float, tp: float) -> Tuple[bool, bool]:
    # Возвращает (sl_hit, tp_hit) в рамках одной свечи
    if trend == "UP":
        return (candle["low"] <= sl, candle["high"] >= tp)
    else:
        return (candle["high"] >= sl, candle["low"] <= tp)

def analyze_signal(symbol: str, timeframe: str, trend: str, entry: float, sl: float, tp: float,
                   start_ts: Optional[int],
                   max_fill_candles: int = 24,     # 24*15m = 6 часов
                   max_trade_candles: int = 96,    # 96*15m = 24 часа
                   conflict_rule: str = "SL"       # если SL и TP в одной свече: "SL" или "TP"
                   ) -> str:
    """
    Результат: "win" / "loss" / "no_fill" / "timeout"
    """
    # Берём историю с запасом
    raw = get_candles(symbol, timeframe, limit=max_fill_candles + max_trade_candles + 10)
    candles = normalize_candles(raw)

    # если известен ts сигнальной свечи — можно обрезать до неё (точнее)
    if start_ts is not None:
        candles = [c for c in candles if c.get("ts") and int(c["ts"]) >= int(start_ts)]

    # 1) Ждём вход
    fill_idx = None
    for i, c in enumerate(candles[:max_fill_candles]):
        if hits_level(trend, c, entry):
            fill_idx = i
            break

    if fill_idx is None:
        return "no_fill"

    # 2) После входа ждём TP/SL
    for c in candles[fill_idx: fill_idx + max_trade_candles]:
        sl_hit, tp_hit = hit_sl_tp_same_candle(trend, c, sl, tp)
        if sl_hit and tp_hit:
            return "loss" if conflict_rule == "SL" else "win"
        if tp_hit:
            return "win"
        if sl_hit:
            return "loss"

    return "timeout"


def main():
    results = {"win": 0, "loss": 0, "no_fill": 0, "timeout": 0, "total": 0}

    with open("signals.csv", newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            symbol = row["symbol"]
            timeframe = row["timeframe"]
            trend = row["trend"]
            entry = float(row["entry"])
            sl = float(row["sl"])
            tp = float(row["tp"])
            start_ts = int(row["last_candle_ts"]) if row.get("last_candle_ts") else None

            res = analyze_signal(symbol, timeframe, trend, entry, sl, tp, start_ts)
            results[res] += 1
            results["total"] += 1
            print(symbol, trend, res)

    filled = results["win"] + results["loss"] + results["timeout"]
    winrate = (results["win"] / (results["win"] + results["loss"]) * 100) if (results["win"] + results["loss"]) else 0.0

    print("\n--- SUMMARY ---")
    print(results)
    print(f"Filled/Tracked: {filled}")
    print(f"Winrate (win/(win+loss)): {winrate:.2f}%")

if __name__ == "__main__":
    main()