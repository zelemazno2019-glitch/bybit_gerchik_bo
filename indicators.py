# Python
from typing import List, Dict, Tuple
import math


def atr(candles: List[Dict], period: int) -> float:
    trs = []
    for i in range(1, period + 1):
        high = candles[-i]["high"]
        low = candles[-i]["low"]
        prev_close = candles[-i-1]["close"]
        trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return sum(trs) / period


def ema(candles: List[Dict], period: int) -> float:
    k = 2 / (period + 1)
    ema_val = candles[0]["close"]
    for c in candles[1:]:
        ema_val = c["close"] * k + ema_val * (1 - k)
    return ema_val


def rsi(candles: List[Dict], period: int = 14) -> float:
    if len(candles) < period + 1:
        raise ValueError("not enough candles for RSI")

    gains = 0.0
    losses = 0.0
    for i in range(-period, 0):
        change = candles[i]["close"] - candles[i - 1]["close"]
        if change > 0:
            gains += change
        else:
            losses -= change  # change negative -> add abs

    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100.0 - (100.0 / (1.0 + rs))


def _ema_series(values: List[float], period: int) -> List[float]:
    if not values:
        raise ValueError("empty values")
    k = 2 / (period + 1)
    e = values[0]
    out = [e]
    for x in values[1:]:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def macd(
    candles: List[Dict],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9
) -> Tuple[float, float, float]:
    if len(candles) < slow + signal + 5:
        raise ValueError("not enough candles for MACD")

    closes = [c["close"] for c in candles]
    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)

    macd_line_series = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_series = _ema_series(macd_line_series, signal)

    macd_line = macd_line_series[-1]
    signal_line = signal_series[-1]
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def bollinger(
    candles: List[Dict],
    period: int = 20,
    mult: float = 2.0
) -> Tuple[float, float, float, float]:
    if len(candles) < period:
        raise ValueError("not enough candles for Bollinger")

    closes = [c["close"] for c in candles]
    window = closes[-period:]
    mid = sum(window) / period
    var = sum((x - mid) ** 2 for x in window) / period
    sd = math.sqrt(var)

    upper = mid + mult * sd
    lower = mid - mult * sd
    width_pct = (upper - lower) / mid if mid else 0.0
    return mid, upper, lower, width_pct


def obv(candles: List[Dict]) -> float:
    if len(candles) < 2:
        raise ValueError("not enough candles for OBV")

    val = 0.0
    for i in range(1, len(candles)):
        prev = candles[i - 1]["close"]
        cur = candles[i]["close"]
        vol = candles[i]["volume"]
        if cur > prev:
            val += vol
        elif cur < prev:
            val -= vol
    return val