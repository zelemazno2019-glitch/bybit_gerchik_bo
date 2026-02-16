# Python
import sqlite3

c = sqlite3.connect("marketdata.sqlite")
cur = c.cursor()

rows = cur.execute("""
SELECT
  CASE
    WHEN f.bb_width_pct < 0.01 THEN '<1%'
    WHEN f.bb_width_pct < 0.02 THEN '1-2%'
    WHEN f.bb_width_pct < 0.03 THEN '2-3%'
    WHEN f.bb_width_pct < 0.05 THEN '3-5%'
    ELSE '>=5%'
  END as bin,
  SUM(CASE WHEN s.status='win' THEN 1 ELSE 0 END) as win,
  SUM(CASE WHEN s.status='loss' THEN 1 ELSE 0 END) as loss
FROM signals s
JOIN signal_features f ON f.signal_id = s.id
WHERE s.status IN ('win','loss')
GROUP BY bin
ORDER BY
  CASE bin
    WHEN '<1%' THEN 1
    WHEN '1-2%' THEN 2
    WHEN '2-3%' THEN 3
    WHEN '3-5%' THEN 4
    ELSE 5
  END
""").fetchall()

print(rows)
c.close()