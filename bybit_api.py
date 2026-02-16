# Python
from __future__ import annotations

import random
import time
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Optional

from pybit.unified_trading import HTTP

from env import API_KEY, API_SECRET, IS_TESTNET

session = HTTP(testnet=IS_TESTNET, api_key=API_KEY, api_secret=API_SECRET)
timeout = (10,)  # <-- ключевое
recv_window = (10000,)  # полезно при нестабильной сети/времени


_TICK_CACHE: dict[str, float] = {}

# Кэш шага цены: symbol -> float tick_size
_TICK_CACHE: dict[str, float] = {}


def get_candles(
    symbol,
    timeframe,
    limit: int = 200,
    start_ms: Optional[int] = None,
    max_retries: int = 5,
):
    last_err = None

    for attempt in range(1, max_retries + 1):
        try:
            params = dict(
                category="linear",
                symbol=symbol,
                interval=str(timeframe),
                limit=limit,
            )
            if start_ms is not None:
                params["start"] = int(start_ms)

            r = session.get_kline(**params)
            lst = (r or {}).get("result", {}).get("list", [])

            out = [
                {
                    "open": float(c[1]),
                    "high": float(c[2]),
                    "low": float(c[3]),
                    "close": float(c[4]),
                    "volume": float(c[5]),
                    "ts": int(c[0]) if c[0] is not None else None,
                }
                for c in lst
            ]
            return out[::-1]

        except KeyError as e:
            # pybit иногда падает на отсутствии заголовка reset-timestamp
            last_err = e

        except Exception as e:
            last_err = e
            msg = str(e)

            # rate limit — подождём дольше
            if "ErrCode: 10006" in msg or "Too many visits" in msg:
                sleep_s = 2.0 + attempt * 2.0
                time.sleep(sleep_s)
                continue

            # сетевые/таймауты — тоже ретраим (timeout теперь будет реально срабатывать)
            net_markers = (
                "timed out",
                "timeout",
                "readtimeout",
                "connecttimeout",
                "connection aborted",
                "connection reset",
                "remote end closed connection",
                "ssl",
                "badstatusline",
            )
            if any(m in msg.lower() for m in net_markers):
                pass
            else:
                # не сетевое — пусть падает сразу, чтобы не скрывать баги
                raise

        # backoff для KeyError и сетевых исключений
        sleep_s = min(8.0, 0.4 * (2 ** (attempt - 1))) + random.random() * 0.2
        time.sleep(sleep_s)

    raise RuntimeError(
        f"get_candles failed for {symbol} after {max_retries} retries: {last_err}"
    )


def get_tick_size(symbol: str) -> float:
    if symbol in _TICK_CACHE:
        return _TICK_CACHE[symbol]

    r = session.get_instruments_info(category="linear", symbol=symbol)
    items = (r or {}).get("result", {}).get("list", [])
    if not items:
        raise RuntimeError(f"get_tick_size: no instrument info for {symbol}: {r}")

    info = items[0]
    price_filter = info.get("priceFilter") or {}
    tick = price_filter.get("tickSize")
    if tick is None:
        raise RuntimeError(f"get_tick_size: tickSize not found for {symbol}: {info}")

    tick_f = float(tick)
    if tick_f <= 0:
        raise RuntimeError(f"get_tick_size: invalid tickSize={tick} for {symbol}")

    _TICK_CACHE[symbol] = tick_f
    return tick_f


def round_price_to_tick(price: float, tick: float, direction: str = "nearest") -> float:
    """
    direction:
      - "nearest" (по умолчанию)
      - "up"      (округлить вверх к ближайшему тику)
      - "down"    (округлить вниз к ближайшему тику)
    """
    if tick <= 0:
        return float(price)

    p = Decimal(str(price))
    t = Decimal(str(tick))
    q = p / t

    d = str(direction).lower().strip()
    if d == "up":
        qq = q.to_integral_value(rounding=ROUND_CEILING)
    elif d == "down":
        qq = q.to_integral_value(rounding=ROUND_FLOOR)
    else:
        qq = q.to_integral_value()  # nearest

    return float(qq * t)
