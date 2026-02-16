# Python
import os
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")

load_dotenv(ENV_PATH)

BYBIT_API_KEY = os.getenv("BYBIT_API_KEY")
BYBIT_API_SECRET = os.getenv("BYBIT_API_SECRET")
print("CONFIG ENV PATH:", ENV_PATH)
print("CONFIG KEY OK:", bool(BYBIT_API_KEY), bool(BYBIT_API_SECRET))

if not BYBIT_API_KEY or not BYBIT_API_SECRET:
    raise RuntimeError("BYBIT_API_KEY / BYBIT_API_SECRET not set")

# Список пар для сканирования
WATCHLIST = [
    "BTCUSDT",
    "HUMAUSDT",
    "NOTUSDT",
    "APEUSDT",
    "RESOLVUSDT",
    "FARTCOINUSDT",
    "ETHUSDT",
    "XRPUSDT",
    "TONUSDT",
    "SOLUSDT",
    "PYTHUSDT",
    "BLURUSDT",
    "UMAUSDT",
    "DUSKUSDT",
    "ONDOUSDT",
    "1000PEPEUSDT",
    "WIFUSDT",
    "RUNEUSDT",
    "LTCUSDT",
    "GNOUSDT",
    "IPUSDT",
    "NXPCUSDT",
]

# Настройки таймфрейма
TIMEFRAME = "15"  # 15 минут

# Настройки стратегии
ATR_PERIOD = 14
MIN_ATR = 0.0  # минимальный ATR для сигнала
MIN_VOLUME_MULT = 0.1  # минимальный объём для сигнала (отношение к среднему)
# Python
# ATR как доля цены. Пример: 0.002 = 0.2%
MIN_ATR_PCT = 0.0005

EMA_FAST = 50
EMA_SLOW = 200

RISK_PER_TRADE = 0.01  # пока не используется, бот без торговли

STOP_BUFFER = 0.01
# Python
ENTRY_MODE = "BREAKOUT"  # "BREAKOUT" (на пробой) или "MARKET" (по close)
ATR_STOP_MULT = 1.0  # сколько ATR добавить к стопу как буфер
RR_RATIO = 2

# Закрытие можно выбирать вик или клоус Что это: ENTRY_123_MODE — это режим, по которому твой паттерн 1‑2‑3 подтверждает “пробой”:
# "WICK" — пробой считается по экстремуму свечи (high/low). Сигналов больше.
# "CLOSE" — пробой считается по закрытию свечи (close). Сигналов меньше, но подтверждение строже.
ENTRY_123_MODE = "WICK"  # или "CLOSE"

OBSERVE_ONLY = False  # True = только сигналы, без сделок
# Python
TARGET_CROSS_MODE = "CLOSE"  # "CLOSE" или "WICK"
# Python
USE_RSI_FILTER = True
RSI_PERIOD = 14
RSI_MAX_FOR_LONG = 70.0  # для UP
RSI_MIN_FOR_SHORT = 30.0  # для DOWN

USE_MACD_FILTER = True
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

USE_BB_FILTER = True
BB_PERIOD = 20
BB_MULT = 2.0
BB_MIN_WIDTH_PCT = 0.01  # 1% ширина (подстроим потом)

USE_OBV_FILTER = False  # можно включить позже
OBV_SLOPE_LEN = 20

# Python
# --- Extra filters (V1, no external providers) ---

USE_RSI_FILTER = True
RSI_PERIOD = 14
RSI_MAX_FOR_LONG = 70.0  # UP: не входить если RSI слишком высокий
RSI_MIN_FOR_SHORT = 30.0  # DOWN: не входить если RSI слишком низкий

USE_MACD_FILTER = True
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MACD_USE_HIST = True  # если True: фильтр по hist

USE_BB_FILTER = True
BB_PERIOD = 20
BB_MULT = 2.0
BB_MIN_WIDTH_PCT = 0.008  # 0.8% (мягко). Подстроим позже.

USE_OBV_FILTER = False  # можно включить позже
OBV_SLOPE_LEN = 20
# Уровни для Telegram уведомлений
TARGET_LEVELS = {
    "APEUSDT": [
        {
            "price": 0.2182,
            "note": "Вход по данной сделке",
        },  # пример уровня, меняешь на нужный и пошешь текст
        {"price": 0.22, "note": "Сопротивление / фиксация"},
        {"price": 0.19226, "note": "Сопротивление / фиксация"},
    ],
    "HUMAUSDT": [
        {"price": 0.02776, "note": "Вход по данной сделке"},
        {"price": 0.02830, "note": "Уровень из H4"},
        {"price": 0.02618, "note": "Мин"},
        {"price": 0.02691, "note": "Макс"},
    ],
    "NOTUSDT": [
        {"price": 0.0005778, "note": "Уровень из H4"},
        {"price": 0.0005779, "note": "Уровень из H4"},
    ],
    "DUSKUSDT": [
        {"price": 0.05237, "note": "Уровень из H4"},
        {"price": 0.0005779, "note": "Уровень из H4"},
    ],
    # Добавляй другие пары по желанию
}
print("CONFIG KEY OK:", bool(BYBIT_API_KEY), bool(BYBIT_API_SECRET))
