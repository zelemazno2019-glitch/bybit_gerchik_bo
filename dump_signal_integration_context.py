# Python
import re
from datetime import datetime
from pathlib import Path

ROOT = Path.cwd()
OUT = ROOT / "signal_integration_context.txt"

TARGET_FILES = [
    "main.py",
    "strategy.py",
    "alerts.py",
    "signal_tracker.py",
    "signal_log.py",
    "bot.py",
    "bybit_api.py",
    "config.py",
    "db.py",
    "logger.py",
]

KEYWORDS = [
    r"\bsignal\b",
    r"\bSignal\b",
    r"\balert\b",
    r"\balerts\b",
    r"\btelegram\b",
    r"\baiogram\b",
    r"\btelebot\b",
    r"\bwebhook\b",
    r"requests\.post\(",
    r"\bsend_message\b",
    r"\bsend\b",
    r"\bnotify\b",
    r"\btrack\b",
    r"\btracker\b",
    r"\blog_signal\b",
    r"\bplace_order\b",
    r"\bcreate_order\b",
    r"\border\b",
]

DEF_RE = re.compile(
    r"^\s*(async\s+def|def)\s+([a-zA-Z_]\w*)\s*$(.*?)$\s*:", re.MULTILINE
)
CLASS_RE = re.compile(r"^\s*class\s+([a-zA-Z_]\w*)\s*(\(|:)", re.MULTILINE)


def read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"<<READ_ERROR {p}: {e}>>"


def extract_blocks(
    text: str, regexes: list[str], ctx: int = 18, max_blocks: int = 60
) -> list[str]:
    lines = text.splitlines()
    hits = []
    for i, ln in enumerate(lines):
        for rgx in regexes:
            if re.search(rgx, ln, flags=re.IGNORECASE):
                hits.append(i)
                break
    blocks = []
    used = set()
    for i in hits:
        if i in used:
            continue
        a = max(0, i - ctx)
        b = min(len(lines), i + ctx + 1)
        for k in range(a, b):
            used.add(k)
        block = []
        for idx in range(a, b):
            prefix = ">>" if idx == i else "  "
            block.append(f"{prefix}{idx+1:5d}: {lines[idx]}")
        blocks.append("\n".join(block))
        if len(blocks) >= max_blocks:
            break
    return blocks


def main():
    out_lines = []
    out_lines.append(
        f"signal integration context dump @ {datetime.now().isoformat(timespec='seconds')}"
    )
    out_lines.append(f"ROOT={ROOT}")
    out_lines.append("")

    for name in TARGET_FILES:
        p = ROOT / name
        out_lines.append("=" * 90)
        out_lines.append(
            f"FILE: {name} exists={p.exists()} size={(p.stat().st_size if p.exists() else 'NA')}"
        )
        out_lines.append("=" * 90)
        if not p.exists():
            out_lines.append("")
            continue

        text = read_text(p)

        # Classes
        classes = CLASS_RE.findall(text)
        if classes:
            out_lines.append("CLASSES:")
            for c, _ in classes[:80]:
                out_lines.append(f"  class {c}")
            out_lines.append("")

        # Functions
        defs = DEF_RE.findall(text)
        if defs:
            out_lines.append("FUNCTIONS (signatures):")
            for kind, fname, args in defs[:200]:
                args_one_line = " ".join(args.split())
                if len(args_one_line) > 140:
                    args_one_line = args_one_line[:140] + "..."
                out_lines.append(f"  {kind} {fname}({args_one_line})")
            out_lines.append("")

        # Keyword blocks
        out_lines.append("KEYWORD CONTEXT BLOCKS:")
        blocks = extract_blocks(text, KEYWORDS, ctx=20, max_blocks=40)
        if not blocks:
            out_lines.append("  (no keyword hits)")
        else:
            out_lines.extend(blocks)
        out_lines.append("")

    OUT.write_text("\n".join(out_lines), encoding="utf-8")
    print(f"OK: wrote {OUT}")


if __name__ == "__main__":
    main()
