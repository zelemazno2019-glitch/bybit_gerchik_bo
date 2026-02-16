# Python
import sqlite3

DB_PATH = "signals.db"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

query = """
SELECT
    sf.macd_cross_up,
    sf.macd_cross_down,
    s.exit_reason,
    s.pnl
FROM signal_features sf
JOIN signals s ON s.id = sf.signal_id
WHERE s.status = 'closed'
"""

rows = cur.execute(query).fetchall()

stats = {
    "CROSS_UP": {"win": 0, "loss": 0},
    "CROSS_DOWN": {"win": 0, "loss": 0},
}

for cross_up, cross_down, exit_reason, pnl in rows:
    if cross_up:
        key = "CROSS_UP"
    elif cross_down:
        key = "CROSS_DOWN"
    else:
        continue

    if pnl is not None and pnl > 0:
        stats[key]["win"] += 1
    else:
        stats[key]["loss"] += 1

conn.close()

for k, v in stats.items():
    total = v["win"] + v["loss"]
    if total == 0:
        continue
    winrate = v["win"] / total * 100
    print(
        f"{k}: total={total}, win={v['win']}, loss={v['loss']}, winrate={winrate:.1f}%"
    )
