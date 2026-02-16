# Python
import csv
import os
from datetime import datetime, timezone
from typing import Dict, Any

LOG_PATH = "signals.csv"

FIELDS = [
    "id",
    "created_ts_utc",
    "symbol", "signal_tf", "trend",
    "entry_mode",
    "entry", "sl", "tp",
    "tick", "risk",
    "signal_candle_ts",   # ts последней ЗАКРЫТОЙ 15m свечи, по которой создан сигнал
    "raw_text",
]

def append_signal(signal: Dict[str, Any], path: str = LOG_PATH) -> None:
    is_new = not os.path.exists(path)

    # простой уникальный id (символ + ts сигнальной свечи + тренд)
    sid = f"{signal['symbol']}|{signal.get('signal_candle_ts')}|{signal['trend']}"

    row = {
        "id": sid,
        "created_ts_utc": datetime.now(timezone.utc).isoformat(),
        **{k: signal.get(k) for k in FIELDS if k not in ("id", "created_ts_utc")}
    }

    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if is_new:
            w.writeheader()
        w.writerow(row)