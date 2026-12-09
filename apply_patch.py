#!/usr/bin/env python3
"""
Умный автоматический раскладчик патчей из .md файла по папкам проекта.
Поддерживает два режима:
  1. Целиком файл (Legacy): перезаписывает или создает файл с нуля.
  2. Точечные правки (Search/Replace): заменяет конкретные функции/блоки:
     <<<<<<< SEARCH  -> старый код -> ======= -> новый код -> >>>>>>> REPLACE
Использование:
    python apply_patch.py              # читает patch.md
    python apply_patch.py my_fix.md    # читает указанный .md
    python apply_patch.py --dry-run    # только показать, что изменится
    python apply_patch.py --self-test  # прогнать автотесты патчера
    python apply_patch.py --gui        # открыть Patcher Studio GUI
"""
import os
import re
import sys
import tempfile
from pathlib import Path

HEADER_RE = re.compile(r"^#{2,6}\s+`([^`\r\n]+)`")
FENCE_RE = re.compile(r"^(`{3,})(.*)$")
KNOWN_NO_EXT = {"Dockerfile", "Makefile", "VERSION", "v", "d"}

SEARCH_START = "<" * 7 + " SEARCH"
DIVIDER = "=" * 7
REPLACE_END = ">" * 7 + " REPLACE"


def _read_utf8_norm(path: Path) -> str:
    raw = path.read_bytes().decode("utf-8", errors="replace")
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def _write_utf8_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp_patch")
    norm_text = text
    if path.suffix.lower() in (".bat", ".cmd"):
        norm_text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    tmp.write_bytes(norm_text.encode("utf-8"))
    os.replace(tmp, path)


def _is_valid_rel_path(raw: str) -> bool:
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or " " in p:
        return False
    return ("/" in p) or ("." in p) or (p in KNOWN_NO_EXT)


def parse_search_replace_blocks(raw_content: str) -> list[tuple[str, str]]:
    """Парсит блоки Search/Replace, маркеры строго в 0-й колонке."""
    lines = raw_content.splitlines(keepends=True)
    blocks = []
    state = "OUTSIDE"
    search_buf = []
    replace_buf = []

    for line in lines:
        raw_line = line.rstrip("\r\n")
        if state == "OUTSIDE":
            if raw_line == SEARCH_START:
                state = "SEARCH"
                search_buf = []
        elif state == "SEARCH":
            if raw_line == DIVIDER:
                state = "REPLACE"
                replace_buf = []
            else:
                search_buf.append(line)
        elif state == "REPLACE":
            if raw_line == REPLACE_END:
                state = "OUTSIDE"
                blocks.append(("".join(search_buf), "".join(replace_buf)))
                search_buf = []
                replace_buf = []
            else:
                replace_buf.append(line)

    return blocks


def parse_markdown_patch(md_text: str) -> list[tuple[str, str]]:
    norm = md_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.splitlines(keepends=True)
    results: list[tuple[str, str]] = []

    pending_path: str | None = None
    in_code = False
    fence_len = 0
    buf: list[str] = []

    for line in lines:
        stripped = line.rstrip("\n")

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
    search_norm = search.replace("\r\n", "\n").replace("\r", "\n")
    replace_norm = replace.replace("\r\n", "\n").replace("\r", "\n")

    count = source.count(search_norm)
    if count == 1:
        return source.replace(search_norm, replace_norm, 1), None
    if count > 1:
        return source, f"Найдено {count} одинаковых вхождений! Дай больше строк контекста."

    src_lines = [l.rstrip() for l in source.splitlines()]
    srch_lines = [l.rstrip() for l in search_norm.splitlines()]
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
        + replace_norm
        + ("\n" if replace_norm and not replace_norm.endswith("\n") else "")
        + "".join(raw_lines[idx + n_srch :])
    )
    return new_source, None


def apply_patch_file(target: Path, content: str, dry_run: bool = False) -> tuple[str, int, str | None]:
    sr_blocks = parse_search_replace_blocks(content)

    if not sr_blocks:
        tag = "UPD" if target.exists() else "NEW"
        clean_content = content.replace("\r\n", "\n").replace("\r", "\n")
        line_cnt = clean_content.count("\n") + (0 if clean_content.endswith("\n") or not clean_content else 1)
        if not dry_run:
            _write_utf8_atomic(target, clean_content)
        return tag, line_cnt, None

    if not target.exists():
        return "ERR", 0, "Файл не существует на диске для точечного патча."

    current_text = _read_utf8_norm(target)

    for i, (srch, repl) in enumerate(sr_blocks, 1):
        current_text, err = _fuzzy_replace(current_text, srch, repl)
        if err:
            return "ERR", 0, f"Блок #{i}: {err}"

    line_cnt = current_text.count("\n") + (0 if current_text.endswith("\n") or not current_text else 1)
    tag = f"PATCH ({len(sr_blocks)} блоков)"

    if not dry_run:
        _write_utf8_atomic(target, current_text)

    return tag, line_cnt, None


def apply_files(root: Path, files: list[tuple[str, str]], dry_run: bool = False) -> tuple[int, int]:
    if not files:
        print("⚠️ В .md файле не найдено блоков кода под заголовками вида: #### `path/to/file`")
        return 0, 0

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
    return applied, errors


def run_self_test() -> int:
    print("🧪 Запуск самотестирования apply_patch.py...\n")
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        target = root / "demo/mod.py"

        md1 = "#### `demo/mod.py`\n```python\ndef a():\n    return 1\n\ndef b():\n    return 2\n```\n"
        app, err = apply_files(root, parse_markdown_patch(md1), dry_run=False)
        assert app == 1 and err == 0 and target.is_file(), "Тест 1 (NEW) упал"

        md_dry = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\n    return 1\n=======\n    return 99\n>>>>>>> REPLACE\n```\n"
        apply_files(root, parse_markdown_patch(md_dry), dry_run=True)
        assert "return 1" in _read_utf8_norm(target), "Тест 2 (dry-run) изменил файл!"

        target.write_bytes(b"def a():   \r\n    return 1\r\n\r\ndef b():\r\n    return 2\r\n")
        md_multi = (
            "#### `demo/mod.py`\n```python\n"
            "<<<<<<< SEARCH\ndef a():\n    return 1\n=======\ndef a():\n    return 10\n>>>>>>> REPLACE\n"
            "<<<<<<< SEARCH\ndef b():\n    return 2\n=======\ndef b():\n    return 20\n>>>>>>> REPLACE\n"
            "```\n"
        )
        app, err = apply_files(root, parse_markdown_patch(md_multi), dry_run=False)
        res_txt = _read_utf8_norm(target)
        assert app == 1 and err == 0 and "return 10" in res_txt and "return 20" in res_txt, f"Тест 3 упал:\n{res_txt}"

        target.write_bytes(b"x = 1\nx = 1\n")
        md_dup = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n```\n"
        _, err = apply_files(root, parse_markdown_patch(md_dup), dry_run=False)
        assert err == 1 and _read_utf8_norm(target) == "x = 1\nx = 1\n", "Тест 4 (защита от дублей) упал"

        md_miss = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\ny = 999\n=======\ny = 0\n>>>>>>> REPLACE\n```\n"
        _, err = apply_files(root, parse_markdown_patch(md_miss), dry_run=False)
        assert err == 1, "Тест 5 (отсутствующий фрагмент) упал"

    print("\n🎉 ВСЕ 5 ТЕСТОВ ПРОЙДЕНЫ! Патчер работает как швейцарские часы.")
    return 0


def main():
    args = sys.argv[1:]
    if "--gui" in args:
        import patcher_gui
        patcher_gui.launch_gui()
        return
    if "--self-test" in args:
        sys.exit(run_self_test())

    dry_run = "--dry-run" in args
    md_args = [a for a in args if not a.startswith("-")]
    patch_file = Path(md_args[0]) if md_args else Path("patch.md")

    if not patch_file.is_file():
        print(f"❌ Файл '{patch_file}' не найден. Создай patch.md и вставь туда ответ с кодом.")
        sys.exit(1)

    text = _read_utf8_norm(patch_file)
    parsed = parse_markdown_patch(text)
    _, errors = apply_files(Path.cwd(), parsed, dry_run=dry_run)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
