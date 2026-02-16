# Python
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import logging
import time

from bybit_executor import BybitExecutor
from bybit_api import get_candles, get_tick_size, round_price_to_tick
from indicators import bollinger
from indicators_cm_macd import cm_macd
from config import (
    BYBIT_API_KEY,
    BYBIT_API_SECRET,
    OBSERVE_ONLY,
    WATCHLIST,
)
from db import get_conn, upsert_signal

# ================= RISK MANAGER =================


@dataclass
class RiskConfig:
    balance_usdt: float = 500.0
    risk_per_trade_pct: float = 0.01
    max_portfolio_risk_pct: float = 0.05
    max_open_trades: int = 5
    leverage: int = 25
    stop_loss_pct: float = 0.01


class RiskManager:
    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg

    def can_open_trade(
        self, open_trades: int, current_portfolio_risk_pct: float
    ) -> bool:
        if open_trades >= self.cfg.max_open_trades:
            return False
        if (
            current_portfolio_risk_pct + self.cfg.risk_per_trade_pct
            > self.cfg.max_portfolio_risk_pct
        ):
            return False
        return True

    def position_size_usdt(self) -> float:
        risk_usdt = self.cfg.balance_usdt * self.cfg.risk_per_trade_pct
        position = risk_usdt / self.cfg.stop_loss_pct
        return round(position, 2)


# ================= CONFIG =================

INVERT_STRATEGY = False
SL_PCT = 0.01
TP_PCT = 0.03

TIMEFRAME = 240  # 4H
POLL_SECONDS = 300
REQUEST_SLEEP = 0.3
EPS = 0.003

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

BB_PERIOD = 20
BB_MULT = 2.0

STRAT_TAG = "WF_MACD_BB_4H_RISK"

# ========================================

logging.basicConfig(
    level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s"
)

executor = BybitExecutor(
    api_key=BYBIT_API_KEY,
    api_secret=BYBIT_API_SECRET,
    testnet=False,
)


def candle_ts(c: Dict[str, Any]) -> Optional[int]:
    ts = c.get("ts")
    return int(ts) if ts is not None else None


# ================= WF CONDITIONS =================


def should_fire_short(candles: List[Dict[str, Any]]) -> bool:
    if len(candles) < 60:
        return False

    c_last = candles[:-1]
    c_prev = candles[:-2]
    last_closed = candles[-2]

    try:
        m1, s1, _ = cm_macd(c_last, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        m0, s0, _ = cm_macd(c_prev, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    except Exception:
        return False

    if not ((m0 >= s0) and (m1 < s1)):
        return False
    if s1 <= 0:
        return False

    try:
        _, upper, _, _ = bollinger(c_last, BB_PERIOD, BB_MULT)
    except Exception:
        return False

    return float(last_closed["high"]) >= float(upper) * (1.0 - EPS)


def should_fire_long(candles: List[Dict[str, Any]]) -> bool:
    if len(candles) < 60:
        return False

    c_last = candles[:-1]
    c_prev = candles[:-2]
    last_closed = candles[-2]

    try:
        m1, s1, _ = cm_macd(c_last, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        m0, s0, _ = cm_macd(c_prev, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    except Exception:
        return False

    if not ((m0 <= s0) and (m1 > s1)):
        return False
    if s1 >= 0:
        return False

    try:
        _, _, lower, _ = bollinger(c_last, BB_PERIOD, BB_MULT)
    except Exception:
        return False

    return float(last_closed["low"]) <= float(lower) * (1.0 + EPS)


# ================= SIGNAL BUILD + EXECUTION =================


def build_and_store_signal(
    symbol: str, candles: List[Dict[str, Any]], wf_trend: str
) -> None:
    last_closed = candles[-2]
    sig_ts = candle_ts(last_closed)
    if sig_ts is None:
        logging.info(f"{symbol}: skipped (no candle ts)")
        return

    conn = get_conn()
    try:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT COUNT(*) FROM signals
            WHERE symbol=? AND status IN ('pending_entry','active')
            """,
            (symbol,),
        )
        if cur.fetchone()[0] > 0:
            logging.info(f"{symbol}: skipped (duplicate symbol)")
            return

        cur.execute("SELECT COUNT(*) FROM signals WHERE status='active'")
        open_trades = cur.fetchone()[0]

        cur.execute(
            """
            SELECT COALESCE(SUM(ABS(sl-entry)/entry),0)
            FROM signals
            WHERE status='active'
            """
        )
        portfolio_risk = cur.fetchone()[0]

    finally:
        conn.close()

    risk = RiskManager(RiskConfig())

    if not risk.can_open_trade(open_trades, portfolio_risk):
        logging.info(
            f"{symbol}: skipped (risk) open_trades={open_trades} "
            f"portfolio_risk={portfolio_risk:.4f}"
        )
        return

    last_price = float(last_closed["close"])
    tick = get_tick_size(symbol)
    entry = round_price_to_tick(last_price, tick, direction="nearest")

    trade_trend = (
        "UP"
        if (INVERT_STRATEGY and wf_trend == "DOWN")
        else "DOWN" if (INVERT_STRATEGY and wf_trend == "UP") else wf_trend
    )

    if trade_trend == "UP":
        sl = entry * (1 - SL_PCT)
        tp = entry * (1 + TP_PCT)
        side = "Buy"
    else:
        sl = entry * (1 + SL_PCT)
        tp = entry * (1 - TP_PCT)
        side = "Sell"

    sl = round_price_to_tick(sl, tick, direction="nearest")
    tp = round_price_to_tick(tp, tick, direction="nearest")

    signal_id = f"{symbol}|{sig_ts}|{trade_trend}|{STRAT_TAG}"

    db_signal = {
        "id": signal_id,
        "created_ts_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "signal_tf": TIMEFRAME,
        "trend": trade_trend,
        "entry_mode": "MARKET",
        "entry": float(entry),
        "sl": float(sl),
        "tp": float(tp),
        "tp1": None,
        "tp2": None,
        "sl_be": None,
        "tp1_hit": 0,
        "tp1_hit_ts": None,
        "tick": float(tick),
        "risk": abs(sl - entry),
        "signal_candle_ts": int(sig_ts),
        "raw_text": "",
        "status": "pending_entry",
    }

    conn = get_conn()
    try:
        upsert_signal(conn, db_signal)
        conn.commit()
    finally:
        conn.close()

    if OBSERVE_ONLY:
        logging.info(f"{symbol}: signal stored (observe only)")
        return

    position_usdt = risk.position_size_usdt()

    executor.open_trade(
        symbol=symbol,
        side=side,
        position_usdt=position_usdt,
        leverage=risk.cfg.leverage,
        sl_pct=SL_PCT,
        tp_pct=TP_PCT,
    )

    logging.info(
        f"{symbol}: trade executed | 4H | pos={position_usdt} | trend={trade_trend}"
    )


# ================= MAIN LOOP =================


def main():
    logging.info("WF MACD+BB 4H live generator + execution started")
    last_seen_ts: Dict[str, int] = {}

    while True:
        for symbol in WATCHLIST:
            try:
                candles = get_candles(symbol, TIMEFRAME, limit=200)
                if not candles or len(candles) < 60:
                    logging.debug(f"{symbol}: skipped (not enough candles)")
                    continue

                ts = candle_ts(candles[-2])
                if ts is None or last_seen_ts.get(symbol) == ts:
                    continue
                last_seen_ts[symbol] = ts

                if should_fire_short(candles):
                    build_and_store_signal(symbol, candles, wf_trend="DOWN")
                elif should_fire_long(candles):
                    build_and_store_signal(symbol, candles, wf_trend="UP")
                else:
                    logging.debug(f"{symbol}: no signal conditions met")

            except Exception as e:
                logging.exception(f"{symbol}: error: {e}")

            time.sleep(REQUEST_SLEEP)

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
