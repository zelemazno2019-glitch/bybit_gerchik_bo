# Python
import sqlite3
from datetime import datetime, timedelta, timezone

import requests

from db import get_conn, init_db
from env import TG_BOT_TOKEN, TG_CHAT_ID


def q_one(conn: sqlite3.Connection, sql: str, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur.fetchone()[0]


def q_all(conn: sqlite3.Connection, sql: str, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur.fetchall()


def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    r = requests.post(url, json={"chat_id": TG_CHAT_ID, "text": text}, timeout=20)
    r.raise_for_status()


def fmt_pct(x: float) -> str:
    return f"{x:.2f}%"


def trend_ru(trend: str) -> str:
    if trend == "UP":
        return "ВВЕРХ (UP)"
    if trend == "DOWN":
        return "ВНИЗ (DOWN)"
    return str(trend)


def build_report_text() -> str:
    conn = get_conn()
    try:
        # ---- время ----
        now_utc = datetime.now(timezone.utc)
        since_dt_utc = now_utc - timedelta(hours=24)
        since_iso = since_dt_utc.isoformat()
        since_ms = int(since_dt_utc.timestamp() * 1000)

        now_str = now_utc.strftime("%Y-%m-%d %H:%M UTC")
        since_str = since_dt_utc.strftime("%Y-%m-%d %H:%M UTC")

        # ---- ALL TIME ----
        total = q_one(conn, "SELECT COUNT(*) FROM signals")
        by_status = dict(
            q_all(conn, "SELECT status, COUNT(*) FROM signals GROUP BY status")
        )

        win = by_status.get("win", 0)
        loss = by_status.get("loss", 0)
        expired = by_status.get("expired", 0)
        pending = by_status.get("pending_entry", 0)
        active = by_status.get("active", 0)

        closed_total = win + loss + expired
        open_total = pending + active

        denom = win + loss
        winrate = (win / denom * 100.0) if denom else 0.0

        per_trend_all = q_all(
            conn,
            """
            SELECT trend,
                   SUM(CASE WHEN status='win' THEN 1 ELSE 0 END) AS w,
                   SUM(CASE WHEN status='loss' THEN 1 ELSE 0 END) AS l
            FROM signals
            GROUP BY trend
        """,
        )

        per_symbol_all = q_all(
            conn,
            """
            SELECT symbol,
                   SUM(CASE WHEN status='win' THEN 1 ELSE 0 END) AS w,
                   SUM(CASE WHEN status='loss' THEN 1 ELSE 0 END) AS l,
                   SUM(CASE WHEN status='expired' THEN 1 ELSE 0 END) AS e
            FROM signals
            GROUP BY symbol
            ORDER BY (w + l) DESC, w DESC
            LIMIT 20
        """,
        )

        # ---- LAST 24H ----
        new_signals_24h = q_one(
            conn,
            """
            SELECT COUNT(*)
            FROM signals
            WHERE created_ts_utc >= ?
        """,
            (since_iso,),
        )

        # Новые сигналы за 24ч по направлению
        new_by_trend_24h = q_all(
            conn,
            """
            SELECT trend, COUNT(*) AS cnt
            FROM signals
            WHERE created_ts_utc >= ?
            GROUP BY trend
            ORDER BY cnt DESC
        """,
            (since_iso,),
        )

        # Новые сигналы за 24ч по символам (TOP-10)
        new_by_symbol_24h = q_all(
            conn,
            """
            SELECT symbol, COUNT(*) AS cnt
            FROM signals
            WHERE created_ts_utc >= ?
            GROUP BY symbol
            ORDER BY cnt DESC, symbol ASC
            LIMIT 10
        """,
            (since_iso,),
        )

        # Открытые из тех, что созданы за последние 24 часа
        open_created_24h = q_one(
            conn,
            """
            SELECT COUNT(*)
            FROM signals
            WHERE created_ts_utc >= ?
              AND status IN ('pending_entry','active')
        """,
            (since_iso,),
        )

        # Закрытия за последние 24 часа (это же "дельта" для all-time по закрытиям)
        closed_24h = dict(
            q_all(
                conn,
                """
            SELECT status, COUNT(*)
            FROM signals
            WHERE status IN ('win','loss','expired')
              AND exit_ts IS NOT NULL
              AND exit_ts >= ?
            GROUP BY status
        """,
                (since_ms,),
            )
        )

        win_24h = closed_24h.get("win", 0)
        loss_24h = closed_24h.get("loss", 0)
        expired_24h = closed_24h.get("expired", 0)
        closed_total_24h = win_24h + loss_24h + expired_24h

        denom_24h = win_24h + loss_24h
        winrate_24h = (win_24h / denom_24h * 100.0) if denom_24h else 0.0

        per_trend_24h = q_all(
            conn,
            """
            SELECT trend,
                   SUM(CASE WHEN status='win' THEN 1 ELSE 0 END) AS w,
                   SUM(CASE WHEN status='loss' THEN 1 ELSE 0 END) AS l
            FROM signals
            WHERE exit_ts IS NOT NULL
              AND exit_ts >= ?
              AND status IN ('win','loss')
            GROUP BY trend
        """,
            (since_ms,),
        )

        per_symbol_24h = q_all(
            conn,
            """
            SELECT symbol,
                   SUM(CASE WHEN status='win' THEN 1 ELSE 0 END) AS w,
                   SUM(CASE WHEN status='loss' THEN 1 ELSE 0 END) AS l,
                   SUM(CASE WHEN status='expired' THEN 1 ELSE 0 END) AS e
            FROM signals
            WHERE exit_ts IS NOT NULL
              AND exit_ts >= ?
              AND status IN ('win','loss','expired')
            GROUP BY symbol
            ORDER BY (w + l) DESC, w DESC
            LIMIT 20
        """,
            (since_ms,),
        )

    finally:
        conn.close()

    lines = []
    lines.append(f"📊 Ежедневный отчёт ({now_str})")
    lines.append("")

    # 24h block
    lines.append(f"🕒 Последние 24 часа (с {since_str})")
    lines.append(f"- Новых сигналов: {new_signals_24h}")

    lines.append("Новые сигналы за 24ч по направлению:")
    if new_by_trend_24h:
        for tr, cnt in new_by_trend_24h:
            lines.append(f"- {trend_ru(tr)}: {cnt}")
    else:
        lines.append("- нет данных")

    lines.append("Новые сигналы за 24ч по символам (TOP-10):")
    if new_by_symbol_24h:
        for sym, cnt in new_by_symbol_24h:
            lines.append(f"- {sym}: {cnt}")
    else:
        lines.append("- нет данных")

    lines.append(f"- Открытых (созданных за 24ч): {open_created_24h}")
    lines.append(
        f"- Закрыто за 24ч: всего={closed_total_24h} (win={win_24h} | loss={loss_24h} | expired={expired_24h})"
    )
    lines.append(
        f"- Винрейт за 24ч (только win/loss): {fmt_pct(winrate_24h)} ({win_24h}/{win_24h + loss_24h if (win_24h + loss_24h) else 0})"
    )

    lines.append("Направления (24ч, только win/loss):")
    if per_trend_24h:
        for tr, w, l in per_trend_24h:  # noqa: E741
            d = w + l
            wr = (w / d * 100.0) if d else 0.0
            lines.append(f"- {trend_ru(tr)}: win={w} loss={l} винрейт={wr:.1f}%")
    else:
        lines.append("- нет данных")

    lines.append("Топ-символы (24ч, win/loss/expired):")
    if per_symbol_24h:
        for sym, w, l, e in per_symbol_24h:  # noqa: E741
            lines.append(f"- {sym}: {w}/{l}/{e}")
    else:
        lines.append("- нет данных")

    lines.append("")
    # delta block
    lines.append("Δ за 24ч (прирост к статистике «за всё время»)")
    lines.append(f"- win: +{win_24h}")
    lines.append(f"- loss: +{loss_24h}")
    lines.append(f"- expired: +{expired_24h}")
    lines.append(f"- закрыто всего: +{closed_total_24h}")

    lines.append("")
    # all-time block
    lines.append("📚 За всё время")
    lines.append(f"- Всего сигналов: {total}")
    lines.append(
        f"- Открытые сейчас: всего={open_total} (ожидание входа={pending} | активные={active})"
    )
    lines.append(
        f"- Закрытые: всего={closed_total} (win={win} | loss={loss} | expired={expired})"
    )
    lines.append(
        f"- Винрейт (только win/loss): {fmt_pct(winrate)} ({win}/{win + loss if (win + loss) else 0})"
    )

    lines.append("Направления (за всё время, только win/loss):")
    if per_trend_all:
        for tr, w, l in per_trend_all:  # noqa: E741
            d = w + l
            wr = (w / d * 100.0) if d else 0.0
            lines.append(f"- {trend_ru(tr)}: win={w} loss={l} винрейт={wr:.1f}%")
    else:
        lines.append("- нет данных")

    lines.append("Топ-символы (за всё время, win/loss/expired):")
    if per_symbol_all:
        for sym, w, l, e in per_symbol_all:  # noqa: E741
            lines.append(f"- {sym}: {w}/{l}/{e}")
    else:
        lines.append("- нет данных")

    return "\n".join(lines)


def main():
    init_db()
    text = build_report_text()
    send_telegram(text)


if __name__ == "__main__":
    main()
