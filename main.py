import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from alerts import send_alert
from bybit_api import get_candles, get_tick_size, round_price_to_tick
from config import (
    ATR_PERIOD,
    ATR_STOP_MULT,  # множитель ATR для стоп-буфера
    BB_MULT,
    BB_PERIOD,
    EMA_FAST,
    EMA_SLOW,
    ENTRY_123_MODE,  # режим 1-2-3 ("WICK"/"CLOSE")
    ENTRY_MODE,  # "BREAKOUT" / "MARKET"
    MACD_FAST,
    MACD_SIGNAL,
    MACD_SLOW,
    MACD_USE_HIST,
    MIN_ATR_PCT,
    MIN_VOLUME_MULT,
    OBSERVE_ONLY,
    OBV_SLOPE_LEN,
    RR_RATIO,  # RR для TP
    RSI_MAX_FOR_LONG,
    RSI_MIN_FOR_SHORT,
    RSI_PERIOD,
    TARGET_CROSS_MODE,
    TARGET_LEVELS,
    TIMEFRAME,
    USE_MACD_FILTER,
    USE_OBV_FILTER,
    # ... existing ...
    USE_RSI_FILTER,
    WATCHLIST,
)
from db import get_conn, upsert_signal, upsert_signal_features
from indicators import atr, bollinger, ema, macd, obv, rsi
from signal_log import append_signal
from strategy import entry_123
from structure import pullback_candles

print("[BOOT] main.py reached after imports", flush=True)

POLL_SECONDS = 60 * 5  # или 60*10

SIGNAL_COOLDOWN = 60 * 60
LEVEL_ALERT_COOLDOWN = 60 * 60

REQUEST_SLEEP = 0.15  # пауза между символами
RATE_LIMIT_SLEEP = 20  # пауза если поймали ErrCode 10006

# отдельный cooldown ТОЛЬКО ДЛЯ ЛОГА "signal suppressed"
SUPPRESSED_LOG_COOLDOWN = 60 * 15  # 15 минут
LAST_SUPPRESSED_LOG_TS: Dict[Tuple[str, str], float] = {}

VOLUME_AVG_WINDOW = 20
EMA_WARMUP_MULT = 5

LAST_SIGNAL_TS: Dict[Tuple[str, str], float] = {}
LAST_SIGNAL_CANDLE_ID: Dict[Tuple[str, str], Any] = {}
LAST_LEVEL_ALERT_TS: Dict[Tuple[str, float, str], float] = {}

# анти-спам отказов: (symbol, reason_key) -> candle_id
LAST_REJECT_CANDLE_ID: Dict[Tuple[str, str], Any] = {}

logging.basicConfig(
    level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s"
)


print("RUNNING FILE:", __file__)
print("CWD:", os.getcwd())


class CandleAdapter:
    TS_KEYS = ("timestamp", "time", "t", "open_time", "start", "startTime", "ts")
    O_KEYS = ("open", "o")
    H_KEYS = ("high", "h")
    L_KEYS = ("low", "l")
    C_KEYS = ("close", "c")
    V_KEYS = ("volume", "v", "vol")

    @staticmethod
    def _pick(d: Dict[str, Any], keys, default=None):
        for k in keys:
            if k in d:
                return d[k]
        return default

    @staticmethod
    def normalize(c: Dict[str, Any]) -> Dict[str, Any]:
        def to_float(x):
            if x is None:
                return None
            try:
                return float(x)
            except Exception:
                return None

        ts = CandleAdapter._pick(c, CandleAdapter.TS_KEYS, None)
        o = to_float(CandleAdapter._pick(c, CandleAdapter.O_KEYS, None))
        h = to_float(CandleAdapter._pick(c, CandleAdapter.H_KEYS, None))
        low = to_float(CandleAdapter._pick(c, CandleAdapter.L_KEYS, None))
        close = to_float(CandleAdapter._pick(c, CandleAdapter.C_KEYS, None))
        v = to_float(CandleAdapter._pick(c, CandleAdapter.V_KEYS, None))

        return {
            "ts": ts,
            "open": o,
            "high": h,
            "low": low,
            "close": close,
            "volume": v,
            "_raw": c,
        }


def normalize_candles(raw: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for c in raw:
        nc = CandleAdapter.normalize(c)
        if any(nc.get(k) is None for k in ("open", "high", "low", "close", "volume")):
            continue
        out.append(nc)

    # в хронологию (старые -> новые)
    if len(out) >= 2 and out[0].get("ts") is not None and out[-1].get("ts") is not None:
        try:
            if out[0]["ts"] > out[-1]["ts"]:
                out = list(reversed(out))
        except Exception:
            pass

    return out


def candle_id(c: Dict[str, Any], fallback_index: int) -> Any:
    return c.get("ts") if c.get("ts") is not None else fallback_index


class LevelItem(TypedDict):
    price: float
    note: str


def ensure_levels_map(levels_cfg: Any) -> Dict[str, List[LevelItem]]:
    out: Dict[str, List[LevelItem]] = {}
    if not isinstance(levels_cfg, dict):
        return out

    for sym, lv in levels_cfg.items():
        if lv is None:
            continue

        items: List[LevelItem] = []

        # старый формат: число
        if isinstance(lv, (int, float, str)):
            try:
                items.append({"price": float(lv), "note": ""})
            except Exception:
                pass

        # старый формат: список чисел или список dict
        elif isinstance(lv, (list, tuple)):
            for x in lv:
                # новый формат внутри списка: {"price": ..., "note": ...}
                if isinstance(x, dict) and ("price" in x or "level" in x):
                    p = x.get("price", x.get("level"))
                    note = str(x.get("note", "")).strip()
                    try:
                        items.append({"price": float(p), "note": note})
                    except Exception:
                        continue
                else:
                    # число
                    try:
                        items.append({"price": float(x), "note": ""})
                    except Exception:
                        continue

        out[sym] = items

    return out


def should_send_signal(symbol: str, trend: str, cid: Any) -> bool:
    key = (symbol, trend)
    now = time.time()  # noqa: F821
    if LAST_SIGNAL_CANDLE_ID.get(key) == cid:
        return False
    if now - LAST_SIGNAL_TS.get(key, 0) < SIGNAL_COOLDOWN:
        return False
    return True


def mark_signal_sent(symbol: str, trend: str, cid: Any):
    key = (symbol, trend)
    LAST_SIGNAL_TS[key] = time.time()
    LAST_SIGNAL_CANDLE_ID[key] = cid


def should_send_level_alert(symbol: str, level: float, direction: str) -> bool:
    key = (symbol, float(level), direction)
    return (time.time() - LAST_LEVEL_ALERT_TS.get(key, 0)) >= LEVEL_ALERT_COOLDOWN


def mark_level_alert_sent(symbol: str, level: float, direction: str):
    key = (symbol, float(level), direction)
    LAST_LEVEL_ALERT_TS[key] = time.time()


def log_reject_once(symbol: str, reason_key: str, cid: Any, message: str):
    """
    Логирует отказ не чаще 1 раза на одну и ту же закрытую свечу (cid),
    отдельно по каждому reason_key.
    """
    key = (symbol, reason_key)
    if LAST_REJECT_CANDLE_ID.get(key) == cid:
        return
    LAST_REJECT_CANDLE_ID[key] = cid
    logging.info(message)


def log_suppressed_rarely(symbol: str, trend: str, message: str):
    """
    Лог "signal suppressed" делаем редким по времени (не по свечам),
    чтобы не засорял консоль.
    """
    key = (symbol, trend)
    now = time.time()
    if now - LAST_SUPPRESSED_LOG_TS.get(key, 0) < SUPPRESSED_LOG_COOLDOWN:
        return
    LAST_SUPPRESSED_LOG_TS[key] = now
    logging.info(message)


def process_symbol(symbol: str, candles: List[Dict[str, Any]]):
    min_need = max(EMA_SLOW + 5, ATR_PERIOD + 5, VOLUME_AVG_WINDOW + 5, 30)
    if len(candles) < min_need:
        logging.warning(f"{symbol}: not enough candles ({len(candles)} < {min_need})")
        return

    last_closed = candles[-2]
    last_cid = candle_id(last_closed, fallback_index=len(candles) - 2)

    last_price = last_closed["close"]
    last_vol = last_closed["volume"]

    if last_price is None or last_price <= 0:
        log_reject_once(
            symbol, "bad_price", last_cid, f"{symbol}: invalid last_price={last_price}"
        )
        return

    fast_len = min(len(candles), max(EMA_FAST + 1, EMA_FAST * EMA_WARMUP_MULT))
    slow_len = min(len(candles), max(EMA_SLOW + 1, EMA_SLOW * EMA_WARMUP_MULT))

    ema_fast_val = ema(candles[-fast_len:], EMA_FAST)
    ema_slow_val = ema(candles[-slow_len:], EMA_SLOW)

    trend: Optional[str] = None
    if ema_fast_val > ema_slow_val:
        trend = "UP"
    elif ema_fast_val < ema_slow_val:
        trend = "DOWN"
    else:
        log_reject_once(symbol, "flat_trend", last_cid, f"{symbol}: flat trend")
        return

    atr_val = atr(candles, ATR_PERIOD)
    atr_pct = atr_val / last_price if last_price else 0.0
    if atr_pct < MIN_ATR_PCT:
        log_reject_once(
            symbol,
            "atr_low",
            last_cid,
            f"{symbol}: ATR% too low ({atr_pct:.4%} < {MIN_ATR_PCT:.4%}) | "
            f"ATR={atr_val:.2e} price={last_price:.6g}",
        )
        return

    vol_window = [c["volume"] for c in candles[-(VOLUME_AVG_WINDOW + 2) : -2]]
    if len(vol_window) < VOLUME_AVG_WINDOW:
        log_reject_once(
            symbol, "vol_hist", last_cid, f"{symbol}: not enough volume history for avg"
        )
        return

    avg_vol = sum(vol_window) / len(vol_window)
    if last_vol < avg_vol * MIN_VOLUME_MULT:
        log_reject_once(
            symbol,
            "vol_low",
            last_cid,
            f"{symbol}: volume too low ({last_vol:.2f} < {avg_vol:.2f}*{MIN_VOLUME_MULT})",
        )
        return

    pb = pullback_candles(candles, trend, max_len=5, min_len=1, use_last_closed=True)
    if pb == 0 or pb > 5:
        log_reject_once(
            symbol,
            "pullback",
            last_cid,
            f"{symbol}: pullback={pb} invalid | trend={trend} | "
            f"close={last_price:.6g} ema{EMA_FAST}={ema_fast_val:.6g} ema{EMA_SLOW}={ema_slow_val:.6g}",
        )
        return

    ok_123, info_123 = entry_123(
        candles, trend, use_last_closed=True, mode=ENTRY_123_MODE, debug=True
    )
    if not ok_123:
        c1, c2, c3 = (
            info_123.get("c1", {}),
            info_123.get("c2", {}),
            info_123.get("c3", {}),
        )
        log_reject_once(
            symbol,
            "entry_123",
            last_cid,
            f"{symbol}: no 1-2-3 pattern | mode={info_123.get('mode')} | "
            f"cond_12={info_123.get('cond_12')} cond_23={info_123.get('cond_23')} | "
            f"reason={info_123.get('reason')} | "
            f"c1={c1} c2={c2} c3={c3}",
        )
        return
    # Python
    # --- Extra indicators (for filters + logging) ---
    rsi_val = None
    macd_line = macd_sig = macd_hist = None
    bb_mid = bb_upper = bb_lower = bb_width_pct = None
    obv_val = None
    obv_slope = None

    try:
        rsi_val = rsi(candles, RSI_PERIOD)
    except Exception:
        pass

    try:
        macd_line, macd_sig, macd_hist = macd(
            candles, MACD_FAST, MACD_SLOW, MACD_SIGNAL
        )
    except Exception:
        pass

    try:
        bb_mid, bb_upper, bb_lower, bb_width_pct = bollinger(
            candles, BB_PERIOD, BB_MULT
        )
    except Exception:
        pass

    if USE_OBV_FILTER:
        try:
            w = candles[-max(OBV_SLOPE_LEN, 5) :]
            obv_val = obv(w)
            # простой наклон: OBV(last_window) - OBV(first_half)
            first_half = w[: max(2, len(w) // 2)]
            obv_slope = obv(w) - obv(first_half)
        except Exception:
            obv_val = None
            obv_slope = None

    # --- Apply filters (make them affect entries) ---
    logging.info(f"{symbol}: REACHED filters block (last_cid={last_cid})")
    if USE_RSI_FILTER and rsi_val is not None:
        if trend == "UP" and rsi_val >= RSI_MAX_FOR_LONG:
            log_reject_once(
                symbol,
                "rsi_overbought",
                last_cid,
                f"{symbol}: RSI too high for LONG ({rsi_val:.2f} >= {RSI_MAX_FOR_LONG})",
            )
            return
        if trend == "DOWN" and rsi_val <= RSI_MIN_FOR_SHORT:
            log_reject_once(
                symbol,
                "rsi_oversold",
                last_cid,
                f"{symbol}: RSI too low for SHORT ({rsi_val:.2f} <= {RSI_MIN_FOR_SHORT})",
            )
            return

    if (
        USE_MACD_FILTER
        and macd_hist is not None
        and macd_line is not None
        and macd_sig is not None
    ):
        if MACD_USE_HIST:
            if trend == "UP" and macd_hist <= 0:
                log_reject_once(
                    symbol,
                    "macd_bad",
                    last_cid,
                    f"{symbol}: MACD hist not bullish ({macd_hist:.6g} <= 0)",
                )
                return
            if trend == "DOWN" and macd_hist >= 0:
                log_reject_once(
                    symbol,
                    "macd_bad",
                    last_cid,
                    f"{symbol}: MACD hist not bearish ({macd_hist:.6g} >= 0)",
                )
                return
        else:
            if trend == "UP" and macd_line <= macd_sig:
                log_reject_once(
                    symbol,
                    "macd_bad",
                    last_cid,
                    f"{symbol}: MACD line <= signal ({macd_line:.6g} <= {macd_sig:.6g})",
                )
                return
            if trend == "DOWN" and macd_line >= macd_sig:
                log_reject_once(
                    symbol,
                    "macd_bad",
                    last_cid,
                    f"{symbol}: MACD line >= signal ({macd_line:.6g} >= {macd_sig:.6g})",
                )
                return

    # Python
    # --- Apply filters (make them affect entries) ---

    # ... твои RSI/MACD фильтры как есть ...

    # NEW: require BB + MACD to exist (skip old-format signals)
    if bb_width_pct is None or macd_hist is None:
        log_reject_once(
            symbol,
            "no_bb_macd",
            last_cid,
            f"{symbol}: missing indicators for regime filter (bb_width_pct={bb_width_pct}, macd_hist={macd_hist})",
        )
        return

    # NEW: best-regime filter from your stats
    # IMPORTANT: bb_width_pct and atr_pct are FRACTIONS in your message (printed with .3%),
    # so 2.0% == 0.02 and 0.8% == 0.008.
    if bb_width_pct < 0.015:
        log_reject_once(
            symbol,
            "bb_regime",
            last_cid,
            f"{symbol}: BB width too small for regime ({bb_width_pct:.3%} < 1.500%)",
        )
        return

    if atr_pct > 0.01:
        log_reject_once(
            symbol,
            "atr_regime",
            last_cid,
            f"{symbol}: ATR% too high for regime ({atr_pct:.3%} > 1.000%)",
        )
        return

    # твой BB фильтр можно оставить, но тогда он становится избыточным:
    # if USE_BB_FILTER and bb_width_pct is not None:
    #     if bb_width_pct < BB_MIN_WIDTH_PCT: ...

    if USE_OBV_FILTER and obv_slope is not None:
        if trend == "UP" and obv_slope <= 0:
            log_reject_once(
                symbol,
                "obv_bad",
                last_cid,
                f"{symbol}: OBV slope not positive ({obv_slope:.6g})",
            )
            return
        if trend == "DOWN" and obv_slope >= 0:
            log_reject_once(
                symbol,
                "obv_bad",
                last_cid,
                f"{symbol}: OBV slope not negative ({obv_slope:.6g})",
            )
            return

    # сетап есть, но отправлять не будем из-за dedup/cooldown
    if not should_send_signal(symbol, trend, last_cid):
        log_suppressed_rarely(
            symbol, trend, f"{symbol}: signal suppressed (dedup/cooldown)"
        )
        return

    # --- Trade plan (Entry / SL / TP) ---
    c3 = candles[-2]  # последняя закрытая

    # tick size (Bybit perp)
    try:
        tick = get_tick_size(symbol)
    except Exception as e:
        log_reject_once(
            symbol, "tick_error", last_cid, f"{symbol}: tick size error: {e}"
        )
        return

    entry_mode_u = str(ENTRY_MODE).upper().strip()

    if entry_mode_u == "MARKET":
        # вход по рынку (условно по close последней закрытой)
        entry = round_price_to_tick(last_price, tick, direction="nearest")
    else:
        # BREAKOUT: стоп-вход "за уровень" на 1 тик
        if trend == "UP":
            entry_raw = c3["high"] + tick
            entry = round_price_to_tick(entry_raw, tick, direction="up")
        else:
            entry_raw = c3["low"] - tick
            entry = round_price_to_tick(entry_raw, tick, direction="down")

    # --- Stop: за противоположный экстремум c3 + ATR буфер ---
    atr_buffer = atr_val * float(ATR_STOP_MULT)
    if trend == "UP":
        stop_raw = c3["low"] - atr_buffer
        stop = round_price_to_tick(stop_raw, tick, direction="down")
    else:
        stop_raw = c3["high"] + atr_buffer
        stop = round_price_to_tick(stop_raw, tick, direction="up")

    risk = abs(entry - stop)
    if risk <= 0:
        log_reject_once(
            symbol,
            "bad_risk",
            last_cid,
            f"{symbol}: bad risk (entry={entry}, stop={stop})",
        )
        return

    # FBR plan: TP1=+1R (close 60%), TP2=+2R (close rest)
    if trend == "UP":
        tp1_raw = entry + 1.0 * risk
        tp2_raw = entry + 2.0 * risk
    else:
        tp1_raw = entry - 1.0 * risk
        tp2_raw = entry - 2.0 * risk

    tp1 = round_price_to_tick(tp1_raw, tick, direction="nearest")
    tp2 = round_price_to_tick(tp2_raw, tick, direction="nearest")

    # SL to BE after TP1 (buffer = 0)
    sl_be = round_price_to_tick(entry, tick, direction="nearest")

    # legacy field (if you still print TP:)
    tp = tp2

    # --- Индикаторы (должны быть посчитаны выше в process_symbol): ---
    # rsi_val, macd_line, macd_sig, macd_hist, bb_mid, bb_upper, bb_lower, bb_width_pct, obv_val
    # и константы RSI_PERIOD, MACD_FAST, MACD_SLOW, MACD_SIGNAL, BB_PERIOD, BB_MULT

    def _fmt_num(x, fmt: str) -> str:
        """Безопасный форматтер: если None -> 'n/a'."""
        if x is None:
            return "n/a"
        try:
            return format(float(x), fmt)
        except Exception:
            return "n/a"

    extra_txt = (
        f"RSI({RSI_PERIOD}): {_fmt_num(rsi_val, '.2f')}\n"
        f"MACD({MACD_FAST},{MACD_SLOW},{MACD_SIGNAL}): hist={_fmt_num(macd_hist, '.3e')}\n"
        f"BB({BB_PERIOD},{BB_MULT}): width={_fmt_num(bb_width_pct, '.3%')}\n"
    )

    msg = (
        f"📈 SIGNAL: {symbol} {trend}\n"
        f"Close({TIMEFRAME}m): {last_price:.6g}\n"
        f"1-2-3 mode: {ENTRY_123_MODE}\n"
        f"EMA{EMA_FAST}: {ema_fast_val:.6g} | EMA{EMA_SLOW}: {ema_slow_val:.6g}\n"
        f"ATR({ATR_PERIOD}): {atr_val:.2e} ({atr_pct:.3%})\n"
        f"Volume: {last_vol:.2f} (avg {avg_vol:.2f} x{MIN_VOLUME_MULT})\n"
        f"Pullback: {pb}\n"
        f"{extra_txt}\n"
        f"Plan ({entry_mode_u}):\n"
        f"Tick: {tick}\n"
        f"Entry: {entry:.6g}\n"
        f"SL: {stop:.6g} (ATR buf {ATR_STOP_MULT}x)\n"
        f"TP: {tp:.6g} (RR {RR_RATIO}:1)\n"
        f"Risk: {risk:.6g}"
    )

    # --- SQLite: сохраняем сигнал (и фичи) ---
    sig_ts = int(last_closed.get("ts")) if last_closed.get("ts") is not None else None
    if sig_ts is not None:
        logging.info(f"{symbol}: signal_candle_ts={sig_ts} digits={len(str(sig_ts))}")

    signal_id = f"{symbol}|{sig_ts}|{trend}"

    db_signal = {
        "id": signal_id,
        "created_ts_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "signal_tf": str(TIMEFRAME),
        "trend": trend,
        "entry_mode": entry_mode_u,
        "entry": float(entry),
        "sl": float(stop),
        # legacy TP (пусть будет TP2)
        "tp": float(tp2),
        # new fields for TP1/TP2/BE logic
        "tp1": float(tp1),
        "tp2": float(tp2),
        "sl_be": float(sl_be),
        "tp1_hit": 0,
        "tp1_hit_ts": None,
        "tick": float(tick),
        "risk": float(risk),
        "signal_candle_ts": sig_ts,  # ms
        "raw_text": msg,
        "status": "pending_entry",
    }

    features_row = {
        "signal_id": signal_id,
        "created_ts_utc": db_signal["created_ts_utc"],
        "symbol": symbol,
        "signal_candle_ts": sig_ts,
        "rsi14": float(rsi_val) if rsi_val is not None else None,
        "macd": float(macd_line) if macd_line is not None else None,
        "macd_signal": float(macd_sig) if macd_sig is not None else None,
        "macd_hist": float(macd_hist) if macd_hist is not None else None,
        "bb_mid": float(bb_mid) if bb_mid is not None else None,
        "bb_upper": float(bb_upper) if bb_upper is not None else None,
        "bb_lower": float(bb_lower) if bb_lower is not None else None,
        "bb_width_pct": float(bb_width_pct) if bb_width_pct is not None else None,
        "obv": float(obv_val) if obv_val is not None else None,
        "atr": float(atr_val),
        "atr_pct": float(atr_pct),
        "ema_fast": float(ema_fast_val),
        "ema_slow": float(ema_slow_val),
        "avg_vol": float(avg_vol),
        "last_vol": float(last_vol),
    }

    try:
        conn = get_conn()
        logging.info(
            f"DB path in runtime: {conn.execute('PRAGMA database_list').fetchall()}"
        )
        logging.info(f"{symbol}: WILL SAVE SIGNAL id={signal_id}")
        try:
            upsert_signal(conn, db_signal)  # теперь внутри BEGIN IMMEDIATE + retry
            upsert_signal_features(
                conn, features_row
            )  # теперь внутри BEGIN IMMEDIATE + retry
        finally:
            conn.close()
        logging.info(f"{symbol}: SAVED SIGNAL id={signal_id}")
    except Exception:
        logging.exception(f"{symbol}: DB upsert failed")

    # --- alerts / observe ---
    logging.info(msg)
    logging.info(f"{symbol}: WILL SEND ALERT observe_only={OBSERVE_ONLY}")
    if not OBSERVE_ONLY:
        send_alert(msg)

    mark_signal_sent(symbol, trend, last_cid)

    # если хочешь полностью уйти от CSV — просто удали append_signal ниже
    signal_for_log = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "timeframe": TIMEFRAME,
        "trend": trend,
        "entry_mode": entry_mode_u,
        "entry": entry,
        "sl": stop,
        "tp": tp,
        "risk": risk,
        "tick": tick,
        "atr": atr_val,
        "atr_pct": atr_pct,
        "ema_fast": ema_fast_val,
        "ema_slow": ema_slow_val,
        "last_close": last_price,
        "last_candle_ts": last_closed.get("ts"),
        "raw_text": msg,
    }
    append_signal(signal_for_log)


def process_target_levels(
    levels_map: Dict[str, List[Dict[str, Any]]],
    candles_cache: Dict[str, List[Dict[str, Any]]],
):
    mode = str(TARGET_CROSS_MODE).upper().strip()
    if mode != "CLOSE":
        mode = "CLOSE"

    for symbol, levels in levels_map.items():
        candles = candles_cache.get(symbol)

        # если в кэше нет — догружаем и кладём в кэш
        if not candles:
            try:
                raw = get_candles(symbol, TIMEFRAME, limit=50)
            except Exception as e:
                logging.warning(f"{symbol}: get_candles error (levels): {e}")
                continue

            if not raw:
                continue

            candles = normalize_candles(raw)
            if not candles:
                continue

            candles_cache[symbol] = candles

        if len(candles) < 3:
            continue

        last_closed = candles[-2]
        prev_closed = candles[-3]

        prev_close = prev_closed["close"]
        last_close = last_closed["close"]

        # новый формат: каждый уровень — dict {"price": ..., "note": ...}
        for item in levels:
            level = float(item["price"])
            note = str(item.get("note", "")).strip()

            up_cross = prev_close < level <= last_close
            down_cross = prev_close > level >= last_close

            if up_cross and should_send_level_alert(symbol, level, "UP"):
                note_txt = f"\n📝 {note}" if note else ""
                text = f"⚡ {symbol} закрылся ВЫШЕ уровня {level}. close={last_close}{note_txt}"
                logging.info(text)
                if not OBSERVE_ONLY:
                    send_alert(text)
                mark_level_alert_sent(symbol, level, "UP")

            if down_cross and should_send_level_alert(symbol, level, "DOWN"):
                note_txt = f"\n📝 {note}" if note else ""
                text = f"⚡ {symbol} закрылся НИЖЕ уровня {level}. close={last_close}{note_txt}"
                logging.info(text)
                if not OBSERVE_ONLY:
                    send_alert(text)
                mark_level_alert_sent(symbol, level, "DOWN")


def main():
    # init_db()  # Шаг 2: инициализация SQLite
    conn = get_conn()

    logging.info(
        f"DB PRAGMA database_list: {conn.execute('PRAGMA database_list').fetchall()}"
    )
    conn.close()
    logging.info("15-min Signal Bot started")

    if not OBSERVE_ONLY:
        send_alert("🚀 15-min Signal Bot запущен и работает!")
    else:
        logging.info("OBSERVE_ONLY=True (alerts disabled)")

    levels_map = ensure_levels_map(TARGET_LEVELS)

    while True:
        try:
            candles_cache: Dict[str, List[Dict[str, Any]]] = {}

            # 1) Получаем свечи и обрабатываем сигналы по каждому символу
            for symbol in WATCHLIST:
                try:
                    raw = get_candles(symbol, TIMEFRAME, limit=250)
                except Exception as e:
                    msg = str(e)
                    logging.warning(f"{symbol}: get_candles error: {e}")

                    # Rate limit / Too many visits
                    if "ErrCode: 10006" in msg or "Too many visits" in msg:
                        logging.warning(
                            f"Rate limit hit. Sleeping {RATE_LIMIT_SLEEP}s..."
                        )
                        time.sleep(RATE_LIMIT_SLEEP)

                    time.sleep(REQUEST_SLEEP)
                    continue

                if not raw:
                    logging.warning(f"{symbol}: no candles")
                    time.sleep(REQUEST_SLEEP)
                    continue

                candles = normalize_candles(raw)
                if len(candles) < 10:
                    logging.warning(f"{symbol}: too few normalized candles")
                    time.sleep(REQUEST_SLEEP)
                    continue

                candles_cache[symbol] = candles
                process_symbol(symbol, candles)

                time.sleep(REQUEST_SLEEP)

            # 2) Уровни (если заданы) — проверяем на том же кэше
            if levels_map:
                process_target_levels(levels_map, candles_cache)

            time.sleep(POLL_SECONDS)

        except Exception:
            logging.exception("Main loop error")
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
