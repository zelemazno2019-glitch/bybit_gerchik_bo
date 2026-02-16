# Python
from pybit.unified_trading import HTTP
import time
import math

# =============================
# НАСТРОЙКИ
# =============================
BYBIT_API_KEY = "31B6ZsmDBIbKUm6YFa"
BYBIT_API_SECRET = "9VPVeTIYw8JRRTCpC4ck5ex8mkOA0yfA6hRO"

print("KEY OK:", bool(BYBIT_API_KEY), bool(BYBIT_API_SECRET))

SYMBOL = "HUMAUSDT"
SIDE = "Sell"  # Buy или Sell
POSITION_USDT = 500  # 1% риска при депозите 500
LEVERAGE = 25

SL_PCT = 0.01
TP_PCT = 0.03

TESTNET = False
# =============================


session = HTTP(api_key=BYBIT_API_KEY, api_secret=BYBIT_API_SECRET, testnet=TESTNET)


def get_price(symbol):
    r = session.get_tickers(category="linear", symbol=symbol)
    return float(r["result"]["list"][0]["lastPrice"])


def get_qty(symbol, position_usdt):
    r = session.get_instruments_info(category="linear", symbol=symbol)
    info = r["result"]["list"][0]
    step = float(info["lotSizeFilter"]["qtyStep"])
    min_qty = float(info["lotSizeFilter"]["minOrderQty"])

    price = get_price(symbol)
    raw_qty = position_usdt / price
    qty = max(math.floor(raw_qty / step) * step, min_qty)
    return qty


def open_trade():
    price = get_price(SYMBOL)
    qty = get_qty(SYMBOL, POSITION_USDT)

    try:
        session.set_leverage(
            category="linear",
            symbol=SYMBOL,
            buyLeverage=str(LEVERAGE),
            sellLeverage=str(LEVERAGE),
        )
    except Exception as e:
        # Bybit code 110043 = leverage already set
        print("Leverage info:", e)
    print("=== REAL ORDER CHECK ===")
    print("SYMBOL:", SYMBOL)
    print("SIDE:", SIDE)
    print("POSITION_USDT:", POSITION_USDT)
    print("LEVERAGE:", LEVERAGE)
    print("SL %:", SL_PCT * 100)
    print("TP %:", TP_PCT * 100)
    print("========================")
    time.sleep(3)  # ⛔ 3 секунды на отмену (Ctrl+C)
    session.place_order(
        category="linear",
        symbol=SYMBOL,
        side=SIDE,
        orderType="Market",
        qty=str(qty),
        timeInForce="IOC",
    )

    time.sleep(0.2)

    if SIDE == "Buy":
        sl = price * (1 - SL_PCT)
        tp = price * (1 + TP_PCT)
    else:
        sl = price * (1 + SL_PCT)
        tp = price * (1 - TP_PCT)

    session.set_trading_stop(
        category="linear",
        symbol=SYMBOL,
        stopLoss=str(round(sl, 6)),
        takeProfit=str(round(tp, 6)),
        slTriggerBy="LastPrice",
        tpTriggerBy="LastPrice",
        reduceOnly=True,
    )

    print("✅ TRADE OPENED")
    print("symbol:", SYMBOL)
    print("side:", SIDE)
    print("qty:", qty)
    print("entry:", price)
    print("SL:", sl)
    print("TP:", tp)


if __name__ == "__main__":
    open_trade()
