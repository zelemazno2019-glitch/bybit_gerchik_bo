# Python
import time
import math
from pybit.unified_trading import HTTP


MIN_ALLOWED_LEVERAGE = 10


class BybitExecutor:
    def __init__(
        self,
        api_key: str,
        api_secret: str,
        testnet: bool = False,
    ):
        self.session = HTTP(
            api_key=api_key,
            api_secret=api_secret,
            testnet=testnet,
        )

    # -------- helpers --------

    def _get_price(self, symbol: str) -> float:
        r = self.session.get_tickers(category="linear", symbol=symbol)
        return float(r["result"]["list"][0]["lastPrice"])

    def _get_instrument_info(self, symbol: str) -> dict:
        r = self.session.get_instruments_info(category="linear", symbol=symbol)
        return r["result"]["list"][0]

    def _get_qty(self, symbol: str, position_usdt: float) -> float:
        info = self._get_instrument_info(symbol)
        step = float(info["lotSizeFilter"]["qtyStep"])
        min_qty = float(info["lotSizeFilter"]["minOrderQty"])

        price = self._get_price(symbol)
        raw_qty = position_usdt / price
        return max(math.floor(raw_qty / step) * step, min_qty)

    def _get_max_leverage(self, symbol: str) -> int:
        info = self._get_instrument_info(symbol)
        return int(float(info["leverageFilter"]["maxLeverage"]))

    def _close_position_market(self, symbol: str, side: str):
        close_side = "Sell" if side == "Buy" else "Buy"
        self.session.place_order(
            category="linear",
            symbol=symbol,
            side=close_side,
            orderType="Market",
            qty="0",
            reduceOnly=True,
            timeInForce="IOC",
        )

    # -------- main --------

    def open_trade(
        self,
        symbol: str,
        side: str,
        position_usdt: float,
        leverage: int,
        sl_pct: float,
        tp_pct: float,
    ):
        # ----- leverage safety -----
        max_lev = self._get_max_leverage(symbol)
        actual_leverage = min(leverage, max_lev)

        if actual_leverage < MIN_ALLOWED_LEVERAGE:
            raise RuntimeError(
                f"{symbol}: skipped (max leverage {max_lev} < min {MIN_ALLOWED_LEVERAGE})"
            )

        try:
            self.session.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(actual_leverage),
                sellLeverage=str(actual_leverage),
            )
        except Exception:
            pass

        
# ----- open position (REVERSE STRATEGY) -----
        price = self._get_price(symbol)
        qty = self._get_qty(symbol, position_usdt)
        
        # 1. РЕВЕРС: Инвертируем направление сигнала
        reverse_side = "Sell" if side == "Buy" else "Buy"
        
        # 2. РАСЧЕТ УРОВНЕЙ: 1% Стоп и 3% Тейк
        if reverse_side == "Buy":
            # Для Лонга: Тейк выше, Стоп ниже
            final_sl = round(price * 0.99, 4) # Замени 4 на точность тика если есть переменная
            final_tp = round(price * 1.03, 4)
        else:
            # Для Шорта: Тейк ниже, Стоп выше
            final_sl = round(price * 1.01, 4)
            final_tp = round(price * 0.97, 4)

        # 3. ОТПРАВКА ОРДЕРА
        self.session.place_order(
            category="linear",
            symbol=symbol,
            side=reverse_side,      # Используем реверс
            orderType="Market",
            qty=str(qty),
            takeProfit=str(final_tp), # Добавляем Тейк 3%
            stopLoss=str(final_sl),   # Добавляем Стоп 1%
            tpTriggerBy="LastPrice",
            slTriggerBy="LastPrice",
            timeInForce="IOC",
            reduceOnly=False,
        )

        time.sleep(0.3)

        # ----- SL / TP -----
        if side == "Buy":
            sl = price * (1 - sl_pct)
            tp = price * (1 + tp_pct)
        else:
            sl = price * (1 + sl_pct)
            tp = price * (1 - tp_pct)

        r = self.session.set_trading_stop(
            category="linear",
            symbol=symbol,
            stopLoss=str(round(sl, 6)),
            takeProfit=str(round(tp, 6)),
            slTriggerBy="LastPrice",
            tpTriggerBy="LastPrice",
            reduceOnly=True,
        )

        # ----- hard safety: if SL/TP failed -> close -----
        if not r or r.get("retCode") not in (0, "0"):
            self._close_position_market(symbol, side)
            raise RuntimeError(f"{symbol}: SL/TP set failed, position force-closed")
