# Python
import re
import sys
from datetime import datetime
from pathlib import Path

# --- tune if needed ---
ROOT = Path(__file__).resolve().parents[1]  # .../bybit_gerchik_bot
REPORT_PATH = ROOT / "integration_report.txt"

# Avoid dumping huge/binary stuff
SKIP_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    "__pycache__",
    ".pytest_cache",
    "venv",
    ".venv",
    "node_modules",
    "dist",
    "build",
    ".mypy_cache",
}
SKIP_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".gz",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".mp4",
    ".mov",
    ".avi",
    ".exe",
    ".dll",
}
TEXT_EXTS = {
    ".py",
    ".txt",
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".ini",
    ".toml",
    ".env",
    ".cfg",
}

MAX_FILE_BYTES = 300_000  # read up to 300KB per file
MAX_SNIPPET_CHARS = 1500  # per finding


PATTERNS = {
    "entrypoints": [
        r"if\s+__name__\s*==\s*['\"]__main__['\"]\s*:",
    ],
    "signals_keywords": [
        r"\bsignal\b",
        r"\balert\b",
        r"\bwebhook\b",
        r"\btelegram\b",
        r"\bnotify\b",
        r"\bsend_message\b",
        r"\baiogram\b",
        r"\btelebot\b",
        r"\brequests\.post\b",
        r"\bHTTP\b",
        r"\bpost\(",
        r"\bpublish\b",
        r"\bqueue\b",
        r"\bbybit\b",
        r"\border\b",
        r"\bplace_order\b",
        r"\bcreate_order\b",
    ],
    "telegram": [
        r"api\.telegram\.org",
        r"\baiogram\b",
        r"\btelebot\b",
        r"\bpython-telegram-bot\b",
        r"\bsendMessage\b",
        r"\bbot\.send_",
        r"\bDispatcher\b",
    ],
    "webhook": [
        r"\bwebhook\b",
        r"requests\.post\(",
        r"http[s]?://",
    ],
    "bybit": [
        r"\bbybit\b",
        r"\bpybit\b",
        r"\bunified_trading\b",
        r"\bcreate_order\b",
        r"\bplace_order\b",
    ],
    "db_sqlite": [
        r"sqlite3\.connect",
        r"\.sqlite",
        r"marketdata\.sqlite",
        r"SELECT\s+",
        r"INSERT\s+",
    ],
    "config": [
        r"\bTOKEN\b",
        r"\bAPI_KEY\b",
        r"\bAPI_SECRET\b",
        r"\bTELEGRAM\b",
        r"\bWEBHOOK\b",
        r"\bCHAT_ID\b",
        r"\bCHANNEL\b",
        r"\bCONFIG\b",
    ],
}


def is_skipped_path(p: Path) -> bool:
    for part in p.parts:
        if part in SKIP_DIRS:
            return True
    if p.suffix.lower() in SKIP_EXTS:
        return True
    return False


def safe_read_text(p: Path) -> str:
    try:
        data = p.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            data = data[:MAX_FILE_BYTES]
        # best-effort decode
        return data.decode("utf-8", errors="replace")
    except Exception as e:
        return f"<<READ_ERROR: {e}>>"


def file_inventory(root: Path) -> list[dict]:
    items = []
    for p in root.rglob("*"):
        if p.is_dir():
            continue
        if is_skipped_path(p):
            continue
        try:
            st = p.stat()
            items.append(
                {
                    "path": str(p.relative_to(root)).replace("\\", "/"),
                    "size": st.st_size,
                }
            )
        except Exception:
            pass
    items.sort(key=lambda x: x["path"])
    return items


def find_matches(text: str, regexes: list[str]) -> list[tuple[int, str]]:
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines, start=1):
        for rgx in regexes:
            if re.search(rgx, line, flags=re.IGNORECASE):
                out.append((i, line))
                break
    return out


def snippet_around(text: str, line_no: int, context: int = 8) -> str:
    lines = text.splitlines()
    a = max(0, line_no - 1 - context)
    b = min(len(lines), line_no - 1 + context + 1)
    chunk = lines[a:b]
    # annotate
    rendered = []
    for idx, ln in enumerate(chunk, start=a + 1):
        prefix = ">>" if idx == line_no else "  "
        rendered.append(f"{prefix}{idx:5d}: {ln}")
    s = "\n".join(rendered)
    if len(s) > MAX_SNIPPET_CHARS:
        s = s[:MAX_SNIPPET_CHARS] + "\n...<truncated>..."
    return s


def main() -> int:
    now = datetime.now().isoformat(timespec="seconds")
    report = []
    report.append(f"INTEGRATION REPORT generated: {now}")
    report.append(f"ROOT: {ROOT}")
    report.append(f"Python: {sys.version}")
    report.append("")

    inv = file_inventory(ROOT)
    report.append("== PROJECT FILE INVENTORY (text-ish, limited) ==")
    report.append(f"files_count={len(inv)}")
    report.append("Top-level:")
    top = {}
    for it in inv:
        top_level = it["path"].split("/")[0]
        top[top_level] = top.get(top_level, 0) + 1
    for k in sorted(top):
        report.append(f"  {k}: {top[k]} files")
    report.append("")

    # Candidate key files
    report.append("== CANDIDATE ENTRYPOINT FILES ==")
    entry_candidates = []
    for it in inv:
        if it["path"].count("/") == 0 and it["path"].endswith(".py"):
            entry_candidates.append(it["path"])
    report.append("Top-level .py files:")
    for p in entry_candidates:
        report.append(f"  {p}")
    report.append("")

    # Scan for patterns
    findings = {k: [] for k in PATTERNS.keys()}
    report.append("== SCAN FINDINGS ==")

    for it in inv:
        p = ROOT / it["path"]
        if p.suffix.lower() not in TEXT_EXTS and p.suffix.lower() != ".py":
            continue

        text = safe_read_text(p)
        if text.startswith("<<READ_ERROR"):
            continue

        for group, regexes in PATTERNS.items():
            matches = find_matches(text, regexes)
            if matches:
                # store limited
                findings[group].append(
                    {
                        "file": it["path"],
                        "count": len(matches),
                        "examples": matches[:5],
                    }
                )

    for group, arr in findings.items():
        report.append(f"\n--- {group} ---")
        if not arr:
            report.append("  (none)")
            continue
        # sort by count desc
        arr_sorted = sorted(arr, key=lambda x: x["count"], reverse=True)[:25]
        for f in arr_sorted:
            report.append(f"  {f['file']}  matches={f['count']}")
            for ln, line in f["examples"]:
                report.append(f"      line {ln}: {line.strip()}")

    # Deep snippets for most relevant files
    report.append("\n== DEEP SNIPPETS (best guess where to integrate) ==")
    # choose files that match signals_keywords / telegram / webhook / entrypoints / bybit
    score = {}

    def add_score(group: str, weight: int):
        for f in findings.get(group, []):
            score[f["file"]] = score.get(f["file"], 0) + weight * f["count"]

    add_score("signals_keywords", 3)
    add_score("telegram", 4)
    add_score("webhook", 3)
    add_score("bybit", 2)
    add_score("entrypoints", 2)
    add_score("db_sqlite", 1)
    add_score("config", 1)

    top_files = sorted(score.items(), key=lambda x: x[1], reverse=True)[:12]
    report.append("Top suspect files:")
    for f, sc in top_files:
        report.append(f"  {f} (score={sc})")
    report.append("")

    for f, sc in top_files:
        p = ROOT / f
        text = safe_read_text(p)
        report.append(f"\n--- FILE: {f}  (score={sc}) ---")
        # show entrypoint + signal-ish snippets
        matches = find_matches(
            text, PATTERNS["signals_keywords"] + PATTERNS["entrypoints"]
        )
        if not matches:
            report.append("(no keyword matches in snippet phase)")
            continue
        # show up to 6 snippet blocks
        for line_no, _line in matches[:6]:
            report.append(snippet_around(text, line_no, context=10))
            report.append("")

    # Look for configs
    report.append("\n== CONFIG FILES (top-level) ==")
    for name in [
        "config.py",
        "settings.py",
        ".env",
        "config.json",
        "config.yaml",
        "config.yml",
    ]:
        p = ROOT / name
        if p.exists() and p.is_file():
            report.append(f"FOUND: {name} size={p.stat().st_size}")
            txt = safe_read_text(p)
            # Avoid leaking secrets: mask token-like strings
            masked = re.sub(r"([A-Za-z0-9_]{20,})", "****MASKED_LONG_TOKEN****", txt)
            report.append(
                masked[:3000] + ("\n...<truncated>..." if len(masked) > 3000 else "")
            )
            report.append("")

    # Save report
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")
    print(f"OK: wrote {REPORT_PATH}")
    print(
        "Now open integration_report.txt and copy-paste it into chat (or the relevant parts)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
