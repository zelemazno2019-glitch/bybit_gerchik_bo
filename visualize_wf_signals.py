# Python
import os
from datetime import datetime
import matplotlib.pyplot as plt

from bybit_api import get_candles
from indicators import bollinger
from indicators_cm_macd import cm_macd
from config import WATCHLIST

TIMEFRAME = 240
LIMIT = 200
EPS = 0.003

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

BB_PERIOD = 20
BB_MULT = 2.0

OUT_DIR = "wf_charts"
os.makedirs(OUT_DIR, exist_ok=True)


def valid(x):
    return x is not None


def should_fire_short(candles, i):
    if i < max(BB_PERIOD, MACD_SLOW) + 2:
        return False

    c_last = candles[: i + 1]
    c_prev = candles[:i]

    try:
        m1, s1, _ = cm_macd(c_last, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        m0, s0, _ = cm_macd(c_prev, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    except Exception:
        return False

    if not all(map(valid, [m0, s0, m1, s1])):
        return False

    if not ((m0 >= s0) and (m1 < s1)):
        return False
    if s1 <= 0:
        return False

    try:
        _, upper, _, _ = bollinger(c_last, BB_PERIOD, BB_MULT)
    except Exception:
        return False

    if upper is None:
        return False

    return float(candles[i]["high"]) >= float(upper) * (1.0 - EPS)


def should_fire_long(candles, i):
    if i < max(BB_PERIOD, MACD_SLOW) + 2:
        return False

    c_last = candles[: i + 1]
    c_prev = candles[:i]

    try:
        m1, s1, _ = cm_macd(c_last, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        m0, s0, _ = cm_macd(c_prev, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    except Exception:
        return False

    if not all(map(valid, [m0, s0, m1, s1])):
        return False

    if not ((m0 <= s0) and (m1 > s1)):
        return False
    if s1 >= 0:
        return False

    try:
        _, _, lower, _ = bollinger(c_last, BB_PERIOD, BB_MULT)
    except Exception:
        return False

    if lower is None:
        return False

    return float(candles[i]["low"]) <= float(lower) * (1.0 + EPS)


def visualize_symbol(symbol):
    candles = get_candles(symbol, TIMEFRAME, limit=LIMIT)
    if not candles or len(candles) < 60:
        return

    times = [datetime.utcfromtimestamp(c["ts"] / 1000) for c in candles]
    close = [float(c["close"]) for c in candles]

    # ===== Bollinger arrays =====
    mid, upper, lower = [], [], []
    for i in range(len(candles)):
        if i < BB_PERIOD:
            mid.append(None)
            upper.append(None)
            lower.append(None)
        else:
            m, u, l, _ = bollinger(candles[: i + 1], BB_PERIOD, BB_MULT)
            mid.append(m)
            upper.append(u)
            lower.append(l)

    # ===== MACD arrays =====
    macd, signal = [], []
    for i in range(len(candles)):
        if i < MACD_SLOW:
            macd.append(None)
            signal.append(None)
        else:
            m, s, _ = cm_macd(candles[: i + 1], MACD_FAST, MACD_SLOW, MACD_SIGNAL)
            macd.append(m)
            signal.append(s)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(15, 9), sharex=True)

    # ----- PRICE -----
    ax1.plot(times, close, label="Close", color="black")
    ax1.plot(times, upper, "--", color="red", alpha=0.6)
    ax1.plot(times, lower, "--", color="green", alpha=0.6)
    ax1.plot(times, mid, ":", color="blue", alpha=0.5)

    for i in range(len(candles)):
        if should_fire_short(candles, i):
            ax1.axvline(times[i], color="red", alpha=0.35)
        elif should_fire_long(candles, i):
            ax1.axvline(times[i], color="green", alpha=0.35)

    ax1.set_title(f"{symbol} | 4H WF signals")
    ax1.legend()

    # ----- MACD -----
    ax2.plot(times, macd, label="MACD", color="purple")
    ax2.plot(times, signal, label="Signal", color="orange")
    ax2.axhline(0, color="black", linewidth=0.5)
    ax2.legend()

    fig.tight_layout()
    path = os.path.join(OUT_DIR, f"{symbol}_4H.png")
    plt.savefig(path)
    plt.close(fig)


def main():
    for symbol in WATCHLIST:
        try:
            visualize_symbol(symbol)
        except Exception as e:
            print(f"{symbol}: error {e}")


if __name__ == "__main__":
    main()
