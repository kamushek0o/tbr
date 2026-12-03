#!/usr/bin/env python3
"""
Умный автоматический раскладчик патчей из .md файла по папкам проекта.
Поддерживает два режима:
  1. Целиком файл (Legacy): перезаписывает или создает файл с нуля.
  2. Точечные правки (Search/Replace): заменяет конкретные функции/блоки:
     <<<<<<< SEARCH
     старый код
     =======
     новый код
     >>>>>>> REPLACE
Использование:
    python apply_patch.py              # читает patch.md
    python apply_patch.py my_fix.md    # читает указанный .md
    python apply_patch.py --dry-run    # только показать, что изменится
"""
import os
import re
import sys
from pathlib import Path

HEADER_RE = re.compile(r"^#{2,6}\s+`([^`\r\n]+)`")
FENCE_RE = re.compile(r"^(`{3,})(.*)$")
KNOWN_NO_EXT = {"Dockerfile", "Makefile", "VERSION", "v", "d"}

SEARCH_START = "<<<<<<< SEARCH"
DIVIDER = "======="
REPLACE_END = ">>>>>>> REPLACE"


def _is_valid_rel_path(raw: str) -> bool:
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or " " in p:
        return False
    return ("/" in p) or ("." in p) or (p in KNOWN_NO_EXT)


def parse_search_replace_blocks(raw_content: str) -> list[tuple[str, str]]:
    """Парсит блоки вида <<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE"""
    lines = raw_content.splitlines(keepends=True)
    blocks = []
    state = "OUTSIDE"
    search_buf = []
    replace_buf = []

    for line in lines:
        stripped = line.strip()
        if state == "OUTSIDE":
            if stripped == SEARCH_START:
                state = "SEARCH"
                search_buf = []
        elif state == "SEARCH":
            if stripped == DIVIDER:
                state = "REPLACE"
                replace_buf = []
            else:
                search_buf.append(line)
        elif state == "REPLACE":
            if stripped == REPLACE_END:
                state = "OUTSIDE"
                blocks.append(("".join(search_buf), "".join(replace_buf)))
                search_buf = []
                replace_buf = []
            else:
                replace_buf.append(line)

    return blocks


def parse_markdown_patch(md_text: str) -> list[tuple[str, str]]:
    lines = md_text.splitlines(keepends=True)
    results: list[tuple[str, str]] = []

    pending_path: str | None = None
    in_code = False
    fence_len = 0
    buf: list[str] = []

    for line in lines:
        stripped = line.rstrip("\r\n")

        if not in_code:
            m_hdr = HEADER_RE.match(stripped)
            if m_hdr:
                cand = m_hdr.group(1).strip().replace("\\", "/")
                pending_path = cand if _is_valid_rel_path(cand) else None
                continue

            if pending_path is not None:
                m_fence = FENCE_RE.match(stripped)
                if m_fence:
                    in_code = True
                    fence_len = len(m_fence.group(1))
                    buf = []
                    continue
                if stripped.startswith("#"):
                    pending_path = None
        else:
            m_end = FENCE_RE.match(stripped)
            if m_end and len(m_end.group(1)) >= fence_len and not m_end.group(2).strip():
                results.append((pending_path, "".join(buf)))
                pending_path = None
                in_code = False
                fence_len = 0
                buf = []
            else:
                buf.append(line)

    return results


def _fuzzy_replace(source: str, search: str, replace: str) -> tuple[str, str | None]:
    """Замена с поддержкой нормализации пробелов и окончаний строк."""
    # 1. Прямой точный поиск
    count = source.count(search)
    if count == 1:
        return source.replace(search, replace, 1), None
    if count > 1:
        return source, f"Найдено {count} одинаковых вхождений! Дай больше строк контекста."

    # 2. Нестрогий поиск (без учета trailing spaces и разных переводов строк)
    src_lines = [l.rstrip() for l in source.splitlines()]
    srch_lines = [l.rstrip() for l in search.splitlines()]

    if not srch_lines:
        return source, "Блок SEARCH пустой."

    match_indices = []
    n_srch = len(srch_lines)
    for i in range(len(src_lines) - n_srch + 1):
        if src_lines[i : i + n_srch] == srch_lines:
            match_indices.append(i)

    if not match_indices:
        return source, "Фрагмент кода из SEARCH не найден в файле."
    if len(match_indices) > 1:
        return source, f"Нестрогий поиск нашел {len(match_indices)} вхождений! Добавь контекст."

    idx = match_indices[0]
    raw_lines = source.splitlines(keepends=True)
    new_source = (
        "".join(raw_lines[:idx])
        + replace
        + ("\n" if replace and not replace.endswith("\n") else "")
        + "".join(raw_lines[idx + n_srch :])
    )
    return new_source, None


def apply_patch_file(target: Path, content: str, dry_run: bool = False) -> tuple[str, int, str | None]:
    sr_blocks = parse_search_replace_blocks(content)

    # Режим 1: Полная запись файла
    if not sr_blocks:
        tag = "UPD" if target.exists() else "NEW"
        line_cnt = content.count("\n") + (0 if content.endswith("\n") or not content else 1)
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp_patch")
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, target)
        return tag, line_cnt, None

    # Режим 2: Точечные Search/Replace правки
    if not target.exists():
        return "ERR", 0, "Файл не существует на диске для точечного патча."

    source_text = target.read_text(encoding="utf-8", errors="replace")
    current_text = source_text

    for i, (srch, repl) in enumerate(sr_blocks, 1):
        current_text, err = _fuzzy_replace(current_text, srch, repl)
        if err:
            return "ERR", 0, f"Блок #{i}: {err}"

    line_cnt = current_text.count("\n") + (0 if current_text.endswith("\n") or not current_text else 1)
    tag = f"PATCH ({len(sr_blocks)} блоков)"

    if not dry_run:
        tmp = target.with_name(target.name + ".tmp_patch")
        tmp.write_text(current_text, encoding="utf-8")
        os.replace(tmp, target)

    return tag, line_cnt, None


def apply_files(root: Path, files: list[tuple[str, str]], dry_run: bool = False) -> None:
    if not files:
        print("⚠️ В .md файле не найдено блоков кода под заголовками вида: #### `path/to/file`")
        return

    root_resolved = root.resolve()
    applied = 0
    errors = 0

    for rel_str, content in files:
        target = (root_resolved / rel_str).resolve()
        try:
            target.relative_to(root_resolved)
        except ValueError:
            print(f"❌ Пропущен небезопасный путь: {rel_str}")
            errors += 1
            continue

        tag, line_cnt, err = apply_patch_file(target, content, dry_run=dry_run)
        prefix = "[DRY] " if dry_run else ""

        if err:
            print(f"❌ {prefix}{rel_str}: {err}")
            errors += 1
        else:
            print(f"✅ {prefix}[{tag}] {rel_str} ({line_cnt} строк)")
            applied += 1

    print(f"\n📊 Обработано: {applied} | Ошибок: {errors}")


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    md_args = [a for a in args if not a.startswith("-")]
    patch_file = Path(md_args[0]) if md_args else Path("patch.md")

    if not patch_file.is_file():
        print(f"❌ Файл '{patch_file}' не найден. Создай patch.md и вставь туда ответ с кодом.")
        sys.exit(1)

    text = patch_file.read_text(encoding="utf-8", errors="replace")
    parsed = parse_markdown_patch(text)
    apply_files(Path.cwd(), parsed, dry_run=dry_run)


if __name__ == "__main__":
    main()