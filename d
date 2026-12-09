#!/usr/bin/env python3
"""
tbr PRO / tbr-widget — Project Context Collector
Собирает все текстовые файлы проекта в единый project_dump.txt,
игнорируя только бинарники, кэш, логи, БД и папки сборки (а не весь .gitignore).
"""
import os
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OUTPUT_FILE = "project_dump.txt"

IGNORE_DIRS = {
    ".git", "__pycache__", "build", "dist", ".idea", ".vscode",
    ".venv", "venv", "env", "node_modules", "ideaforge",
    "logs", "_tbr_trash", ".gradle",
    "fonts_cache", "torrent_archive", "fastresume_snapshots",
    "qb_config_vault", "manifests", "_restore_pending", "_test_data", "_test_bt",
}

IGNORE_FILES = {
    OUTPUT_FILE, "patch.md", "d", "dump", "dump_project.py",
}

IGNORE_EXTENSIONS = {
    ".exe", ".apk", ".aab", ".zip", ".rar", ".7z", ".tar", ".gz",
    ".db", ".sqlite", ".sqlite3", ".wal", ".shm",
    ".png", ".jpg", ".jpeg", ".ico", ".webp", ".gif", ".svg",
    ".ttf", ".otf", ".woff", ".woff2",
    ".keystore", ".jks", ".pyc", ".pyo", ".pyd", ".jar",
    ".dll", ".so", ".dylib", ".bin", ".dat", ".class", ".dex",
    ".spec", ".log", ".tmp", ".bak",
}


def is_text_file(filepath: Path) -> bool:
    if filepath.name in IGNORE_FILES or filepath.suffix.lower() in IGNORE_EXTENSIONS:
        return False
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(2048)
        if b"\x00" in chunk:
            return False
        chunk.decode("utf-8")
        return True
    except (UnicodeDecodeError, OSError):
        return False


def collect_project_files(root: Path) -> list[Path]:
    collected = []
    for cur_root, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS)
        for fname in sorted(files):
            p = Path(cur_root) / fname
            if is_text_file(p):
                collected.append(p)
    return collected


def main():
    root = Path.cwd()
    print(f"[*] Сканирую проект в: {root}")
    files = collect_project_files(root)
    if not files:
        print("[-] Не найдено ни одного текстового файла.")
        sys.exit(1)

    written = 0
    with open(root / OUTPUT_FILE, "w", encoding="utf-8", errors="replace") as out:
        for fp in files:
            rel = fp.relative_to(root).as_posix()
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")
            except Exception as ex:
                print(f"[!] Пропущен {rel}: {ex}")
                continue
            out.write("=" * 80 + "\n")
            out.write(f"FILE: {rel}\n")
            out.write("=" * 80 + "\n")
            out.write(content)
            if not content.endswith("\n"):
                out.write("\n")
            out.write("\n")
            written += 1

    size_mb = os.path.getsize(root / OUTPUT_FILE) / (1024 * 1024)
    print(f"\n[+] Готово! Экспортировано файлов: {written} ({size_mb:.2f} MB) -> {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
