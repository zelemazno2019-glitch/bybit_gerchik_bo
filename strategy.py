# Python
from typing import Dict, List, Tuple


def entry_123(
    candles: List[Dict],
    trend: str,
    use_last_closed: bool = True,
    mode: str = "WICK",
    debug: bool = False
):
    """
    1-2-3 паттерн на последних 3 свечах.

    use_last_closed=True:
      c1,c2,c3 = candles[-4], candles[-3], candles[-2] (последняя закрытая = c3)

    mode:
      - "CLOSE": пробой подтверждаем закрытием c3.close
      - "WICK": пробой подтверждаем экстремумом c3.high/c3.low

    Если debug=True -> возвращает (ok: bool, info: dict)
    Иначе -> возвращает ok: bool
    """
    info = {
        "trend": trend,
        "mode": str(mode).upper().strip(),
        "use_last_closed": use_last_closed,
        "reason": None,
        "cond_12": None,
        "cond_23": None,
        "c1": {},
        "c2": {},
        "c3": {},
    }

    if not candles or len(candles) < 4:
        info["reason"] = "not_enough_candles"
        return (False, info) if debug else False

    if use_last_closed:
        c1, c2, c3 = candles[-4], candles[-3], candles[-2]
    else:
        c1, c2, c3 = candles[-3], candles[-2], candles[-1]

    required = ("high", "low", "close")
    for idx, c in enumerate((c1, c2, c3), start=1):
        if any(k not in c or c[k] is None for k in required):
            info["reason"] = f"missing_ohlc_in_c{idx}"
            return (False, info) if debug else False

    info["c1"] = {"low": c1["low"], "high": c1["high"], "close": c1["close"]}
    info["c2"] = {"low": c2["low"], "high": c2["high"], "close": c2["close"]}
    info["c3"] = {"low": c3["low"], "high": c3["high"], "close": c3["close"], "high_": c3["high"], "low_": c3["low"]}

    mode_u = info["mode"]
    if mode_u not in ("CLOSE", "WICK"):
        mode_u = "WICK"
        info["mode"] = mode_u

    if trend == "UP":
        cond_12 = (c2["low"] > c1["low"])
        cond_23 = (c3["close"] > c2["high"]) if mode_u == "CLOSE" else (c3["high"] > c2["high"])
        info["cond_12"] = cond_12
        info["cond_23"] = cond_23

        if not cond_12:
            info["reason"] = f"UP: c2.low ({c2['low']}) <= c1.low ({c1['low']})"
        elif not cond_23:
            if mode_u == "CLOSE":
                info["reason"] = f"UP: c3.close ({c3['close']}) <= c2.high ({c2['high']})"
            else:
                info["reason"] = f"UP: c3.high ({c3['high']}) <= c2.high ({c2['high']})"
        else:
            info["reason"] = "OK"

        ok = cond_12 and cond_23
        return (ok, info) if debug else ok

    if trend == "DOWN":
        cond_12 = (c2["high"] < c1["high"])
        cond_23 = (c3["close"] < c2["low"]) if mode_u == "CLOSE" else (c3["low"] < c2["low"])
        info["cond_12"] = cond_12
        info["cond_23"] = cond_23

        if not cond_12:
            info["reason"] = f"DOWN: c2.high ({c2['high']}) >= c1.high ({c1['high']})"
        elif not cond_23:
            if mode_u == "CLOSE":
                info["reason"] = f"DOWN: c3.close ({c3['close']}) >= c2.low ({c2['low']})"
            else:
                info["reason"] = f"DOWN: c3.low ({c3['low']}) >= c2.low ({c2['low']})"
        else:
            info["reason"] = "OK"

        ok = cond_12 and cond_23
        return (ok, info) if debug else ok

    info["reason"] = "unknown_trend"
    return (False, info) if debug else False