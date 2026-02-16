# Python
# db.py  (ПОЛНОСТЬЮ ЗАМЕНИ ФАЙЛ ЭТИМ КОДОМ)
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "marketdata.sqlite"


def get_conn(db_path=DB_PATH) -> sqlite3.Connection:
    # ВНИМАНИЕ: Здесь должен быть sqlite3.connect, а не get_conn!
    conn = sqlite3.connect(
        str(db_path),
        timeout=30,
        check_same_thread=False,
        isolation_level=None,
    )
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    return conn
    
    

def _add_column_if_missing(
    cur: sqlite3.Cursor, table: str, col: str, col_def: str
) -> None:
    cur.execute(f"PRAGMA table_info({table})")
    cols = {row[1] for row in cur.fetchall()}  # row[1] = column name
    if col not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def _is_locked(e: Exception) -> bool:
    s = str(e).lower()
    return (
        ("database is locked" in s)
        or ("database table is locked" in s)
        or ("locked" in s)
    )


def _exec_with_retry(
    conn: sqlite3.Connection, fn, *, retries: int = 10, base_sleep_s: float = 0.12
):
    """
    Ретраит write-блока при lock.
    ВАЖНО: BEGIN IMMEDIATE в Windows + несколько процессов может "подвисать".
    Поэтому используем BEGIN (deferred) и backoff.
    """
    import random
    import time

    last = None
    for attempt in range(1, retries + 1):
        try:
            if not conn.in_transaction:
                conn.execute("BEGIN;")
            try:
                out = fn()
                conn.execute("COMMIT;")
                return out
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
        except sqlite3.OperationalError as e:
            last = e
            s = str(e).lower()
            locked = ("locked" in s) or ("busy" in s)
            if (not locked) or attempt == retries:
                raise
            # если транзакция началась — откатим
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass

            time.sleep(base_sleep_s * (2 ** (attempt - 1)) + random.random() * 0.05)

    # ✅ ВОТ ЭТО НОВОЕ
    if isinstance(last, BaseException):
        raise last
    raise RuntimeError("DB retry failed without captured exception")


def init_db(db_path: str = DB_PATH, retries: int = 15, sleep_s: float = 0.4) -> None:
    """
    Инициализация БД с ретраями — важно при одновременном старте 2-3 процессов на Windows.
    """
    last_err = None
    for _ in range(retries):
        try:
            conn = get_conn(db_path)
            try:
                cur = conn.cursor()

                def _do():
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS candles_1m (
                            symbol TEXT NOT NULL,
                            ts INTEGER NOT NULL,           -- ms
                            open REAL NOT NULL,
                            high REAL NOT NULL,
                            low REAL NOT NULL,
                            close REAL NOT NULL,
                            volume REAL NOT NULL,
                            PRIMARY KEY (symbol, ts)
                        )
                        """
                    )

                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS signals (
                            id TEXT PRIMARY KEY,
                            created_ts_utc TEXT,
                            symbol TEXT,
                            signal_tf TEXT,
                            trend TEXT,
                            entry_mode TEXT,
                            entry REAL,
                            sl REAL,
                            tp REAL,
                            tick REAL,
                            risk REAL,
                            signal_candle_ts INTEGER,      -- ms
                            raw_text TEXT,

                            status TEXT DEFAULT 'pending_entry',
                            entry_fill_ts INTEGER,
                            exit_ts INTEGER,
                            exit_reason TEXT
                        )
                        """
                    )

                    # migrations for FBR management (TP1/TP2/BE)
                    _add_column_if_missing(cur, "signals", "tp1", "REAL")
                    _add_column_if_missing(cur, "signals", "tp2", "REAL")
                    _add_column_if_missing(cur, "signals", "sl_be", "REAL")
                    _add_column_if_missing(
                        cur, "signals", "tp1_hit", "INTEGER DEFAULT 0"
                    )
                    _add_column_if_missing(cur, "signals", "tp1_hit_ts", "INTEGER")

                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS signal_features (
                            signal_id TEXT PRIMARY KEY,
                            created_ts_utc TEXT,
                            symbol TEXT,
                            signal_candle_ts INTEGER,

                            rsi14 REAL,

                            macd REAL,
                            macd_signal REAL,
                            macd_hist REAL,

                            bb_mid REAL,
                            bb_upper REAL,
                            bb_lower REAL,
                            bb_width_pct REAL,

                            obv REAL,

                            atr REAL,
                            atr_pct REAL,
                            ema_fast REAL,
                            ema_slow REAL,
                            avg_vol REAL,
                            last_vol REAL
                        )
                        """
                    )

                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS signal_stats (
                            signal_id        TEXT PRIMARY KEY,

                            entry_fill_price REAL,
                            exit_price       REAL,

                            mfe              REAL,
                            mae              REAL,
                            mfe_r            REAL,
                            mae_r            REAL,

                            bars_to_entry    INTEGER,
                            bars_in_trade    INTEGER,

                            tp1_reached      INTEGER DEFAULT 0,
                            tp2_reached      INTEGER DEFAULT 0,
                            tp_reached       INTEGER DEFAULT 0,

                            min_low          REAL,
                            max_high         REAL,

                            calc_ts          INTEGER
                        )
                        """
                    )

                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_signal_stats_calc_ts ON signal_stats(calc_ts);"
                    )
                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_signal_features_symbol ON signal_features(symbol);"
                    )
                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_signal_features_candle_ts ON signal_features(signal_candle_ts);"
                    )
                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_candles_symbol_ts ON candles_1m(symbol, ts);"
                    )
                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_signals_status ON signals(status);"
                    )
                    cur.execute(
                        "CREATE INDEX IF NOT EXISTS idx_signals_symbol ON signals(symbol);"
                    )

                _exec_with_retry(conn, _do, retries=10, base_sleep_s=0.12)
                return
            finally:
                conn.close()

        except sqlite3.OperationalError as e:
            last_err = e
            if _is_locked(e):
                time.sleep(sleep_s)
                continue
            raise

    raise sqlite3.OperationalError(
        f"init_db failed after retries; last error: {last_err}"
    )


def upsert_signal(conn: sqlite3.Connection, signal: Dict[str, Any]) -> None:
    def _do():
        conn.execute(
            """
            INSERT INTO signals(
                id, created_ts_utc, symbol, signal_tf, trend, entry_mode,
                entry, sl, tp, tp1, tp2, sl_be, tp1_hit, tp1_hit_ts,
                tick, risk, signal_candle_ts, raw_text,
                status
            ) VALUES (
                :id, :created_ts_utc, :symbol, :signal_tf, :trend, :entry_mode,
                :entry, :sl, :tp, :tp1, :tp2, :sl_be, COALESCE(:tp1_hit, 0), :tp1_hit_ts,
                :tick, :risk, :signal_candle_ts, :raw_text,
                COALESCE(:status, 'pending_entry')
            )
            ON CONFLICT(id) DO UPDATE SET
                created_ts_utc=excluded.created_ts_utc,
                symbol=excluded.symbol,
                signal_tf=excluded.signal_tf,
                trend=excluded.trend,
                entry_mode=excluded.entry_mode,
                entry=excluded.entry,
                sl=excluded.sl,
                tp=excluded.tp,
                tp1=excluded.tp1,
                tp2=excluded.tp2,
                sl_be=excluded.sl_be,
                tick=excluded.tick,
                risk=excluded.risk,
                signal_candle_ts=excluded.signal_candle_ts,
                raw_text=excluded.raw_text
            """,
            signal,
        )

    _exec_with_retry(conn, _do, retries=10, base_sleep_s=0.12)


def upsert_signal_features(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    if not row or "signal_id" not in row:
        raise ValueError("upsert_signal_features: row must contain signal_id")

    def _do():
        conn.execute(
            """
            INSERT INTO signal_features(
                signal_id, created_ts_utc, symbol, signal_candle_ts,
                rsi14,
                macd, macd_signal, macd_hist,
                bb_mid, bb_upper, bb_lower, bb_width_pct,
                obv,
                atr, atr_pct, ema_fast, ema_slow, avg_vol, last_vol
            ) VALUES (
                :signal_id, :created_ts_utc, :symbol, :signal_candle_ts,
                :rsi14,
                :macd, :macd_signal, :macd_hist,
                :bb_mid, :bb_upper, :bb_lower, :bb_width_pct,
                :obv,
                :atr, :atr_pct, :ema_fast, :ema_slow, :avg_vol, :last_vol
            )
            ON CONFLICT(signal_id) DO UPDATE SET
                created_ts_utc=excluded.created_ts_utc,
                symbol=excluded.symbol,
                signal_candle_ts=excluded.signal_candle_ts,
                rsi14=excluded.rsi14,
                macd=excluded.macd,
                macd_signal=excluded.macd_signal,
                macd_hist=excluded.macd_hist,
                bb_mid=excluded.bb_mid,
                bb_upper=excluded.bb_upper,
                bb_lower=excluded.bb_lower,
                bb_width_pct=excluded.bb_width_pct,
                obv=excluded.obv,
                atr=excluded.atr,
                atr_pct=excluded.atr_pct,
                ema_fast=excluded.ema_fast,
                ema_slow=excluded.ema_slow,
                avg_vol=excluded.avg_vol,
                last_vol=excluded.last_vol
            """,
            row,
        )

    _exec_with_retry(conn, _do, retries=10, base_sleep_s=0.12)


def upsert_signal_stats(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    if not row or "signal_id" not in row:
        raise ValueError("upsert_signal_stats: row must contain signal_id")

    def _do():
        conn.execute(
            """
            INSERT INTO signal_stats(
                signal_id,
                entry_fill_price, exit_price,
                mfe, mae, mfe_r, mae_r,
                bars_to_entry, bars_in_trade,
                tp1_reached, tp2_reached, tp_reached,
                min_low, max_high,
                calc_ts
            ) VALUES (
                :signal_id,
                :entry_fill_price, :exit_price,
                :mfe, :mae, :mfe_r, :mae_r,
                :bars_to_entry, :bars_in_trade,
                :tp1_reached, :tp2_reached, :tp_reached,
                :min_low, :max_high,
                :calc_ts
            )
            ON CONFLICT(signal_id) DO UPDATE SET
                entry_fill_price=excluded.entry_fill_price,
                exit_price=excluded.exit_price,
                mfe=excluded.mfe,
                mae=excluded.mae,
                mfe_r=excluded.mfe_r,
                mae_r=excluded.mae_r,
                bars_to_entry=excluded.bars_to_entry,
                bars_in_trade=excluded.bars_in_trade,
                tp1_reached=excluded.tp1_reached,
                tp2_reached=excluded.tp2_reached,
                tp_reached=excluded.tp_reached,
                min_low=excluded.min_low,
                max_high=excluded.max_high,
                calc_ts=excluded.calc_ts
            """,
            row,
        )

    _exec_with_retry(conn, _do, retries=10, base_sleep_s=0.12)


def get_last_candle_ts(conn: sqlite3.Connection, symbol: str) -> Optional[int]:
    cur = conn.cursor()
    cur.execute("SELECT MAX(ts) FROM candles_1m WHERE symbol=?", (symbol,))
    v = cur.fetchone()[0]
    return int(v) if v is not None else None


def get_candles_range(
    conn: sqlite3.Connection, symbol: str, ts_from: int, ts_to: int
) -> List[Tuple]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close, volume
        FROM candles_1m
        WHERE symbol=? AND ts>=? AND ts<=?
        ORDER BY ts ASC
        """,
        (symbol, int(ts_from), int(ts_to)),
    )
    return cur.fetchall()


def get_candle_1m(conn: sqlite3.Connection, symbol: str, ts: int) -> Optional[Tuple]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ts, open, high, low, close, volume
        FROM candles_1m
        WHERE symbol=? AND ts=?
        LIMIT 1
        """,
        (symbol, int(ts)),
    )
    return cur.fetchone()
