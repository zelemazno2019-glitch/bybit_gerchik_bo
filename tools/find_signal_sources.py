# Python
# tools/find_signal_sources.py
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Tuple


@dataclass
class Hit:
    file: Path
    line_no: int
    kind: str
    line: str


EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    "dist",
    "build",
}

INCLUDE_EXTS = {".py", ".sql", ".txt", ".md"}  # на всякий случай


# Якоря из твоего raw_text (лучше искать по ним, чем по слову SIGNAL)
ANCHORS = [
    "📈 SIGNAL:",
    "Plan (BREAKOUT):",
    "1-2-3 mode:",
    "EMA50:",
    "EMA200:",
    "ATR(14):",
    "Volume:",
    "Pullback:",
    "Tick:",
    "Entry:",
    "SL:",
    "TP:",
    "Risk:",
]

# SQL/DB места
DB_ANCHORS = [
    "CREATE TABLE IF NOT EXISTS signals",
    "INSERT INTO signals",
    "UPDATE signals",
    "raw_text",
]

# Немного regex для более “умных” находок
PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("build_raw_text_like", re.compile(r"\braw_text\b\s*=")),
    ("join_lines_like", re.compile(r"\\n\"\.join\(|'\n'\.join\(|\"\\n\"\.join\(")),
    ("fstring_like", re.compile(r"f[\"']")),
    ("sql_signals_any", re.compile(r"\b(signals)\b", re.IGNORECASE)),
]


def iter_files(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        # фильтруем директории
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in INCLUDE_EXTS:
                yield p


def read_text_safely(path: Path) -> List[str]:
    # читаем как utf-8, но не падаем на странных файлах
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            return []
    except Exception:
        return []


def scan(root: Path) -> List[Hit]:
    hits: List[Hit] = []
    for file in iter_files(root):
        lines = read_text_safely(file)
        if not lines:
            continue

        for i, line in enumerate(lines, start=1):
            s = line.strip()

            # якоря текста сигналов
            for a in ANCHORS:
                if a in s:
                    hits.append(Hit(file, i, f"ANCHOR:{a}", s))

            # якоря DB/SQL
            for a in DB_ANCHORS:
                if a in s:
                    hits.append(Hit(file, i, f"DB:{a}", s))

            # regex паттерны
            for name, rx in PATTERNS:
                if rx.search(s):
                    # чтобы не спамить, ограничим: если строка слишком общая, пропустим
                    if name == "fstring_like" and "f'" not in s and 'f"' not in s:
                        continue
                    hits.append(Hit(file, i, f"RX:{name}", s))

    # уберём дубли (одна строка может матчить много раз)
    uniq = {}
    for h in hits:
        key = (str(h.file), h.line_no, h.kind, h.line)
        uniq[key] = h
    return list(uniq.values())


def print_hits(hits: List[Hit], root: Path, context: int = 2) -> None:
    # сгруппируем по файлам, чтобы было читабельно
    by_file = {}
    for h in hits:
        by_file.setdefault(h.file, []).append(h)

    for file in sorted(by_file.keys(), key=lambda p: str(p).lower()):
        rel = file.relative_to(root)
        lines = read_text_safely(file)
        file_hits = sorted(by_file[file], key=lambda x: x.line_no)

        print("\n" + "=" * 100)
        print(f"FILE: {rel}")
        print("=" * 100)

        for h in file_hits:
            start = max(1, h.line_no - context)
            end = min(len(lines), h.line_no + context)
            print(f"\n[{h.kind}] line {h.line_no}")
            for ln in range(start, end + 1):
                prefix = ">>" if ln == h.line_no else "  "
                print(f"{prefix} {ln:4d}: {lines[ln - 1]}")


def main() -> None:
    root = Path(__file__).resolve().parents[1]  # tools/.. = корень проекта
    hits = scan(root)

    # слегка отсортируем: сначала DB-сигналы, потом якоря текста
    def score(h: Hit) -> int:
        if h.kind.startswith("DB:"):
            return 0
        if h.kind.startswith("ANCHOR:"):
            return 1
        if "raw_text" in h.kind:
            return 2
        return 3

    hits = sorted(
        hits, key=lambda h: (score(h), str(h.file).lower(), h.line_no, h.kind)
    )

    print(f"PROJECT ROOT: {root}")
    print(f"TOTAL HITS: {len(hits)}")
    print_hits(hits, root=root, context=2)


if __name__ == "__main__":
    main()
