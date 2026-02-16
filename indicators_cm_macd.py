# Python
import math
from typing import List, Dict, Optional


def sma(values: List[float], length: int) -> Optional[float]:
    if len(values) < length:
        return None
    return sum(values[-length:]) / length


def ema_tv(values: List[float], length: int) -> Optional[float]:
    """
    EMA как в TradingView / PineScript:
    старт через SMA, далее классическая EMA
    """
    if len(values) < length:
        return None

    k = 2 / (length + 1)
    ema = sum(values[:length]) / length

    for v in values[length:]:
        ema = v * k + ema * (1 - k)

    return ema


def cm_macd(
    candles: List[Dict[str, float]],
    fast: int = 12,
    slow: int = 26,
    signal_len: int = 9,
):
    """
    CM MACD (Chris Moody) 1-в-1 как в TradingView:
    MACD = EMA(fast) - EMA(slow)
    Signal = SMA(MACD, signal_len)
    """
    closes = [float(c["close"]) for c in candles]

    macd_series = []

    for i in range(len(closes)):
        ef = ema_tv(closes[: i + 1], fast)
        es = ema_tv(closes[: i + 1], slow)
        if ef is None or es is None:
            continue
        macd_series.append(ef - es)

    if len(macd_series) < signal_len:
        return None, None, None

    macd_line = macd_series[-1]
    signal_line = sma(macd_series, signal_len)
    hist = macd_line - signal_line if signal_line is not None else None

    return macd_line, signal_line, hist


def macd_cross(prev_macd, prev_signal, macd, signal):
    if prev_macd is None or prev_signal is None or macd is None or signal is None:
        return False, False

    cross_up = prev_macd <= prev_signal and macd > signal
    cross_down = prev_macd >= prev_signal and macd < signal
    return cross_up, cross_down


def macd_hist_state(prev_hist, hist):
    if prev_hist is None or hist is None:
        return None

    if hist > prev_hist and hist > 0:
        return "A_UP"  # aqua
    if hist < prev_hist and hist > 0:
        return "A_DOWN"  # blue
    if hist < prev_hist and hist <= 0:
        return "B_DOWN"  # red
    if hist > prev_hist and hist <= 0:
        return "B_UP"  # maroon

    return None
