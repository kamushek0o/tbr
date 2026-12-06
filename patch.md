Увидел твой `input_file_2.txt`! Оборвалось ровно внутри `web/routes/analytics_bp.py` на строке `writer = csv.writer(output, delimiter=';')`.

Хорошая новость: **твой `apply_patch.py` сам не применяет незакрытый блок в конце файла** — так что `analytics_bp.py` он не затёр и не сломал.
Но при прогоне `input_file_2.txt` в песочнице вылезла ещё одна дикая штука: **`apply_patch.py` не мог пропатчить сам себя**, потому что у него в собственном docstring наверху стояли отступленные `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE`, и `line.strip()` принимал их за реальный Search/Replace-блок! Плюс в `core/turbo_recheck.py` из того дампа я доловил ещё 3 бага (`detect_qbittorrent_port()` без `cfg.config`, срабатывание на стартовый `checkingResumeData` в qB и пустой `live` при подвисании WebUI).

### Как безопасно накатить (без потери уже готового из `input_file_2.txt`)
1. Если `input_file_2.txt` ещё не прогонял — просто прогони `python apply_patch.py input_file_2.txt` (он применит все 17 готовых файлов, проигнорит оборванный `analytics_bp.py` в конце и ругнётся только на сам `apply_patch.py` — это ок).
2. Затем накати **этот** патч поверх (в нём починенный `apply_patch.py`, дожатый `core/turbo_recheck.py`, расширенный `tests_smoke.py` и все 6 недописанных Flask-роутов).
3. Прогони `python v && python tests_smoke.py`.

### План
1. Починить самопатч в `apply_patch.py` (проверка маркеров строго с 0-й колонки + убраны голые маркеры из docstring).
2. Дожать `core/turbo_recheck.py` (`cfg.config`, игнор `checkingResumeData`, защита от пустого `live` и гонок) + докинуть юнит-тест логики `tick()` в `tests_smoke.py`.
3. Выдать целиком все 6 недописанных Flask-роутов (`analytics_bp`, `insights_bp`, `deep_analytics_bp`, `tuner_bp`, `timers_bp`, `safety_bp`) с валидацией `int()`/`float()`.
4. Отдельным блоком (без бэктиков в заголовках, чтобы `apply_patch.py` не насоздавал Android-папок в репо `tbr PRO`) выдать фиксы для `tbr-widget`.

---

#### `apply_patch.py`
```python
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
    tmp.write_bytes(text.encode("utf-8"))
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
```

#### `core/turbo_recheck.py`
```python
# core/turbo_recheck.py
import json
import time
import threading
from utils.config import cfg
from utils.helpers import write_log, write_error_log
from core.app_state_db import app_state_db
from core.disk_monitor import _get_mount_key
from core.qb_api import detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info, send_qb_command
from core.lineage_notes_events import push_activity

INACTIVE_STATES = {'pausedup', 'pauseddl', 'stoppedup', 'stoppeddl', 'error', 'missingfiles'}


def is_actual_checking_state(state_str):
    st = str(state_str or '').strip().lower()
    return ('check' in st) and (st != 'checkingresumedata')


class TurboRecheckController:
    def __init__(self):
        self._lock = threading.Lock()
        self._observed_checking_hashes = set()
        self._init_table()
        threading.Thread(target=self._delayed_crash_recovery, daemon=True).start()

    def _init_table(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS turbo_recheck_state (
                            id INTEGER PRIMARY KEY CHECK(id = 1),
                            enabled INTEGER NOT NULL DEFAULT 0,
                            is_active INTEGER NOT NULL DEFAULT 0,
                            scope_mode TEXT NOT NULL DEFAULT 'ALL',
                            cooldown_sec INTEGER NOT NULL DEFAULT 10,
                            pause_checked_on_finish INTEGER NOT NULL DEFAULT 1,
                            paused_hashes_json TEXT NOT NULL DEFAULT '[]',
                            checked_hashes_json TEXT NOT NULL DEFAULT '[]',
                            target_drive TEXT NOT NULL DEFAULT '',
                            started_at REAL NOT NULL DEFAULT 0,
                            last_check_seen_at REAL NOT NULL DEFAULT 0
                        );
                    """)
                    conn.execute("INSERT OR IGNORE INTO turbo_recheck_state (id) VALUES (1)")
                    cols = {r['name'] for r in conn.execute("PRAGMA table_info(turbo_recheck_state)").fetchall()}
                    if 'pause_checked_on_finish' not in cols:
                        conn.execute("ALTER TABLE turbo_recheck_state ADD COLUMN pause_checked_on_finish INTEGER NOT NULL DEFAULT 1")
                    if 'checked_hashes_json' not in cols:
                        conn.execute("ALTER TABLE turbo_recheck_state ADD COLUMN checked_hashes_json TEXT NOT NULL DEFAULT '[]'")
            except Exception as e:
                write_error_log("turbo_recheck init", e)

    def get_state(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    row = conn.execute("SELECT * FROM turbo_recheck_state WHERE id = 1").fetchone()
                    if row:
                        d = dict(row)
                        d['paused_hashes'] = json.loads(d.get('paused_hashes_json') or '[]')
                        d['checked_hashes'] = json.loads(d.get('checked_hashes_json') or '[]')
                        return d
            except Exception:
                pass
        return {
            'id': 1, 'enabled': 0, 'is_active': 0, 'scope_mode': 'ALL',
            'cooldown_sec': 10, 'pause_checked_on_finish': 1,
            'paused_hashes': [], 'checked_hashes': [], 'target_drive': '',
            'started_at': 0, 'last_check_seen_at': 0
        }

    def save_settings(self, enabled=None, scope_mode=None, cooldown_sec=None, pause_checked_on_finish=None):
        st = self.get_state()
        en = int(enabled) if enabled is not None else st['enabled']
        mode = 'SAME_DISK' if str(scope_mode).upper() == 'SAME_DISK' else 'ALL'
        cd = max(3, min(300, int(cooldown_sec if cooldown_sec is not None else st['cooldown_sec'])))
        p_chk = int(pause_checked_on_finish) if pause_checked_on_finish is not None else st.get('pause_checked_on_finish', 1)

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    """UPDATE turbo_recheck_state
                       SET enabled = ?, scope_mode = ?, cooldown_sec = ?, pause_checked_on_finish = ?
                       WHERE id = 1""",
                    (en, mode, cd, p_chk)
                )
        app_state_db.add_audit_event('automation', 'Настройки Турбо-Речека', f"enabled={bool(en)}, scope={mode}, cd={cd}s, pause_checked={bool(p_chk)}", actor='admin')
        return self.get_state()

    def _delayed_crash_recovery(self):
        time.sleep(4.0)
        with self._lock:
            st = self.get_state()
            if not st.get('is_active'):
                return

            ip, port = detect_qbittorrent_port(cfg.config)
            if not port or not check_qb_api_alive(ip, port):
                return

            live = get_live_torrent_info(ip, port)
            if not live:
                return
            is_checking_now = any(is_actual_checking_state(v.get('state')) for v in live.values())
            if not is_checking_now:
                checked = st.get('checked_hashes') or []
                if st.get('pause_checked_on_finish', 1) and checked:
                    send_qb_command(ip, port, 'stop', '|'.join(checked))
                checked_lower = {h.lower() for h in checked}
                hashes = [h for h in (st.get('paused_hashes') or []) if h.lower() not in checked_lower]
                if hashes:
                    send_qb_command(ip, port, 'start', '|'.join(hashes))
                with app_state_db._lock:
                    with app_state_db._get_conn() as conn:
                        conn.execute(
                            "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1"
                        )
                self._observed_checking_hashes.clear()
                write_log('automation', f"Турбо-речек: Crash Recovery восстановил {len(hashes)} раздач после перезапуска сервера")
                app_state_db.add_audit_event('automation', 'Турбо-речек (Crash Recovery)', f"Возобновлено раздач: {len(hashes)}")

    def emergency_restore(self, actor='admin'):
        with self._lock:
            st = self.get_state()
            hashes = st.get('paused_hashes') or []
            ip, port = detect_qbittorrent_port(cfg.config)
            if hashes and port:
                send_qb_command(ip, port, 'start', '|'.join(hashes))

            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute(
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )
            self._observed_checking_hashes.clear()
            msg = f"Принудительно возобновлено {len(hashes)} раздач из слепка"
            write_log('automation', f"Турбо-речек аварийный возврат: {msg}")
            app_state_db.add_audit_event('automation', 'Турбо-речек аварийный сброс', msg, actor=actor)
            push_activity('turbo_recheck', msg)
            return True, msg

    def tick(self, ip, port, live):
        with self._lock:
            st = self.get_state()
            if not st.get('enabled') and not st.get('is_active'):
                return
            if not live:
                return

            now = time.time()
            checking_torrents = {}
            for raw_h, info in live.items():
                if is_actual_checking_state(info.get('state')):
                    checking_torrents[raw_h.lower()] = (raw_h, info)

            if checking_torrents:
                for raw_h, _ in checking_torrents.values():
                    self._observed_checking_hashes.add(raw_h)

                ch_map = {h.lower(): h for h in (st.get('checked_hashes') or [])}
                for h in self._observed_checking_hashes:
                    ch_map[h.lower()] = h
                ch_json = json.dumps(list(ch_map.values()))

                with app_state_db._lock:
                    with app_state_db._get_conn() as conn:
                        conn.execute(
                            "UPDATE turbo_recheck_state SET last_check_seen_at = ?, checked_hashes_json = ? WHERE id = 1",
                            (now, ch_json)
                        )

                if not st.get('is_active'):
                    checking_drives = set()
                    for _, info in checking_torrents.values():
                        path = info.get('content_path') or info.get('save_path') or ''
                        checking_drives.add(_get_mount_key(path))

                    scope_mode = st.get('scope_mode', 'ALL')
                    target_drive_lbl = ", ".join(sorted(checking_drives)) if checking_drives else "ALL"
                    if scope_mode == 'ALL':
                        target_drive_lbl = "ALL"

                    snapshot_hashes = []
                    checking_hashes = set(checking_torrents.keys())
                    for raw_h, info in live.items():
                        hl = raw_h.lower()
                        if hl in checking_hashes:
                            continue
                        cur_state = str(info.get('state', '')).lower()
                        if cur_state not in INACTIVE_STATES and not is_actual_checking_state(cur_state):
                            if scope_mode == 'SAME_DISK':
                                p = info.get('content_path') or info.get('save_path') or ''
                                if _get_mount_key(p) not in checking_drives:
                                    continue
                            snapshot_hashes.append(raw_h)

                    with app_state_db._lock:
                        with app_state_db._get_conn() as conn:
                            conn.execute(
                                """UPDATE turbo_recheck_state
                                   SET is_active = 1, paused_hashes_json = ?, checked_hashes_json = ?,
                                       target_drive = ?, started_at = ?, last_check_seen_at = ?
                                   WHERE id = 1""",
                                (json.dumps(snapshot_hashes), ch_json, target_drive_lbl, now, now)
                            )

                    if snapshot_hashes:
                        send_qb_command(ip, port, 'stop', '|'.join(snapshot_hashes))
                    log_msg = f"Турбо-речек активирован: приостановлено {len(snapshot_hashes)} активных раздач ({target_drive_lbl})"
                    write_log('automation', log_msg)
                    app_state_db.add_audit_event('automation', 'Турбо-речек активирован', log_msg)
                    push_activity('turbo_recheck', log_msg)
            elif st.get('is_active'):
                cooldown = max(3, int(st.get('cooldown_sec', 10)))
                last_seen = float(st.get('last_check_seen_at') or 0)
                if (now - last_seen) >= cooldown:
                    ch_map = {h.lower(): h for h in (st.get('checked_hashes') or [])}
                    for h in self._observed_checking_hashes:
                        ch_map[h.lower()] = h
                    all_checked = list(ch_map.values())

                    if st.get('pause_checked_on_finish', 1) and all_checked:
                        send_qb_command(ip, port, 'stop', '|'.join(all_checked))

                    checked_lower = set(ch_map.keys())
                    snapshot_hashes = [h for h in (st.get('paused_hashes') or []) if h.lower() not in checked_lower]
                    if snapshot_hashes:
                        send_qb_command(ip, port, 'start', '|'.join(snapshot_hashes))

                    with app_state_db._lock:
                        with app_state_db._get_conn() as conn:
                            conn.execute(
                                """UPDATE turbo_recheck_state
                                   SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = ''
                                   WHERE id = 1"""
                            )
                    self._observed_checking_hashes.clear()
                    chk_lbl = f", проверено и поставлено на паузу: {len(all_checked)}" if st.get('pause_checked_on_finish', 1) else ""
                    log_msg = f"Проверка завершена. Возобновлено раздач: {len(snapshot_hashes)}{chk_lbl}"
                    write_log('automation', f"Турбо-речек: {log_msg}")
                    app_state_db.add_audit_event('automation', 'Турбо-речек завершён', log_msg)
                    push_activity('turbo_recheck', log_msg)


turbo_recheck_ctrl = TurboRecheckController()
```

#### `tests_smoke.py`
```python
#!/usr/bin/env python3
"""Быстрый набор смоук-тестов для tbr PRO (патчер, Rainmeter, WinCache, Turbo-Recheck, Flask API)."""
import time


def test_patcher():
    import apply_patch
    assert apply_patch.run_self_test() == 0


def test_desktop_snapshot_and_kv():
    from core.desktop_snapshot import format_desktop_kv, get_desktop_snapshot, _compute_top10_cached
    kv = format_desktop_kv({'a': None, 'b': 'null', 'c': '', 'd': 12.5, 'e': 'line1\nline2'})
    assert 'a=-' in kv and 'b=-' in kv and 'c=-' in kv and 'd=12.5' in kv and 'e=line1 line2' in kv

    snap = get_desktop_snapshot()
    for i in range(1, 11):
        assert f'top{i}_name' in snap and f'top{i}_norm' in snap
    for h in range(24):
        assert f'h{h}' in snap

    fake_live = {
        'a' * 40: {'name': 'Huge 2TB', 'uploaded': 2 * 1024 ** 4, 'tracker': 'http://tr1.org', 'tags': ''},
        'b' * 40: {'name': 'Small 50GB', 'uploaded': 50 * 1024 ** 3, 'tracker': 'http://tr2.org', 'tags': ''},
    }
    res_log = _compute_top10_cached(fake_live, 'torrents', 'all', scale_top='log10')
    assert res_log['top1_norm'] == 100.0 and res_log['top2_norm'] > 80.0, f"log10 failed: {res_log}"
    assert res_log['top2_gb'] == 50.0


def test_rainmeter_ini_generation():
    from core.rainmeter_gen import generate_rainmeter_ini, DEFAULT_RM_CONFIG
    cfg_1 = dict(DEFAULT_RM_CONFIG, top_n=7, top_period='7d', scale_top='log10', bg_gradient=True, columns=1)
    ini_1 = generate_rainmeter_ini(cfg_1, 'http://0.0.0.0:5000', 'tbr_api_test')
    assert 'ServerURL=http://127.0.0.1:5000' in ini_1
    assert 'ApiToken=tbr_api_test' in ini_1
    assert 'URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#' in ini_1
    assert '0.0.0.0' not in ini_1 and 'ParseKV.lua' not in ini_1 and 'CURRENTCONFIGHEIGHT' not in ini_1
    assert 'Text "%1 (%2)"' not in ini_1 and '[MeterQbErr]' in ini_1
    assert 'Fill LinearGradient MyBgGrad' in ini_1
    assert '[MeasureTop7Name]' in ini_1 and '[MeasureTop8Name]' not in ini_1

    cfg_2 = dict(DEFAULT_RM_CONFIG, columns=2, skin_width=560, padding=12)
    ini_2 = generate_rainmeter_ini(cfg_2, 'http://127.0.0.1:5000', 'tok')
    assert 'SkinWidth=560' in ini_2
    assert 'X=286' in ini_2 and 'W=262' in ini_2


def test_win_cache_safety():
    import patcher_gui  # noqa: F401
    from core.win_cache_api import get_memory_breakdown, purge_windows_cache, request_uac_elevation, IS_WINDOWS
    mem = get_memory_breakdown()
    assert isinstance(mem, dict) and 'free_mb' in mem and 'standby_mb' in mem
    if not IS_WINDOWS:
        ok, _, _ = purge_windows_cache()
        assert ok is False
        ok_uac, _ = request_uac_elevation()
        assert ok_uac is False


def test_turbo_recheck_logic():
    import core.turbo_recheck as tr_mod
    from core.turbo_recheck import turbo_recheck_ctrl, INACTIVE_STATES, is_actual_checking_state
    from core.app_state_db import app_state_db

    prev = turbo_recheck_ctrl.get_state()
    orig_send = tr_mod.send_qb_command
    calls = []
    tr_mod.send_qb_command = lambda ip, port, act, hashes: (calls.append((act, hashes)), True)[1]
    try:
        assert 'pausedup' in INACTIVE_STATES
        assert is_actual_checking_state('checkingUP') is True
        assert is_actual_checking_state('checkingResumeData') is False

        turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='ALL', cooldown_sec=3, pause_checked_on_finish=1)
        turbo_recheck_ctrl.tick('127.0.0.1', 8080, {'A' * 40: {'state': 'checkingResumeData', 'save_path': 'D:\\t'}})
        assert turbo_recheck_ctrl.get_state()['is_active'] == 0

        turbo_recheck_ctrl.tick('127.0.0.1', 8080, {'A' * 40: {'state': 'checkingUP', 'save_path': 'D:\\t'}, 'B' * 40: {'state': 'uploading', 'save_path': 'D:\\t'}})
        st_mid = turbo_recheck_ctrl.get_state()
        assert st_mid['is_active'] == 1 and ('B' * 40) in st_mid['paused_hashes']
        assert ('stop', 'B' * 40) in calls

        with app_state_db._lock, app_state_db._get_conn() as conn:
            conn.execute("UPDATE turbo_recheck_state SET last_check_seen_at = ? WHERE id = 1", (time.time() - 10,))
        turbo_recheck_ctrl.tick('127.0.0.1', 8080, {'A' * 40: {'state': 'uploading', 'save_path': 'D:\\t'}, 'B' * 40: {'state': 'pausedUP', 'save_path': 'D:\\t'}})
        assert turbo_recheck_ctrl.get_state()['is_active'] == 0
        assert ('stop', 'A' * 40) in calls and ('start', 'B' * 40) in calls
    finally:
        tr_mod.send_qb_command = orig_send
        turbo_recheck_ctrl._observed_checking_hashes.clear()
        with app_state_db._lock, app_state_db._get_conn() as conn:
            conn.execute("UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1")
        turbo_recheck_ctrl.save_settings(
            enabled=prev.get('enabled', 0),
            scope_mode=prev.get('scope_mode', 'ALL'),
            cooldown_sec=prev.get('cooldown_sec', 10),
            pause_checked_on_finish=prev.get('pause_checked_on_finish', 1)
        )


def test_flask_endpoints():
    from web.app import app
    from core.profiles_db import profiles_db
    prev_exposed = app.config.get('IS_EXPOSED', False)
    app.config['IS_EXPOSED'] = True
    try:
        cl = app.test_client()
        r_bad = cl.get('/api/widget/desktop?format=ini&token=invalid_token_123')
        assert r_bad.status_code == 401, f"Expected 401 on bad token, got {r_bad.status_code}"

        viewer = next((p for p in profiles_db.list_profiles() if p.get('role') == 'viewer' and p.get('api_token')), None)
        if viewer:
            tok = viewer['api_token']
            r_ok = cl.get(f'/api/widget/desktop?format=ini&token={tok}')
            assert r_ok.status_code == 200 and 'qb_status=' in r_ok.get_data(as_text=True)
            assert cl.get('/api/win_cache/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
            assert cl.get('/api/rainmeter/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
    finally:
        app.config['IS_EXPOSED'] = prev_exposed


def main():
    tests = [
        ("apply_patch --self-test", test_patcher),
        ("desktop_snapshot + log10 + format=ini", test_desktop_snapshot_and_kv),
        ("rainmeter_gen (1-col & 2-col INI)", test_rainmeter_ini_generation),
        ("win_cache cross-platform safety", test_win_cache_safety),
        ("turbo_recheck controller & state", test_turbo_recheck_logic),
        ("Flask API & RBAC (401/403/200)", test_flask_endpoints),
    ]
    for name, fn in tests:
        fn()
        print(f"✅ [PASS] {name}")
    print("\n🎉 Все смоук-тесты пройдены без ошибок!")


if __name__ == '__main__':
    main()
```

#### `web/routes/analytics_bp.py`
```python
# web/routes/analytics_bp.py
import os
import io
import csv
import time
import datetime
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g

from utils.config import cfg
from utils.helpers import sanitize_csv_cell, format_file_size, LOG_FOLDER
from core.torrent_parser import get_global_torrent_summaries, get_live_merged_summaries
from core.summary_tracker import summary_tracker
from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.private_vault import get_hidden_hashes, filter_summary_stats_for_role
from core.torrent_targets import list_targets
from core.health_score import enrich_live_metrics
from core.scheduler import MIN_DELTA_SEC
from core.widget_service import build_detailed_speed_series, build_hourly_aggregated_speed_series, compute_top_n_torrents
from core.analytics_insights import invalidate_insights_cache, get_heatmap_365, get_records_and_comparisons
from web.security import HASH_RE

analytics_bp = Blueprint('analytics_bp', __name__)


def _parse_day_bounds(date_str):
    try:
        d = datetime.datetime.strptime(str(date_str).strip(), '%Y-%m-%d')
    except ValueError:
        d = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    start_ts = d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    end_ts = d.replace(hour=23, minute=59, second=59, microsecond=999999).timestamp()
    return d.strftime('%Y-%m-%d'), start_ts, end_ts


def _is_strict_localhost():
    if os.path.exists('/.dockerenv') or bool(os.environ.get('TBR_DATA_DIR', '').strip()):
        return False
    if request.headers.get('X-Forwarded-For') or request.headers.get('X-Real-IP'):
        return False
    return (request.remote_addr or '').strip() in ('127.0.0.1', '::1')


def _get_live_dict():
    ip, port = detect_qbittorrent_port(cfg.config)
    return get_live_torrent_info(ip, port) if port else {}


@analytics_bp.route('/api/summary')
def api_summary():
    summaries = get_live_merged_summaries()
    stats = summary_tracker.get_stats(summaries)
    live = _get_live_dict()
    targets = list_targets()
    live_lower = {k.lower(): v for k, v in live.items()}

    for it in stats.get('items', []):
        hl = (it.get('hash_id') or it.get('hash') or '').lower()
        enrich_live_metrics(it, live_lower.get(hl), targets.get(hl))

    role = g.get('role') or 'viewer'
    if role != 'admin':
        stats = filter_summary_stats_for_role(stats, role, get_hidden_hashes(live))
    return jsonify(stats)


@analytics_bp.route('/api/analytics/history')
def api_analytics_history():
    t_hash = request.args.get('hash', 'all')
    if t_hash != 'all' and not HASH_RE.fullmatch(t_hash):
        return jsonify([])
    if t_hash != 'all' and g.get('role') != 'admin':
        if t_hash.lower() in get_hidden_hashes(_get_live_dict()):
            return jsonify([])
    limit = min(100, max(1, request.args.get('limit', 36, type=int)))
    return jsonify(summary_tracker.get_torrent_hourly_history(t_hash, limit_hours=limit))


@analytics_bp.route('/api/analytics/charts')
def api_analytics_charts():
    chart = request.args.get('chart', 'all')
    hours = request.args.get('hours', 24, type=int)
    top_n = max(1, min(25, request.args.get('top_n', 5, type=int)))
    top_period = request.args.get('top_period', '1d')
    win_hours = hours if hours in (6, 12, 24, 72, 168) else 24

    if chart == 'hourly':
        series = build_detailed_speed_series(summary_tracker.db, hours=win_hours) if win_hours <= 24 else build_hourly_aggregated_speed_series(summary_tracker.db, hours=win_hours)
        return jsonify({'hourly': {'hours': win_hours, 'labels': [p['label'] for p in series], 'values': [p['speed_mbs'] for p in series], 'meta': series}})

    if chart == 'daily':
        rows = summary_tracker.db.get_snapshots_since(time.time() - (14 * 86400))
        daily_map, prev_row = {}, None
        for r in rows:
            if prev_row is not None:
                t1, t2 = prev_row['timestamp'], r['timestamp']
                dt_sec, delta = t2 - t1, max(0, r['total_uploaded'] - prev_row['total_uploaded'])
                if dt_sec >= MIN_DELTA_SEC and delta > 0:
                    cur_ts = datetime.datetime.fromtimestamp(t1).replace(minute=0, second=0, microsecond=0).timestamp()
                    while cur_ts < t2:
                        b_end = cur_ts + 3600.0
                        overlap = min(t2, b_end) - max(t1, cur_ts)
                        if overlap > 0:
                            dk = datetime.datetime.fromtimestamp(cur_ts).strftime('%Y-%m-%d')
                            daily_map[dk] = daily_map.get(dk, 0.0) + delta * (overlap / dt_sec)
                        cur_ts = b_end
            prev_row = r
        s_days = sorted(daily_map.keys())[-14:]
        return jsonify({'daily': {'labels': [f"{d[8:10]}.{d[5:7]}" for d in s_days], 'values': [round(daily_map[d] / (1024 ** 3), 3) for d in s_days]}})

    summaries = get_global_torrent_summaries()
    live = _get_live_dict()
    if g.get('role') != 'admin':
        hidden = get_hidden_hashes(live)
        if hidden:
            summaries = [s for s in summaries if (s.get('hash_id') or s.get('hash') or '').lower() not in hidden]

    if chart == 'top5':
        per = top_period if top_period in ('1d', '7d', '30d', 'all') else '1d'
        top_items, others = compute_top_n_torrents(summary_tracker.db, summaries, live=live, top_n=top_n, period=per, with_others=True)
        return jsonify({'top5': {'n': top_n, 'period': per, 'labels': [x['short_name'] for x in top_items], 'full_labels': [x['full_name'] for x in top_items], 'values': [x['gb'] for x in top_items], 'others': others}})

    return jsonify(summary_tracker.get_charts_data(summaries, hours=hours, top_n=top_n, top_period=top_period))


@analytics_bp.route('/api/smart_calc', methods=['POST'])
def api_smart_calc():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'Неверный формат JSON'}), 400
    return jsonify(summary_tracker.calculate_smart_forecast(
        str(data.get('target_type', 'torrent')), str(data.get('hash', '')),
        str(data.get('target', ''))[:64], str(data.get('speed', ''))[:64], get_live_merged_summaries()
    ))


@analytics_bp.route('/api/smart_calc/export', methods=['POST'])
def api_smart_calc_export():
    data = request.get_json(silent=True) or {}
    forecast_data = data.get('forecast_data')
    rows = forecast_data.get('forecast_rows') if isinstance(forecast_data, dict) else None
    if not isinstance(rows, list) or len(rows) > 100 or not all(isinstance(r, dict) for r in rows):
        return jsonify({'success': False, 'error': 'Некорректные строки прогноза'}), 400
    filepath, filename = summary_tracker.export_forecast_csv(forecast_data)
    if not filepath:
        return jsonify({'success': False, 'error': 'Ошибка создания файла'}), 500
    with open(filepath, 'rb') as f:
        file_bytes = f.read()
    return Response(file_bytes, mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}"})


@analytics_bp.route('/api/export_csv', methods=['GET', 'POST'])
def api_export_csv():
    role = g.get('role') or 'viewer'
    if request.method == 'POST':
        req_data = request.get_json(silent=True)
        items = req_data.get('items') if isinstance(req_data, dict) else None
        if not isinstance(items, list) or len(items) > 5000 or not all(isinstance(x, dict) for x in items):
            return jsonify({'error': 'Некорректный список или превышен лимит 5000 строк'}), 400
        summary_tracker.save_manual_csv(items)
    else:
        stats = summary_tracker.get_stats(get_live_merged_summaries())
        if role != 'admin':
            stats = filter_summary_stats_for_role(stats, role, get_hidden_hashes(_get_live_dict()))
        items = stats.get('items', [])

    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['Имя', 'Хэш', 'Размер (байт)', 'Размер (ГБ)', 'Отдано (байт)', 'Отдано (ГБ)', 'Ratio', 'Ср. скорость (всё время)', 'Скорость за 1ч', 'Скорость за 24ч', 'МБ/ч', 'МБ/день', 'Ratio/ч (всего)', 'Ratio/ч (1ч)', 'Ratio/ч (24ч)', 'Дата создания'])
    for s in items:
        sz = int(s.get('size', 0)) if isinstance(s.get('size'), (int, float)) else 0
        up = int(s.get('uploaded', 0)) if isinstance(s.get('uploaded'), (int, float)) else 0
        rt = float(s.get('ratio', 0.0)) if isinstance(s.get('ratio'), (int, float)) else 0.0
        writer.writerow([
            sanitize_csv_cell(s.get('name', '')), sanitize_csv_cell(s.get('hash_id', '')),
            sz, f"{sz / (1024 ** 3):.2f}", up, f"{up / (1024 ** 3):.2f}", f"{rt:.2f}",
            sanitize_csv_cell(s.get('speed_all_time_fmt', '0 B/s')), sanitize_csv_cell(s.get('speed_1h_fmt', '0 B/s')),
            sanitize_csv_cell(s.get('speed_24h_fmt', '0 B/s')), sanitize_csv_cell(s.get('vol_hour_fmt', '0.00 МБ/ч')),
            sanitize_csv_cell(s.get('vol_day_fmt', '0.00 МБ/день')), sanitize_csv_cell(s.get('ratio_h_all_fmt', '0.000 /ч')),
            sanitize_csv_cell(s.get('ratio_h_hour_fmt', '0.000 /ч')), sanitize_csv_cell(s.get('ratio_h_day_fmt', '0.000 /ч')),
            sanitize_csv_cell(s.get('created', ''))
        ])
    filename = f"summary_manual_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(output.getvalue().encode('utf-8-sig'), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={filename}"})


@analytics_bp.route('/api/logs/can_open_folder')
def api_logs_can_open_folder():
    if g.get('role') != 'admin':
        return jsonify({'can_open': False}), 403
    return jsonify({'can_open': _is_strict_localhost() and os.name == 'nt'})


@analytics_bp.route('/api/logs/open_folder', methods=['POST'])
def api_logs_open_folder():
    if g.get('role') != 'admin' or not _is_strict_localhost() or os.name != 'nt':
        return jsonify({'success': False, 'error': 'Доступно только локально с localhost'}), 403
    try:
        os.startfile(LOG_FOLDER)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@analytics_bp.route('/api/logs/days')
def api_logs_days():
    if g.get('role') != 'admin':
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify({'days': summary_tracker.db.get_available_snapshot_days(limit=90)})


@analytics_bp.route('/api/logs/day')
def api_logs_by_day():
    if g.get('role') != 'admin':
        return jsonify({'error': 'Только для Admin'}), 403
    date_str, start_ts, end_ts = _parse_day_bounds(request.args.get('date', ''))
    res = summary_tracker.db.get_snapshots_by_day_paginated(start_ts, end_ts, page=request.args.get('page', 1, type=int), per_page=request.args.get('per_page', 15, type=int))
    for it in res['items']:
        it['uploaded_fmt'] = format_file_size(it.get('total_uploaded', 0))
        it['size_fmt'] = format_file_size(it.get('total_size', 0))
    res['date'] = date_str
    return jsonify(res)


@analytics_bp.route('/api/logs/snapshot/ignore', methods=['POST'])
def api_logs_snapshot_ignore():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    try:
        snap_id = int(data.get('id'))
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректный id снимка'}), 400
    ignored = bool(data.get('ignored', True))
    ok = summary_tracker.db.set_snapshot_ignored(snap_id, ignored=ignored)
    if not ok:
        return jsonify({'success': False, 'error': 'Снимок не найден'}), 404
    invalidate_insights_cache()
    hm = get_heatmap_365(summary_tracker.db)
    records = get_records_and_comparisons(summary_tracker.db, heatmap_cells=hm, force_recalc=True)
    return jsonify({'success': True, 'records': records})


@analytics_bp.route('/api/logs/day/download')
def api_logs_by_day_download():
    if g.get('role') != 'admin':
        return "Только для Admin", 403
    date_str, start_ts, end_ts = _parse_day_bounds(request.args.get('date', ''))
    rows = summary_tracker.db.get_snapshots_by_day_all(start_ts, end_ts)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['Время снимка', 'Всего отдано (байт)', 'Всего отдано', 'Общий размер (байт)', 'Раздач'])
    for r in rows:
        writer.writerow([sanitize_csv_cell(r.get('datetime', '')), r.get('total_uploaded', 0), sanitize_csv_cell(format_file_size(r.get('total_uploaded', 0))), r.get('total_size', 0), r.get('count', 0)])
    return Response(output.getvalue().encode('utf-8-sig'), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename=snapshots_{date_str}.csv"})
```

#### `web/routes/insights_bp.py`
```python
# web/routes/insights_bp.py
from flask import Blueprint, request, jsonify, g
from utils.config import cfg
from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.torrent_parser import get_global_torrent_summaries
from core.summary_tracker import summary_tracker
from core.private_vault import get_hidden_hashes
from core.analytics_insights import (
    fetch_torrent_peers_safe, get_peer_clients_breakdown,
    get_tracker_analytics, get_heatmap_365,
    get_records_and_comparisons, detect_isp_throttling,
    get_cached_insights, set_cached_insights, invalidate_insights_cache
)
from core.app_state_db import app_state_db
from web.security import HASH_RE

insights_bp = Blueprint('insights_bp', __name__)


@insights_bp.route('/api/torrents/peers')
def api_torrents_peers():
    t_hash = str(request.args.get('hash', '')).strip()
    if not HASH_RE.fullmatch(t_hash):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    ip, port = detect_qbittorrent_port(cfg.config)
    if g.get('role') != 'admin' and port:
        live = get_live_torrent_info(ip, port)
        if t_hash.lower() in get_hidden_hashes(live):
            return jsonify({'success': False, 'error': 'Доступ запрещён'}), 403
    return jsonify({'success': True, 'peers': fetch_torrent_peers_safe(ip, port, t_hash)})


@insights_bp.route('/api/torrents/chart')
def api_torrents_chart():
    t_hash = str(request.args.get('hash', '')).strip()
    period = str(request.args.get('period', '24h')).strip()
    if period not in ('24h', '7d', '30d'):
        period = '24h'
    if not HASH_RE.fullmatch(t_hash):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    if g.get('role') != 'admin':
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
        if t_hash.lower() in get_hidden_hashes(live):
            return jsonify({'success': False, 'error': 'Доступ запрещён'}), 403
    return jsonify({'success': True, 'period': period, 'points': summary_tracker.get_torrent_chart_series(t_hash, period=period)})


@insights_bp.route('/api/analytics/recalculate_records', methods=['POST'])
def api_recalculate_records():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    invalidate_insights_cache()
    heatmap = get_heatmap_365(summary_tracker.db)
    records = get_records_and_comparisons(summary_tracker.db, heatmap_cells=heatmap, force_recalc=True)
    return jsonify({'success': True, 'records': records})


@insights_bp.route('/api/analytics/ignore_peak', methods=['POST'])
def api_ignore_peak_record():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    try:
        snap_id = int(data.get('snapshot_id'))
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректный ID снимка'}), 400
    ok = summary_tracker.db.set_snapshot_ignored(snap_id, ignored=True)
    if not ok:
        return jsonify({'success': False, 'error': 'Снимок не найден'}), 404
    app_state_db.add_audit_event('system', 'Удалена аномалия пика', f'snapshot_id={snap_id}', actor='admin')
    invalidate_insights_cache()
    heatmap = get_heatmap_365(summary_tracker.db)
    records = get_records_and_comparisons(summary_tracker.db, heatmap_cells=heatmap, force_recalc=True)
    return jsonify({'success': True, 'records': records})


@insights_bp.route('/api/analytics/insights')
def api_analytics_insights():
    tracker_period = str(request.args.get('tracker_period', '7d')).strip()
    force_clients = request.args.get('force_clients', '0') == '1'
    role = g.get('role') or 'viewer'
    cache_key = (role, tracker_period)

    if not force_clients:
        cached = get_cached_insights(cache_key)
        if cached is not None:
            return jsonify(cached)

    ip, port = detect_qbittorrent_port(cfg.config)
    live = get_live_torrent_info(ip, port) if port else {}
    summaries = get_global_torrent_summaries()

    allowed_hashes = None
    if role != 'admin':
        hidden = get_hidden_hashes(live)
        if hidden:
            allowed_hashes = [
                (s.get('hash_id') or s.get('hash') or '').lower()
                for s in summaries
                if (s.get('hash_id') or s.get('hash') or '').lower() not in hidden
            ]

    heatmap = get_heatmap_365(summary_tracker.db)
    records = get_records_and_comparisons(summary_tracker.db, heatmap_cells=heatmap)
    clients = get_peer_clients_breakdown(ip, port, live, force=force_clients)
    trackers = get_tracker_analytics(summary_tracker.db, summaries, live=live, period=tracker_period, allowed_hashes=allowed_hashes)
    throttle = detect_isp_throttling(summary_tracker.db, ip, port)

    payload = {'heatmap': heatmap, 'records': records, 'clients': clients, 'trackers': trackers, 'throttle': throttle}
    set_cached_insights(cache_key, payload)
    return jsonify(payload)
```

#### `web/routes/deep_analytics_bp.py`
```python
# web/routes/deep_analytics_bp.py
from flask import Blueprint, request, jsonify, render_template, Response, g
from utils.config import cfg
from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.torrent_parser import get_global_torrent_summaries
from core.summary_tracker import summary_tracker
from core.private_vault import get_hidden_hashes
from core.app_state_db import app_state_db
from core.deep_analytics import get_rhythm_7x24, get_day_hourly_breakdown, get_storage_runway, compare_periods_ab, get_monthly_quota_status
from core.swarm_analytics import get_tracker_survivability, get_protocol_efficiency, get_qb_slot_recommendations, find_normalized_title_groups
from core.wrapped_service import build_wrapped_summary, export_full_inventory

deep_analytics_bp = Blueprint('deep_analytics_bp', __name__)


def _live_and_hidden():
    ip, port = detect_qbittorrent_port(cfg.config)
    live = get_live_torrent_info(ip, port) if port else {}
    return ip, port, live, get_hidden_hashes(live)


@deep_analytics_bp.route('/kiosk')
def kiosk_view():
    """#35 Read-Only режим Киоск / Второй монитор."""
    return render_template('kiosk.html')


@deep_analytics_bp.route('/api/analytics/rhythm')
def api_rhythm():
    return jsonify(get_rhythm_7x24(summary_tracker.db))


@deep_analytics_bp.route('/api/analytics/day_hourly')
def api_day_hourly():
    return jsonify(get_day_hourly_breakdown(summary_tracker.db, request.args.get('date', '')))


@deep_analytics_bp.route('/api/analytics/runway')
def api_runway():
    _, _, live, _ = _live_and_hidden()
    return jsonify(get_storage_runway(live, get_global_torrent_summaries()))


@deep_analytics_bp.route('/api/analytics/ab_compare', methods=['POST'])
def api_ab_compare():
    d = request.get_json(silent=True) or {}
    return jsonify(compare_periods_ab(
        summary_tracker.db,
        d.get('start_a', ''), d.get('end_a', ''),
        d.get('start_b', ''), d.get('end_b', ''),
        same_n_days=bool(d.get('same_n_days', True))
    ))


@deep_analytics_bp.route('/api/analytics/quota', methods=['GET', 'POST'])
def api_quota():
    if request.method == 'POST':
        if g.get('role') != 'admin':
            return jsonify({'error': 'Только для Admin'}), 403
        d = request.get_json(silent=True) or {}
        try:
            if 'quota_tib' in d:
                cfg.set('Monthly_Quota_TiB', str(max(0.0, float(d['quota_tib'] or 0))))
            if 'reserve_gib' in d:
                cfg.set('Disk_Reserve_GiB', str(max(0, int(d['reserve_gib'] or 0))))
        except (ValueError, TypeError):
            return jsonify({'error': 'Некорректные числовые значения'}), 400
        cfg.save()
    return jsonify(get_monthly_quota_status(summary_tracker.db))


@deep_analytics_bp.route('/api/analytics/swarm')
def api_swarm():
    ip, port, live, hidden = _live_and_hidden()
    role = g.get('role') or 'viewer'
    hid = hidden if role != 'admin' else set()
    summaries = get_global_torrent_summaries()
    return jsonify({
        'survivability': get_tracker_survivability(summaries, live, hidden_hashes=hid),
        'protocols': get_protocol_efficiency(ip, port, live, hidden_hashes=hid),
        'slot_recs': get_qb_slot_recommendations(ip, port, live, cfg.getint('Max_Channel_Mbps', 1000))
    })


@deep_analytics_bp.route('/api/analytics/title_groups')
def api_title_groups():
    _, _, live, hidden = _live_and_hidden()
    hid = hidden if g.get('role') != 'admin' else set()
    summaries = get_global_torrent_summaries()
    return jsonify({'groups': find_normalized_title_groups(summaries, hidden_hashes=hid)})


@deep_analytics_bp.route('/api/analytics/wrapped')
def api_wrapped():
    period = 'year' if request.args.get('period') == 'year' else 'month'
    _, _, live, hidden = _live_and_hidden()
    hid = hidden if g.get('role') != 'admin' else set()
    return jsonify(build_wrapped_summary(summary_tracker.db, get_global_torrent_summaries(), live, period=period, hidden_hashes=hid))


@deep_analytics_bp.route('/api/inventory/export')
def api_inventory_export():
    fmt = request.args.get('fmt', 'json')
    if fmt not in ('json', 'csv', 'md'):
        fmt = 'json'
    include_vault = (g.get('role') == 'admin' and request.args.get('include_vault') == '1')
    _, _, live, hidden = _live_and_hidden()
    hid = set() if include_vault else hidden

    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            try:
                lineage_map = {r['torrent_hash']: r['torrent_uid'] for r in conn.execute("SELECT torrent_hash, torrent_uid FROM torrent_lineage").fetchall()}
            except Exception:
                lineage_map = {}
            try:
                notes_map = {r['uid']: r['note'] for r in conn.execute("SELECT uid, note FROM torrent_notes").fetchall()}
            except Exception:
                notes_map = {}

    data_bytes, mime, fname = export_full_inventory(get_global_torrent_summaries(), live, lineage_map, notes_map, fmt=fmt, hidden_hashes=hid)
    return Response(data_bytes, mimetype=mime, headers={'Content-Disposition': f'attachment; filename={fname}'})
```

#### `web/routes/tuner_bp.py`
```python
# web/routes/tuner_bp.py
import datetime
from flask import Blueprint, request, jsonify, g
from utils.config import cfg
from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.disk_monitor import list_active_disks
from core.tuner_presets import POPULAR_APPS_CATALOG, APP_FRIENDLY_NAMES
from core.tuner_db import (
    update_tuner_state, list_tuner_profiles, get_tuner_profiles_map,
    save_tuner_profile, delete_tuner_profile, reset_builtin_presets,
    list_switch_rules, save_switch_rule, delete_switch_rule, move_switch_rule,
    get_tuner_history
)
from core.tuner_telemetry import list_running_processes_smart
from core.tuner_engine import tuner_engine

tuner_bp = Blueprint('tuner_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


@tuner_bp.route('/api/tuner/state')
def api_tuner_state():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    snap = tuner_engine.get_live_snapshot()
    hist = get_tuner_history(limit=30)
    for h in hist:
        h['time'] = datetime.datetime.fromtimestamp(h['ts']).strftime('%H:%M:%S')
    snap['history'] = hist
    snap['profiles'] = list_tuner_profiles()
    ip, port = detect_qbittorrent_port(cfg.config)
    live = get_live_torrent_info(ip, port) if port else {}
    snap['available_disks'] = list_active_disks(live)
    return jsonify(snap)


@tuner_bp.route('/api/tuner/mode', methods=['POST'])
def api_tuner_mode():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    ok, msg = tuner_engine.set_mode(
        str(d.get('mode', 'off')).strip(),
        auto_switch=d.get('auto_switch'),
        is_manual=bool(d.get('is_manual', True)),
        override_policy=d.get('override_policy'),
        clear_override=bool(d.get('clear_override', False))
    )
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@tuner_bp.route('/api/tuner/settings', methods=['POST'])
def api_tuner_settings():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    upd = {}
    if 'poll_interval_sec' in d:
        try:
            upd['poll_interval_sec'] = max(2, min(30, int(d.get('poll_interval_sec') or 3)))
        except (ValueError, TypeError):
            return jsonify({'success': False, 'error': 'Некорректный poll_interval_sec'}), 400
    if 'default_profile_id' in d and str(d['default_profile_id']) in get_tuner_profiles_map():
        upd['default_profile_id'] = str(d['default_profile_id'])
    if d.get('override_policy') in ('2h', 'until_window', 'until_rule'):
        upd['manual_override_policy'] = d['override_policy']
    update_tuner_state(**upd)
    return jsonify({'success': True})


@tuner_bp.route('/api/tuner/restore_baseline', methods=['POST'])
def api_tuner_restore_baseline():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, msg = tuner_engine.restore_baseline('Ручной возврат исходных настроек qB')
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@tuner_bp.route('/api/tuner/profiles', methods=['GET', 'POST'])
def api_tuner_profiles():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    if request.method == 'GET':
        return jsonify({'profiles': list_tuner_profiles()})
    d = request.get_json(silent=True) or {}
    if d.get('reset_builtins'):
        return jsonify({'success': True, 'profiles': reset_builtin_presets()})
    if d.get('delete_id'):
        ok, msg = delete_tuner_profile(str(d['delete_id']))
        return jsonify({'success': ok, 'message': msg, 'profiles': list_tuner_profiles()}), (200 if ok else 400)
    if d.get('clone_from'):
        src = get_tuner_profiles_map().get(str(d['clone_from']))
        if not src:
            return jsonify({'success': False, 'error': 'Исходный профиль не найден'}), 404
        saved = save_tuner_profile('', d.get('name') or f"{src['name']} (копия)", d.get('icon') or src['icon'], src['config'], is_new=True)
        return jsonify({'success': True, 'profile': saved, 'profiles': list_tuner_profiles()})

    saved = save_tuner_profile(
        d.get('id', ''), d.get('name', 'Профиль'), d.get('icon', '⚙️'),
        d.get('config') or {}, is_new=bool(d.get('is_new', False))
    )
    return jsonify({'success': bool(saved), 'profile': saved, 'profiles': list_tuner_profiles()})


@tuner_bp.route('/api/tuner/rules', methods=['GET', 'POST'])
def api_tuner_rules():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    if request.method == 'GET':
        return jsonify({'rules': list_switch_rules()})
    d = request.get_json(silent=True) or {}
    try:
        if d.get('delete_id'):
            delete_switch_rule(int(d['delete_id']))
            return jsonify({'success': True, 'rules': list_switch_rules()})
        if d.get('move_id') and d.get('direction') in ('up', 'down'):
            move_switch_rule(int(d['move_id']), d['direction'])
            return jsonify({'success': True, 'rules': list_switch_rules()})
        rid = save_switch_rule(
            d.get('id'), d.get('name', 'Правило'),
            d.get('enabled', True), d.get('target_profile_id', 'comfort'),
            d.get('config') or {}
        )
        return jsonify({'success': True, 'id': rid, 'rules': list_switch_rules()})
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректные параметры правила'}), 400


@tuner_bp.route('/api/tuner/processes')
def api_tuner_processes():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    inc_sys = request.args.get('system', '0') == '1'
    return jsonify({'processes': list_running_processes_smart(include_system=inc_sys)})


@tuner_bp.route('/api/tuner/catalog')
def api_tuner_catalog():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify({'catalog': POPULAR_APPS_CATALOG, 'friendly_map': APP_FRIENDLY_NAMES})
```

#### `web/routes/timers_bp.py`
```python
# web/routes/timers_bp.py
from flask import Blueprint, request, jsonify, g
from utils.config import cfg
from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.private_vault import get_hidden_hashes
from core.smart_timers import (
    get_freeze_status, freeze_active_torrents, unfreeze_torrents,
    get_snooze_status, start_snooze, cancel_snooze,
    list_expirations, set_expiration, remove_expiration, _INACTIVE_STATES
)
from core.smart_tagging import (
    list_tagging_rules, add_tagging_rule, toggle_tagging_rule, delete_tagging_rule
)
from core.torrent_targets import list_targets, set_target, delete_target
from core.dnd_digest import get_dnd_settings, get_digest_settings
from core.app_state_db import app_state_db
from web.security import HASH_RE

timers_bp = Blueprint('timers_bp', __name__)


def _actor():
    p = g.get('profile')
    return (p.get('login') or p.get('name') or 'admin') if p else 'admin'


@timers_bp.route('/api/freeze/status')
def api_freeze_status():
    if g.get('role') != 'admin':
        return jsonify({'frozen': False, 'count': 0, 'active_count': 0}), 403
    st = get_freeze_status()
    active_cnt = 0
    if not st.get('frozen'):
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
        active_cnt = sum(1 for info in live.values() if str(info.get('state', '')).lower() not in _INACTIVE_STATES)
    st['active_count'] = active_cnt
    return jsonify(st)


@timers_bp.route('/api/freeze/toggle', methods=['POST'])
def api_freeze_toggle():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    st = get_freeze_status()
    if st.get('frozen'):
        ok, msg, cnt = unfreeze_torrents(actor=_actor())
        return jsonify({'success': ok, 'frozen': False, 'count': cnt, 'message': msg})
    ok, msg, cnt = freeze_active_torrents(actor=_actor())
    return jsonify({'success': ok, 'frozen': ok, 'count': cnt, 'message': msg}), (200 if ok else 400)


@timers_bp.route('/api/snooze/status')
def api_snooze_status():
    if g.get('role') != 'admin':
        return jsonify({'active': False}), 403
    return jsonify(get_snooze_status())


@timers_bp.route('/api/snooze/start', methods=['POST'])
def api_snooze_start():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    try:
        mins = int(data.get('minutes') or 30)
        if not (1 <= mins <= 1440):
            raise ValueError
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Укажите от 1 до 1440 минут'}), 400
    mode = str(data.get('mode', 'pause')).strip()
    ok, msg = start_snooze(mins, mode=mode, actor=_actor())
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@timers_bp.route('/api/snooze/cancel', methods=['POST'])
def api_snooze_cancel():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, msg = cancel_snooze(actor=_actor(), auto_triggered=False)
    return jsonify({'success': ok, 'message': msg})


@timers_bp.route('/api/expirations')
def api_expirations_list():
    if g.get('role') != 'admin':
        return jsonify({'items': []}), 403
    return jsonify({'items': list_expirations()})


@timers_bp.route('/api/expirations/set', methods=['POST'])
def api_expirations_set():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    h = str(data.get('hash', '')).strip()
    if not HASH_RE.fullmatch(h):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    try:
        hours = float(data.get('hours') or 0)
        target_bytes = int(data.get('target_uploaded_bytes') or 0)
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректные числовые значения'}), 400
    delete_files = bool(data.get('delete_files', False))
    ok, msg = set_expiration(h, hours=hours, target_up_bytes=target_bytes, delete_files=delete_files, actor=_actor())
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@timers_bp.route('/api/expirations/delete', methods=['POST'])
def api_expirations_delete():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    h = str((request.get_json(silent=True) or {}).get('hash', '')).strip()
    if not HASH_RE.fullmatch(h):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    return jsonify({'success': remove_expiration(h)})


@timers_bp.route('/api/targets')
def api_targets_list():
    targets = list_targets()
    if g.get('role') != 'admin':
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
        hidden = get_hidden_hashes(live)
        if hidden:
            targets = {k: v for k, v in targets.items() if k.lower() not in hidden}
    return jsonify({'targets': targets})


@timers_bp.route('/api/targets/set', methods=['POST'])
def api_targets_set():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    h = str(data.get('hash', '')).strip()
    if not HASH_RE.fullmatch(h):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    try:
        tr = float(data.get('target_ratio') or 0)
        tb = int(data.get('target_bytes') or 0)
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректные числовые значения'}), 400
    ok, msg = set_target(h, target_ratio=tr, target_bytes=tb, actor=_actor())
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@timers_bp.route('/api/targets/delete', methods=['POST'])
def api_targets_delete():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    h = str((request.get_json(silent=True) or {}).get('hash', '')).strip()
    if not HASH_RE.fullmatch(h):
        return jsonify({'success': False, 'error': 'Некорректный хэш'}), 400
    return jsonify({'success': delete_target(h)})


@timers_bp.route('/api/tagging/rules')
def api_tagging_list():
    if g.get('role') != 'admin':
        return jsonify({'rules': []}), 403
    return jsonify({'rules': list_tagging_rules()})


@timers_bp.route('/api/tagging/rules/add', methods=['POST'])
def api_tagging_add():
    if g.get('role') != 'admin':
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    rid = add_tagging_rule(
        data.get('name', ''), data.get('match_field', 'tracker'),
        data.get('pattern', ''), data.get('target_tag', '')
    )
    if not rid:
        return jsonify({'success': False, 'error': 'Укажите паттерн и целевой тег'}), 400
    return jsonify({'success': True, 'id': rid})


@timers_bp.route('/api/tagging/rules/toggle', methods=['POST'])
def api_tagging_toggle():
    if g.get('role') != 'admin':
        return jsonify({'success': False}), 403
    rid = (request.get_json(silent=True) or {}).get('id')
    try:
        rid_i = int(rid)
    except (ValueError, TypeError):
        return jsonify({'success': False}), 400
    return jsonify({'success': bool(rid_i and toggle_tagging_rule(rid_i))})


@timers_bp.route('/api/tagging/rules/delete', methods=['POST'])
def api_tagging_delete():
    if g.get('role') != 'admin':
        return jsonify({'success': False}), 403
    rid = (request.get_json(silent=True) or {}).get('id')
    try:
        rid_i = int(rid)
    except (ValueError, TypeError):
        return jsonify({'success': False}), 400
    return jsonify({'success': bool(rid_i and delete_tagging_rule(rid_i))})


@timers_bp.route('/api/notifications/schedule', methods=['GET', 'POST'])
def api_notifications_schedule():
    if g.get('role') != 'admin':
        return jsonify({'error': 'Только для Admin'}), 403
    if request.method == 'GET':
        return jsonify({'dnd': get_dnd_settings(), 'digest': get_digest_settings()})

    data = request.get_json(silent=True) or {}
    dnd, dig = data.get('dnd') or {}, data.get('digest') or {}

    try:
        dig_hour = max(0, min(23, int(dig.get('hour', 21) or 21)))
        dig_wd = max(0, min(6, int(dig.get('weekday', 6) or 6)))
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректное расписание дайджеста'}), 400

    cfg.set('DND_Enabled', str(bool(dnd.get('enabled', False))))
    cfg.set('DND_Start', str(dnd.get('start', '23:00'))[:5] or '23:00')
    cfg.set('DND_End', str(dnd.get('end', '08:00'))[:5] or '08:00')
    days = dnd.get('days') if isinstance(dnd.get('days'), list) else [0, 1, 2, 3, 4, 5, 6]
    cfg.set('DND_Days', ','.join(str(int(d)) for d in days if str(d).isdigit() and 0 <= int(d) <= 6))

    d_mode = str(dig.get('mode', 'off'))
    if d_mode not in ('off', 'daily', 'weekly'):
        d_mode = 'off'
    cfg.set('Digest_Mode', d_mode)
    cfg.set('Digest_Hour', str(dig_hour))
    cfg.set('Digest_Weekday', str(dig_wd))
    cfg.save()

    app_state_db.add_audit_event('automation', 'Расписание DND/Дайджеста', f'dnd={dnd.get("enabled")}, digest={d_mode}', actor=_actor())
    return jsonify({'success': True, 'message': 'Расписание DND и дайджеста сохранено!'})
```

#### `web/routes/safety_bp.py`
```python
# web/routes/safety_bp.py
from flask import Blueprint, request, jsonify, g
from utils.config import cfg
from core.soft_trash import list_trash_items, restore_trash_item, purge_trash_item, cleanup_expired_trash
from core.config_vault import create_config_backup, list_config_backups, diff_config_backups, restore_config_backup, detect_qb_config_dir
from core.env_doctor import run_environment_doctor, generate_github_issue_report, probe_onboarding_defaults
from core.app_state_db import app_state_db

safety_bp = Blueprint('safety_bp', __name__)


def _require_admin():
    return g.get('role') != 'admin'


@safety_bp.route('/api/trash')
def api_trash_list():
    if _require_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    cleanup_expired_trash()
    return jsonify({'items': list_trash_items(), 'ttl_days': cfg.getint('Trash_TTL_Days', 7)})


@safety_bp.route('/api/trash/restore', methods=['POST'])
def api_trash_restore():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    item_id = str((request.get_json(silent=True) or {}).get('id', '')).strip()
    ok, msg = restore_trash_item(item_id)
    if ok:
        app_state_db.add_audit_event('system', 'Восстановление из корзины', msg, actor='admin')
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@safety_bp.route('/api/trash/purge', methods=['POST'])
def api_trash_purge():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    item_id = str((request.get_json(silent=True) or {}).get('id', '')).strip()
    ok, msg = purge_trash_item(item_id)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@safety_bp.route('/api/qb_vault')
def api_qb_vault_list():
    if _require_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify({'backups': list_config_backups(), 'config_dir': detect_qb_config_dir()})


@safety_bp.route('/api/qb_vault/set_dir', methods=['POST'])
def api_qb_vault_set_dir():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    path = str((request.get_json(silent=True) or {}).get('config_dir', '')).strip()
    cfg.set('QB_Config_Dir', path)
    cfg.save()
    return jsonify({'success': True, 'config_dir': detect_qb_config_dir()})


@safety_bp.route('/api/qb_vault/backup', methods=['POST'])
def api_qb_vault_backup():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, res = create_config_backup(reason='manual')
    if ok:
        app_state_db.add_audit_event('system', 'Бэкап конфига qB', res.get('name', ''), actor='admin')
        return jsonify({'success': True, **res})
    return jsonify({'success': False, 'error': res}), 400


@safety_bp.route('/api/qb_vault/diff', methods=['POST'])
def api_qb_vault_diff():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    ok, out = diff_config_backups(d.get('snap_a', ''), d.get('snap_b', ''), d.get('filename', ''))
    return jsonify({'success': ok, 'diff': out if ok else '', 'error': None if ok else out}), (200 if ok else 400)


@safety_bp.route('/api/qb_vault/restore', methods=['POST'])
def api_qb_vault_restore():
    if _require_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    name = str((request.get_json(silent=True) or {}).get('name', '')).strip()
    ok, msg = restore_config_backup(name)
    if ok:
        app_state_db.add_audit_event('system', 'Восстановление конфига qB', name, actor='admin')
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@safety_bp.route('/api/doctor/check')
def api_doctor_check():
    if _require_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    diag = run_environment_doctor()
    return jsonify({'diag': diag, 'report_md': generate_github_issue_report(diag)})


@safety_bp.route('/api/onboarding/status')
def api_onboarding_status():
    if _require_admin():
        return jsonify({'completed': True})
    return jsonify(probe_onboarding_defaults())


@safety_bp.route('/api/onboarding/complete', methods=['POST'])
def api_onboarding_complete():
    if _require_admin():
        return jsonify({'success': False}), 403
    d = request.get_json(silent=True) or {}
    if not d.get('skipped'):
        if d.get('qb_ip') is not None:
            cfg.set('WebUI_Address', str(d.get('qb_ip')).strip())
        if d.get('qb_port') is not None:
            cfg.set('WebUI_Port', str(d.get('qb_port')).strip())
        if d.get('qb_user'):
            cfg.set('WebUI_User', str(d.get('qb_user')).strip())
        if d.get('qb_password'):
            cfg.set('WebUI_Password', str(d.get('qb_password')))
        if d.get('max_channel_mbps') is not None:
            try:
                mbps = max(10, min(100000, int(d.get('max_channel_mbps'))))
            except (ValueError, TypeError):
                return jsonify({'success': False, 'error': 'Некорректное значение Max_Channel_Mbps'}), 400
            cfg.set('Max_Channel_Mbps', str(mbps))
        if d.get('monitored_disk') is not None:
            cfg.set('Monitored_Disk_Path', str(d.get('monitored_disk')).strip())
    cfg.set('Onboarding_Completed', 'True')
    cfg.save()
    return jsonify({'success': True})
```

---

### Правки для Android-компаньона `tbr-widget`
*(Заголовки без бэктиков — чтобы `apply_patch.py` внутри `tbr PRO` их проигнорировал; переносишь в соседний репо `tbr-widget`.)*

app/src/main/java/com/tbrpro/widget/WidgetChartRenderer.kt
```kotlin
package com.tbrpro.widget

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import java.util.Locale
import kotlin.math.log10

object WidgetChartRenderer {
    private val BG_COLOR = Color.rgb(26, 26, 32)
    private val GRID_COLOR = Color.rgb(44, 44, 54)
    private val TEXT_MUTED = Color.rgb(149, 165, 166)
    private val TEXT_MAIN = Color.rgb(235, 238, 242)

    private fun newBitmap(w: Int, h: Int): Bitmap {
        val safeW = w.coerceIn(300, 960)
        val safeH = h.coerceIn(120, 460)
        return Bitmap.createBitmap(safeW, safeH, Bitmap.Config.RGB_565).also {
            Canvas(it).drawColor(BG_COLOR)
        }
    }

    private fun drawHeaderAndNoData(canvas: Canvas, title: String, w: Int, h: Int, empty: Boolean) {
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = TEXT_MUTED
            textSize = (h * 0.105f).coerceIn(18f, 28f)
        }
        canvas.drawText(title, 20f, p.textSize + 8f, p)
        if (empty) {
            p.textAlign = Paint.Align.CENTER
            canvas.drawText("Нет данных", w / 2f, h / 2f + p.textSize / 2f, p)
        }
    }

    private fun drawGrid(canvas: Canvas, left: Float, top: Float, right: Float, bottom: Float) {
        val gridP = Paint().apply { color = GRID_COLOR; strokeWidth = 1.8f }
        for (i in 0..3) {
            val y = top + (bottom - top) * (i / 3f)
            canvas.drawLine(left, y, right, y, gridP)
        }
    }

    fun renderSpeed(points: List<SpeedPt>, w: Int, h: Int): Bitmap {
        val bmp = newBitmap(w, h)
        val canvas = Canvas(bmp)
        if (points.size < 2) {
            drawHeaderAndNoData(canvas, "⚡ Скорость (24ч)", bmp.width, bmp.height, true)
            return bmp
        }

        val maxVal = points.maxOfOrNull { it.speedMbs } ?: 0f
        val safeMax = if (maxVal > 0f) maxVal else 1f
        val title = String.format(Locale.US, "⚡ Скорость (пик: %.2f MiB/s)", maxVal)
        drawHeaderAndNoData(canvas, title, bmp.width, bmp.height, false)

        val padL = 20f; val padR = 20f
        val padT = (bmp.height * 0.22f).coerceAtLeast(36f)
        val padB = (bmp.height * 0.14f).coerceIn(26f, 38f)
        val plotW = (bmp.width - padL - padR).coerceAtLeast(10f)
        val plotH = (bmp.height - padT - padB).coerceAtLeast(10f)
        drawGrid(canvas, padL, padT, bmp.width - padR, padT + plotH)

        val linePath = Path()
        val fillPath = Path()
        val n = points.size - 1
        points.forEachIndexed { idx, pt ->
            val x = padL + (idx.toFloat() / n.toFloat()) * plotW
            val y = if (maxVal > 0f) {
                padT + plotH - ((pt.speedMbs.coerceAtLeast(0f) / safeMax) * plotH)
            } else {
                padT + plotH
            }
            if (idx == 0) {
                linePath.moveTo(x, y)
                fillPath.moveTo(x, padT + plotH)
                fillPath.lineTo(x, y)
            } else {
                linePath.lineTo(x, y)
                fillPath.lineTo(x, y)
            }
            if (idx == n) fillPath.lineTo(x, padT + plotH)
        }
        fillPath.close()

        if (maxVal > 0f) {
            canvas.drawPath(fillPath, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.argb(65, 52, 152, 219)
                style = Paint.Style.FILL
            })
        }
        canvas.drawPath(linePath, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.rgb(52, 152, 219)
            strokeWidth = (bmp.height * 0.016f).coerceIn(3f, 5f)
            style = Paint.Style.STROKE
            strokeJoin = Paint.Join.ROUND
        })

        val lblSize = (bmp.height * 0.085f).coerceIn(15f, 22f)
        val lblP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = TEXT_MUTED; textSize = lblSize }
        canvas.drawText(points.first().label, padL, bmp.height - 8f, lblP)
        lblP.textAlign = Paint.Align.RIGHT
        canvas.drawText(points.last().label, bmp.width - padR, bmp.height - 8f, lblP)
        return bmp
    }

    fun renderDaily(bars: List<BarPt>, w: Int, h: Int): Bitmap {
        val bmp = newBitmap(w, h)
        val canvas = Canvas(bmp)
        if (bars.isEmpty()) {
            drawHeaderAndNoData(canvas, "📅 По дням (GiB)", bmp.width, bmp.height, true)
            return bmp
        }

        val maxVal = bars.maxOfOrNull { it.gb } ?: 0f
        val safeMax = if (maxVal > 0f) maxVal else 1f
        val title = String.format(Locale.US, "📅 По дням (макс: %.1f GiB)", maxVal)
        drawHeaderAndNoData(canvas, title, bmp.width, bmp.height, false)

        val padL = 20f; val padR = 20f
        val padT = (bmp.height * 0.22f).coerceAtLeast(36f)
        val padB = (bmp.height * 0.14f).coerceIn(26f, 38f)
        val plotW = (bmp.width - padL - padR).coerceAtLeast(10f)
        val plotH = (bmp.height - padT - padB).coerceAtLeast(10f)
        drawGrid(canvas, padL, padT, bmp.width - padR, padT + plotH)

        val barP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(46, 204, 113) }
        val lblSize = (bmp.height * 0.08f).coerceIn(14f, 21f)
        val lblP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = TEXT_MUTED; textSize = lblSize; textAlign = Paint.Align.CENTER }
        val slotW = plotW / bars.size.toFloat()
        val barW = (slotW * 0.62f).coerceAtLeast(10f)

        bars.forEachIndexed { idx, b ->
            val cx = padL + (idx + 0.5f) * slotW
            val bh = if (maxVal > 0f) ((b.gb.coerceAtLeast(0f) / safeMax) * plotH) else 2f
            canvas.drawRoundRect(cx - barW / 2f, padT + plotH - bh, cx + barW / 2f, padT + plotH, 6f, 6f, barP)
            canvas.drawText(b.label, cx, bmp.height - 8f, lblP)
        }
        return bmp
    }

    fun renderTop(bars: List<BarPt>, w: Int, h: Int, period: String = "1d", scale: String = "lin"): Bitmap {
        val bmp = newBitmap(w, h)
        val canvas = Canvas(bmp)
        val isLog = (scale == "log10")
        val mapped = bars.map { b ->
            val safe = b.gb.coerceAtLeast(0f)
            if (isLog) log10(1f + safe) else safe
        }
        val maxPlot = mapped.maxOrNull() ?: 0f
        if (bars.isEmpty() || maxPlot <= 0f) {
            drawHeaderAndNoData(canvas, "🏆 Топ раздач", bmp.width, bmp.height, true)
            return bmp
        }

        val perLbl = when (period) { "7d" -> "7д"; "30d" -> "30д"; "all" -> "Всё"; else -> "1д" }
        val scLbl = if (isLog) "Log10" else "Lin"
        drawHeaderAndNoData(canvas, "🏆 Топ-${bars.size} ($perLbl • $scLbl, GiB)", bmp.width, bmp.height, false)

        val padL = 18f; val padR = 18f
        val padT = (bmp.height * 0.20f).coerceAtLeast(34f); val padB = 10f
        val nameColW = bmp.width * 0.45f
        val valColW = (bmp.width * 0.13f).coerceIn(66f, 96f)
        val barMaxW = (bmp.width - padL - padR - nameColW - valColW - 14f).coerceAtLeast(20f)
        val rowH = ((bmp.height - padT - padB) / bars.size.toFloat()).coerceAtLeast(18f)

        val txtP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = TEXT_MAIN; textSize = (rowH * 0.54f).coerceIn(15f, 24f) }
        val valP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = TEXT_MUTED; textSize = txtP.textSize * 0.9f; textAlign = Paint.Align.RIGHT }
        val barP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(230, 126, 34) }

        bars.forEachIndexed { idx, item ->
            val cy = padT + idx * rowH + rowH * 0.5f
            canvas.drawText(fitText(item.label, txtP, nameColW), padL, cy + txtP.textSize * 0.35f, txtP)

            val barLeft = padL + nameColW + 8f
            val ratio = (mapped[idx] / maxPlot).takeIf { it.isFinite() } ?: 0f
            val bw = (ratio * barMaxW).coerceAtLeast(6f)
            val barHalfH = (rowH * 0.28f).coerceAtLeast(5f)
            canvas.drawRoundRect(barLeft, cy - barHalfH, barLeft + bw, cy + barHalfH, 5f, 5f, barP)

            val valStr = String.format(Locale.US, "%.1fG", item.gb.coerceAtLeast(0f))
            canvas.drawText(valStr, bmp.width - padR, cy + valP.textSize * 0.35f, valP)
        }
        return bmp
    }

    private fun fitText(raw: String, paint: Paint, maxWidth: Float): String {
        if (raw.isEmpty() || maxWidth <= 0f) return ""
        val count = paint.breakText(raw, true, maxWidth, null)
        if (count >= raw.length) return raw
        val safeEnd = (count - 1).coerceIn(0, raw.length)
        return raw.substring(0, safeEnd) + "…"
    }
}
```

app/src/main/java/com/tbrpro/widget/TbrWidgetProvider.kt
```kotlin
package com.tbrpro.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.widget.RemoteViews
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class TbrWidgetProvider : AppWidgetProvider() {

    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        renderFromCache(ctx, null)
        WidgetWorker.runNow(ctx)
    }

    override fun onAppWidgetOptionsChanged(ctx: Context, mgr: AppWidgetManager, id: Int, newOptions: Bundle) {
        super.onAppWidgetOptionsChanged(ctx, mgr, id, newOptions)
        renderFromCache(ctx, null)
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        super.onReceive(ctx, intent)
        when (intent.action) {
            ACTION_REFRESH -> WidgetWorker.runNow(ctx)
            ACTION_TOGGLE_CHART -> {
                val nextMode = when (Prefs.getChartMode(ctx)) {
                    "1" -> "2"
                    "2" -> "3"
                    "3" -> "all"
                    else -> "1"
                }
                Prefs.setChartMode(ctx, nextMode)
                renderFromCache(ctx, null)
            }
        }
    }

    companion object {
        const val ACTION_REFRESH = "com.tbrpro.widget.ACTION_REFRESH"
        const val ACTION_TOGGLE_CHART = "com.tbrpro.widget.ACTION_TOGGLE_CHART"

        fun renderFromCache(ctx: Context, errorMsg: String?) {
            val mgr = AppWidgetManager.getInstance(ctx)
            val ids = mgr.getAppWidgetIds(ComponentName(ctx, TbrWidgetProvider::class.java))
            if (ids.isEmpty()) return

            val density = ctx.resources.displayMetrics.density
            val data = ApiClient.parseWidgetJson(Prefs.loadCachedJson(ctx))
            val mode = Prefs.getChartMode(ctx)
            val nowStr = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
            val modeBadge = when (mode) { "1" -> "1/3"; "2" -> "2/3"; "3" -> "3/3"; else -> "Все" }

            for (widgetId in ids) {
                val views = RemoteViews(ctx.packageName, R.layout.widget_tbr)
                views.setTextViewText(R.id.btn_chart_toggle, modeBadge)

                val opts = mgr.getAppWidgetOptions(widgetId)
                val minWdp = opts.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 250).coerceAtLeast(180)
                val minHdp = opts.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT, 130).coerceAtLeast(100)
                val targetWpx = ((minWdp - 16) * density).toInt().coerceIn(320, 960)
                val chartAreaHpx = ((minHdp - 68) * density).toInt().coerceIn(140, 640)

                if (data != null) {
                    views.setTextViewText(R.id.tv_qb_badge, if (data.qbRunning) "● qB OK" else "● qB OFF")
                    views.setTextColor(R.id.tv_qb_badge, Color.parseColor(if (data.qbRunning) "#2ECC71" else "#E74C3C"))
                    views.setTextViewText(R.id.tv_speed, data.speedFmt)
                    views.setTextViewText(R.id.tv_24h, data.up24hFmt)
                    views.setTextViewText(R.id.tv_disk, data.diskFreeFmt)

                    when (mode) {
                        "1" -> {
                            views.setImageViewBitmap(R.id.iv_chart_1, WidgetChartRenderer.renderSpeed(data.speedSeries, targetWpx, chartAreaHpx))
                            views.setViewVisibility(R.id.iv_chart_1, View.VISIBLE)
                            views.setViewVisibility(R.id.iv_chart_2, View.GONE)
                            views.setViewVisibility(R.id.iv_chart_3, View.GONE)
                        }
                        "2" -> {
                            views.setImageViewBitmap(R.id.iv_chart_1, WidgetChartRenderer.renderDaily(data.dailySeries, targetWpx, chartAreaHpx))
                            views.setViewVisibility(R.id.iv_chart_1, View.VISIBLE)
                            views.setViewVisibility(R.id.iv_chart_2, View.GONE)
                            views.setViewVisibility(R.id.iv_chart_3, View.GONE)
                        }
                        "3" -> {
                            views.setImageViewBitmap(R.id.iv_chart_1, WidgetChartRenderer.renderTop(data.topSeries, targetWpx, chartAreaHpx, data.topPeriod, data.topScale))
                            views.setViewVisibility(R.id.iv_chart_1, View.VISIBLE)
                            views.setViewVisibility(R.id.iv_chart_2, View.GONE)
                            views.setViewVisibility(R.id.iv_chart_3, View.GONE)
                        }
                        else -> {
                            val slotW = targetWpx.coerceAtMost(720)
                            val slotH = (chartAreaHpx / 3).coerceIn(120, 210)
                            views.setImageViewBitmap(R.id.iv_chart_1, WidgetChartRenderer.renderSpeed(data.speedSeries, slotW, slotH))
                            views.setImageViewBitmap(R.id.iv_chart_2, WidgetChartRenderer.renderDaily(data.dailySeries, slotW, slotH))
                            views.setImageViewBitmap(R.id.iv_chart_3, WidgetChartRenderer.renderTop(data.topSeries, slotW, slotH, data.topPeriod, data.topScale))
                            views.setViewVisibility(R.id.iv_chart_1, View.VISIBLE)
                            views.setViewVisibility(R.id.iv_chart_2, View.VISIBLE)
                            views.setViewVisibility(R.id.iv_chart_3, View.VISIBLE)
                        }
                    }
                    val statusTxt = if (!errorMsg.isNullOrBlank()) "⚠️ $errorMsg • $nowStr" else "Раздач: ${data.activeTorrents}/${data.totalTorrents} • $nowStr"
                    views.setTextViewText(R.id.tv_footer, statusTxt)
                } else if (!errorMsg.isNullOrBlank()) {
                    views.setTextViewText(R.id.tv_footer, "⚠️ $errorMsg ($nowStr)")
                }

                val refIntent = Intent(ctx, TbrWidgetProvider::class.java).apply { action = ACTION_REFRESH }
                views.setOnClickPendingIntent(
                    R.id.btn_refresh,
                    PendingIntent.getBroadcast(ctx, 101, refIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
                )

                val toggleIntent = Intent(ctx, TbrWidgetProvider::class.java).apply { action = ACTION_TOGGLE_CHART }
                views.setOnClickPendingIntent(
                    R.id.btn_chart_toggle,
                    PendingIntent.getBroadcast(ctx, 103, toggleIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
                )

                val url = Prefs.getUrl(ctx)
                val isHttp = url.startsWith("http://", ignoreCase = true) || url.startsWith("https://", ignoreCase = true)
                val webIntent = if (isHttp) Intent(Intent.ACTION_VIEW, Uri.parse(url)) else Intent(ctx, MainActivity::class.java)
                views.setOnClickPendingIntent(
                    R.id.btn_open_web,
                    PendingIntent.getActivity(ctx, 104, webIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
                )

                val cfgIntent = Intent(ctx, MainActivity::class.java)
                views.setOnClickPendingIntent(
                    R.id.widget_root,
                    PendingIntent.getActivity(ctx, 102, cfgIntent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
                )

                mgr.updateAppWidget(widgetId, views)
            }
        }
    }
}
```

app/src/main/java/com/tbrpro/widget/ApiClient.kt
```kotlin
package com.tbrpro.widget

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class SpeedPt(val label: String, val speedMbs: Float)
data class BarPt(val label: String, val gb: Float)

data class WidgetData(
    val qbRunning: Boolean,
    val activeTorrents: Int,
    val totalTorrents: Int,
    val speedFmt: String,
    val up24hFmt: String,
    val diskFreeFmt: String,
    val topPeriod: String,
    val topScale: String,
    val speedSeries: List<SpeedPt>,
    val dailySeries: List<BarPt>,
    val topSeries: List<BarPt>
)

object ApiClient {
    fun exchangeLoginPassword(baseUrl: String, login: String, pass: String): Result<String> {
        return try {
            val conn = (URL("$baseUrl/api/auth/exchange").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 8000
                readTimeout = 8000
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
            }
            val body = JSONObject().apply {
                put("login", login)
                put("password", pass)
            }.toString().toByteArray(Charsets.UTF_8)

            conn.outputStream.use { it.write(body) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val respStr = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            conn.disconnect()

            val obj = try { JSONObject(respStr) } catch (_: Exception) { null }
            if (obj != null && obj.optBoolean("success", false)) {
                Result.success(obj.getString("api_token"))
            } else {
                Result.failure(IllegalStateException(obj?.optString("error", "HTTP $code") ?: "HTTP $code"))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    fun fetchWidgetJson(baseUrl: String, token: String): Result<String> {
        return try {
            val conn = (URL("$baseUrl/api/widget").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 8000
                readTimeout = 8000
                if (token.isNotBlank()) setRequestProperty("Authorization", "Bearer $token")
            }
            try {
                val code = conn.responseCode
                if (code !in 200..299) throw IllegalStateException("HTTP $code")
                val text = conn.inputStream.bufferedReader().use { it.readText() }
                JSONObject(text)
                Result.success(text)
            } finally {
                conn.disconnect()
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    fun parseWidgetJson(rawJson: String?): WidgetData? {
        if (rawJson.isNullOrBlank()) return null
        return try {
            val obj = JSONObject(rawJson)
            val charts = obj.optJSONObject("charts")

            val speeds = mutableListOf<SpeedPt>()
            val spArr = charts?.optJSONArray("speed_24h")
            if (spArr != null) {
                for (i in 0 until spArr.length()) {
                    val item = spArr.optJSONObject(i) ?: continue
                    speeds.add(SpeedPt(item.optString("label", ""), item.optDouble("speed_mbs", 0.0).toFloat()))
                }
            }

            val dailies = mutableListOf<BarPt>()
            val dlArr = charts?.optJSONArray("daily_7d")
            if (dlArr != null) {
                for (i in 0 until dlArr.length()) {
                    val item = dlArr.optJSONObject(i) ?: continue
                    dailies.add(BarPt(item.optString("label", ""), item.optDouble("gb", 0.0).toFloat()))
                }
            }

            val tops = mutableListOf<BarPt>()
            val topArr = charts?.optJSONArray("top_5")
            if (topArr != null) {
                for (i in 0 until topArr.length()) {
                    val item = topArr.optJSONObject(i) ?: continue
                    tops.add(BarPt(item.optString("name", ""), item.optDouble("gb", 0.0).toFloat()))
                }
            }

            WidgetData(
                qbRunning = obj.optBoolean("qb_running", false),
                activeTorrents = obj.optInt("active_torrents", 0),
                totalTorrents = obj.optInt("total_torrents", 0),
                speedFmt = obj.optString("current_speed_fmt", "0 B/s"),
                up24hFmt = obj.optString("uploaded_24h_fmt", "0 B"),
                diskFreeFmt = obj.optString("disk_free_fmt", "0 B"),
                topPeriod = charts?.optString("top_period", "1d") ?: "1d",
                topScale = charts?.optString("top_scale", "lin") ?: "lin",
                speedSeries = speeds,
                dailySeries = dailies,
                topSeries = tops
            )
        } catch (_: Exception) {
            null
        }
    }
}
```

---

После наката обоих патчей прогони в корне репо:
```bash
python apply_patch.py --self-test && python v && python tests_smoke.py
```