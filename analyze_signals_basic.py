# Python
"""
analyze_signals_basic.py

- Loads signals and JOINs signal_features (no fragile raw_text parsing for indicators).
- Computes:
    atr_pct  from signal_features.atr_pct
    rsi      from signal_features.rsi14
    macd_hist from signal_features.macd_hist
    bb_width in PERCENT POINTS (signal_features.bb_width_pct * 100)
    vol_x    = last_vol / avg_vol
- Skips None in bucket stats (as you wanted).
- Runs "FULL indicators" combo search with redundancy removal.

NOTE:
- raw_text is still used only for: trend fallback (if signals.trend is NULL), mode/pullback parsing, and debug sample print.
"""

import os
import re
import sqlite3
from collections import Counter, defaultdict
from itertools import combinations

DB_PATH = r"C:\Users\Alex\Desktop\bybit_gerchik_bot\marketdata.sqlite"

print("SCRIPT FILE:", os.path.abspath(__file__))
print("DB absolute path:", os.path.abspath(DB_PATH))
print(
    "DB exists:",
    os.path.exists(DB_PATH),
    "size:",
    os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else None,
)


def to_text(x):
    if x is None:
        return ""
    if isinstance(x, (bytes, bytearray)):
        return x.decode("utf-8", errors="replace")
    return str(x)


# ----------------------------
# Minimal regex (safe)
# ----------------------------
re_pullback = re.compile(r"Pullback:\s*(\d+)")
re_mode = re.compile(r"1-2-3 mode:\s*([A-Z_]+)")
re_trend = re.compile(r"SIGNAL:\s*\S+\s+(UP|DOWN)")


def pick(pattern, text, group=1, cast=float):
    m = pattern.search(text or "")
    if not m:
        return None
    try:
        return cast(m.group(group))
    except Exception:
        return None


def bucket(v, edges):
    if v is None:
        return "NULL"
    for i, e in enumerate(edges):
        if v < e:
            lo = edges[i - 1] if i > 0 else None
            return f"<{e}" if lo is None else f"{lo}-{e}"
    return f">={edges[-1]}"


def load_rows(conn):
    """
    Load signals + joined features.

    We keep raw_text only for:
      - pullback/mode parsing
      - trend fallback (if signals.trend is NULL)
      - debug sample printing

    Indicators/ATR/Volume are taken from signal_features.
    """
    cur = conn.cursor()
    cur.execute(
        """
        SELECT
            s.id,
            s.symbol,
            s.trend,
            s.entry_mode,
            s.status,
            s.raw_text,

            f.atr_pct,
            f.rsi14,
            f.macd_hist,
            f.bb_width_pct,
            f.last_vol,
            f.avg_vol

        FROM signals s
        LEFT JOIN signal_features f
            ON f.signal_id = s.id
        WHERE s.raw_text IS NOT NULL AND s.raw_text <> ''
        """
    )
    return cur.fetchall()


# ----------------------------
# FULL-indicator combo analysis with redundancy removal
# ----------------------------
def is_finished_status(status: str) -> bool:
    return status in {"win", "partial", "loss", "time_stop"}


def is_good(status: str) -> bool:
    return status in {"win", "partial"}


def is_bad(status: str) -> bool:
    return status in {"loss", "time_stop"}


def make_conditions():
    # name format is important for simplification:
    #   bb_width>=X, rsi<=X, atr_pct<=X, atr_pct>=X, macd_hist<0/macd_hist>=0, trend=UP/DOWN
    conds = []

    for t in [1.0, 1.4, 2.0, 3.0]:
        conds.append(
            (
                f"bb_width>={t}",
                lambda p, t=t: p["bb_width"] is not None and p["bb_width"] >= t,
            )
        )

    for t in [40, 48, 52, 56, 60]:
        conds.append(
            (f"rsi<={t}", lambda p, t=t: p["rsi"] is not None and p["rsi"] <= t)
        )
    conds.append(("rsi>=65", lambda p: p["rsi"] is not None and p["rsi"] >= 65))

    conds.append(
        ("macd_hist>=0", lambda p: p["macd_hist"] is not None and p["macd_hist"] >= 0)
    )
    conds.append(
        ("macd_hist<0", lambda p: p["macd_hist"] is not None and p["macd_hist"] < 0)
    )

    for t in [0.35, 0.5, 0.8]:
        conds.append(
            (
                f"atr_pct<={t}",
                lambda p, t=t: p["atr_pct"] is not None and p["atr_pct"] <= t,
            )
        )
    conds.append(
        ("atr_pct>=1.2", lambda p: p["atr_pct"] is not None and p["atr_pct"] >= 1.2)
    )

    conds.append(("trend=UP", lambda p: (p.get("trend") == "UP")))
    conds.append(("trend=DOWN", lambda p: (p.get("trend") == "DOWN")))

    return conds


def _parse_threshold(name: str):
    # returns (field, op, value) or None
    for op in (">=", "<="):
        if op in name:
            field, rhs = name.split(op, 1)
            field = field.strip()
            rhs = rhs.strip()
            try:
                return (field, op, float(rhs))
            except Exception:
                return None
    return None


def simplify_combo_names(names):
    """
    Remove redundant thresholds:
      - for 'bb_width>=', keep only the MAX threshold
      - for 'rsi<=', keep only the MIN threshold
      - for 'atr_pct<=', keep only the MIN threshold
      - for 'atr_pct>=', keep only the MAX threshold
    Also:
      - if both trend=UP and trend=DOWN appear -> contradiction -> return None
      - if both macd_hist>=0 and macd_hist<0 appear -> contradiction -> return None
    Returns simplified list of names (sorted) or None if contradictory.
    """
    has_trend_up = "trend=UP" in names
    has_trend_down = "trend=DOWN" in names
    if has_trend_up and has_trend_down:
        return None

    has_macd_pos = "macd_hist>=0" in names
    has_macd_neg = "macd_hist<0" in names
    if has_macd_pos and has_macd_neg:
        return None

    best_ge = {}  # field -> max threshold
    best_le = {}  # field -> min threshold
    keep_other = set()

    for n in names:
        if n in {"trend=UP", "trend=DOWN", "macd_hist>=0", "macd_hist<0"}:
            keep_other.add(n)
            continue
        parsed = _parse_threshold(n)
        if not parsed:
            keep_other.add(n)
            continue
        field, op, val = parsed
        if op == ">=":
            best_ge[field] = val if field not in best_ge else max(best_ge[field], val)
        else:  # <=
            best_le[field] = val if field not in best_le else min(best_le[field], val)

    simplified = set(keep_other)
    for field, val in best_ge.items():
        simplified.add(f"{field}>={val:g}")
    for field, val in best_le.items():
        simplified.add(f"{field}<={val:g}")

    return sorted(simplified)


def score_combo(full_parsed, combo_names, combo_preds, min_trades=15):
    good = bad = 0
    for p in full_parsed:
        if any(not pred(p) for pred in combo_preds):
            continue
        if is_good(p["status"]):
            good += 1
        elif is_bad(p["status"]):
            bad += 1

    total = good + bad
    if total < min_trades:
        return None

    winrate = good / total
    return (winrate, total, good, bad, " & ".join(combo_names))


def analyze_best_combos(parsed, min_trades=15, top_n=25):
    full = [
        p
        for p in parsed
        if is_finished_status(p["status"])
        and p.get("rsi") is not None
        and p.get("macd_hist") is not None
        and p.get("bb_width") is not None
        and p.get("atr_pct") is not None
    ]

    print(
        f"\nFinished trades with full indicators: {len(full)} (min_trades={min_trades})"
    )
    if len(full) < min_trades:
        print("Not enough trades yet. Collect more signals.")
        return

    conds = make_conditions()
    seen = set()
    results = []

    def add_combo(combo):
        names = [c[0] for c in combo]

        simplified = simplify_combo_names(names)
        if simplified is None:
            return

        key = tuple(simplified)
        if key in seen:
            return
        seen.add(key)

        name_to_pred = {n: p for n, p in conds}
        simplified_preds = []
        for n in simplified:
            if n in name_to_pred:
                simplified_preds.append(name_to_pred[n])
                continue

            # handle normalized thresholds like "bb_width>=2" vs "bb_width>=2.0"
            parsed_n = _parse_threshold(n)
            if not parsed_n:
                return

            field, op, val = parsed_n
            found = None
            for cn, cp in conds:
                pn = _parse_threshold(cn)
                if not pn:
                    continue
                f2, op2, v2 = pn
                if f2 == field and op2 == op and abs(v2 - val) < 1e-12:
                    found = cp
                    break

            if found is None:
                return
            simplified_preds.append(found)

        sc = score_combo(full, simplified, simplified_preds, min_trades=min_trades)
        if sc:
            results.append(sc)

    # singles, pairs, triples
    for c in conds:
        add_combo([c])
    for c1, c2 in combinations(conds, 2):
        add_combo([c1, c2])
    for c1, c2, c3 in combinations(conds, 3):
        add_combo([c1, c2, c3])

    results.sort(reverse=True, key=lambda x: (x[0], x[1]))

    print("\nTop combos by winrate (redundancy removed):")
    print("  winrate  total  good  bad   combo")
    for wr, total, g, b, name in results[:top_n]:
        print(f"  {wr:6.3f}  {total:5}  {g:4}  {b:4}  {name}")


def main():
    conn = sqlite3.connect(DB_PATH)
    rows = load_rows(conn)
    conn.close()

    print(f"Loaded signals (JOIN signal_features): {len(rows)}")

    st = Counter([r[4] for r in rows])  # status is index 4
    print("\nStatus counts:")
    for k, v in st.most_common():
        print(f"  {k:14} {v}")

    good = {"win", "partial"}
    bad = {"loss", "time_stop"}

    parsed = []
    shown = False

    # Coverage diagnostics counters
    feat_nonnull = Counter()

    for (
        _id,
        sym,
        trend,
        entry_mode,
        status,
        txt,
        atr_pct_f,
        rsi14_f,
        macd_hist_f,
        bb_width_pct_f,
        last_vol_f,
        avg_vol_f,
    ) in rows:
        txt = to_text(txt)

        if trend is None:
            trend = pick(re_trend, txt, group=1, cast=str)

        atr_pct = atr_pct_f
        rsi = rsi14_f
        macd_hist = macd_hist_f

        # bb_width_pct in DB is fraction (0.012 = 1.2%), convert to percent points (1.2)
        bb_width = (
            (float(bb_width_pct_f) * 100.0) if bb_width_pct_f is not None else None
        )

        # vol_x = last_vol / avg_vol
        try:
            vol_x = (
                float(last_vol_f) / float(avg_vol_f)
                if (last_vol_f is not None and avg_vol_f not in (None, 0))
                else None
            )
        except Exception:
            vol_x = None

        if atr_pct is not None:
            feat_nonnull["atr_pct"] += 1
        if vol_x is not None:
            feat_nonnull["vol_x"] += 1
        if rsi is not None:
            feat_nonnull["rsi14"] += 1
        if macd_hist is not None:
            feat_nonnull["macd_hist"] += 1
        if bb_width is not None:
            feat_nonnull["bb_width_pct"] += 1

        if not shown:
            print("\n--- RAW_TEXT SAMPLE ---")
            print("id:", _id)
            print("symbol:", sym, "status:", status)
            print(txt[:800])
            print("--- END SAMPLE ---\n")

            print("DEBUG atr_pct:", atr_pct)
            print("DEBUG vol_x:", vol_x)
            print("DEBUG rsi:", rsi)
            print("DEBUG macd_hist:", macd_hist)
            print("DEBUG bb_width (%):", bb_width)
            shown = True

        parsed.append(
            {
                "id": _id,
                "symbol": sym,
                "trend": trend,
                "entry_mode": entry_mode,
                "status": status,
                "atr_pct": atr_pct,
                "vol_x": vol_x,
                "rsi": rsi,
                "macd_hist": macd_hist,
                "bb_width": bb_width,  # percent points
                "pullback": pick(re_pullback, txt, group=1, cast=int),
                "mode": pick(re_mode, txt, group=1, cast=str),
            }
        )

    total = len(rows)
    print("\n=== COVERAGE (JOIN signal_features, non-NULL) ===")
    for k in ["atr_pct", "vol_x", "rsi14", "macd_hist", "bb_width_pct"]:
        c = feat_nonnull.get(k, 0)
        print(f"{k:12} {c:4}/{total}  ({(c/total if total else 0):.1%})")

    print("\nParsed sample (first 5):")
    for p in parsed[:5]:
        print(
            f"  {p['symbol']:12} {p['status']:12} atr%={p['atr_pct']} bb%={p['bb_width']} "
            f"volx={p['vol_x']} rsi={p['rsi']} macd={p['macd_hist']} mode={p['mode']} trend={p['trend']}"
        )

    # --- Stats helpers inside main ---
    def winrate_by(field, edges, min_total=10):
        table = defaultdict(lambda: {"good": 0, "bad": 0})
        for p in parsed:
            val = p.get(field)
            if val is None:
                continue  # SKIP None as requested
            bkt = bucket(val, edges)
            if p["status"] in good:
                table[bkt]["good"] += 1
            elif p["status"] in bad:
                table[bkt]["bad"] += 1

        out = []
        for bkt, d in table.items():
            denom = d["good"] + d["bad"]
            if denom == 0:
                continue
            out.append((d["good"] / denom, denom, bkt, d["good"], d["bad"]))
        out.sort(reverse=True)

        print(
            f"\nWin-rate by {field} bucket (SKIP None; good=win/partial, bad=loss/time_stop):"
        )
        print("  bucket          good  bad  total  winrate")
        for wr, denom, bkt, g, bd in out:
            if denom < min_total:
                continue
            print(f"  {bkt:14} {g:4} {bd:4} {denom:5}  {wr:.3f}")

    def winrate_cat(field, min_total=10):
        table = defaultdict(lambda: {"good": 0, "bad": 0})
        for p in parsed:
            val = p.get(field)
            if val is None:
                continue  # SKIP None
            if p["status"] in good:
                table[val]["good"] += 1
            elif p["status"] in bad:
                table[val]["bad"] += 1

        out = []
        for k, d in table.items():
            denom = d["good"] + d["bad"]
            if denom < min_total:
                continue
            out.append((d["good"] / denom, denom, k, d["good"], d["bad"]))
        out.sort(reverse=True)

        print(f"\nWin-rate by {field} (SKIP None):")
        print("  value           good  bad  total  winrate")
        for wr, denom, k, g, b in out:
            print(f"  {str(k):14} {g:4} {b:4} {denom:5}  {wr:.3f}")

    # Existing reports
    winrate_by("atr_pct", edges=[0.2, 0.35, 0.5, 0.8, 1.2])
    winrate_by("bb_width", edges=[0.6, 1.0, 1.4, 2.0, 3.0])  # percent points
    winrate_by("vol_x", edges=[0.3, 0.6, 1.0, 1.5, 2.5])
    winrate_by("rsi", edges=[40, 48, 52, 56, 60, 65])

    winrate_cat("mode")
    winrate_cat("trend")
    winrate_cat("entry_mode")

    # FULL-indicator combo analysis (clean)
    analyze_best_combos(parsed, min_trades=15, top_n=25)


if __name__ == "__main__":
    main()
