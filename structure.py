# Python
def pullback_candles(
    candles,
    trend,
    max_len=5,
    min_len=1,
    min_body=0.0,          # абсолютный минимум тела (0 = выключено)
    min_body_pct=0.0,      # минимум тела как доля цены (0 = выключено)
    use_last_closed=True,  # True => якоримся на candles[-2]
):
    """
    Кол-во последних подряд "противотрендовых" свечей (пуллбэк).
    Возвращает 0 если пуллбэка нет или он короче min_len.

    Если candles[-1] может быть незакрытая свеча, use_last_closed=True.
    """
    if not candles or len(candles) < 3:
        return 0

    end_idx = -2 if use_last_closed else -1

    pb = 0
    for k in range(max_len):
        i = end_idx - k
        c = candles[i]

        o = c.get("open")
        cl = c.get("close")
        if o is None or cl is None:
            break

        body = abs(cl - o)
        price = cl if cl not in (None, 0) else o

        # анти-doji / шум
        if min_body and body < min_body:
            break
        if min_body_pct and price and (body / price) < min_body_pct:
            break

        if trend == "UP":
            is_pb = cl < o
        elif trend == "DOWN":
            is_pb = cl > o
        else:
            return 0

        if is_pb:
            pb += 1
        else:
            break

    return pb if pb >= min_len else 0