Вот они, две классические коварные ловушки, из-за которых он перестал реагировать:

1. **Ловушка пустого слепка (`if snapshot_hashes:`):** если ты тестировал речек, когда другие раздачи уже стояли на паузе (или находились на другом диске в режиме `SAME_DISK`), список раздач для глушения был пустым (`[]`). Из-за условия `if snapshot_hashes:` флаг `is_active = 1` **вообще не выставлялся в базе**! Соответственно, когда речек заканчивался, контроллер думал, что режим даже не запускался — и не глушил проверенный торрент.  
   *Фикс:* режим Турбо-Речека выставляется в `is_active = 1` **всегда**, как только обнаружен речек — даже если других активных раздач 0 штук. Проверяемый торрент запоминается в `checked_hashes` и железно глушится на паузу по финишу.
2. **Тест отключал тумблер в рабочей базе (`tests_smoke.py`):** автотест в конце прогона вызывал `save_settings(enabled=0)`, вырубая Турбо-Речек в боевой `app_state.db`.  
   *Фикс:* теперь тест сохраняет исходные настройки пользователя и в блоке `finally` восстанавливает их 1-в-1.
3. **Детект статусов:** проверяем `'check' in state.lower()` (ловит `checkingUP`, `checkingDL`, `checkingResumeData`, `queuedForChecking` в любых версиях qB).

### План
1. `core/turbo_recheck.py` — взводить `is_active = 1` и фиксировать `checked_hashes` независимо от наличия других активных раздач; ловить любые состояния со словом `check`; глушить проверенные торренты по финишу.
2. `tests_smoke.py` — восстанавливать реальные настройки пользователя в `finally` без затирания `enabled`.

---

#### `core/turbo_recheck.py`
```python
# core/turbo_recheck.py
import json
import time
import threading
from utils.helpers import write_log, write_error_log
from core.app_state_db import app_state_db
from core.disk_monitor import _get_mount_key
from core.qb_api import detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info, send_qb_command
from core.lineage_notes_events import push_activity

INACTIVE_STATES = {'pausedup', 'pauseddl', 'stoppedup', 'stoppeddl', 'error', 'missingfiles'}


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
        st = self.get_state()
        if not st.get('is_active') or not st.get('paused_hashes'):
            return

        ip, port = detect_qbittorrent_port()
        if not port or not check_qb_api_alive(ip, port):
            return

        live = get_live_torrent_info(ip, port)
        is_checking_now = any('check' in str(v.get('state', '')).lower() for v in live.values())
        if not is_checking_now:
            hashes = st['paused_hashes']
            if hashes:
                send_qb_command(ip, port, 'start', '|'.join(hashes))
            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute(
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )
            write_log('automation', f"Турбо-речек: Crash Recovery восстановил {len(hashes)} раздач после перезапуска сервера")
            app_state_db.add_audit_event('automation', 'Турбо-речек (Crash Recovery)', f"Возобновлено раздач: {len(hashes)}")

    def emergency_restore(self, actor='admin'):
        with self._lock:
            st = self.get_state()
            hashes = st.get('paused_hashes') or []
            ip, port = detect_qbittorrent_port()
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
        st = self.get_state()
        if not st.get('enabled') and not st.get('is_active'):
            return

        now = time.time()
        checking_torrents = {}
        for raw_h, info in (live or {}).items():
            st_name = str(info.get('state', '')).lower()
            if 'check' in st_name:
                checking_torrents[raw_h.lower()] = (raw_h, info)

        if checking_torrents:
            with self._lock:
                for raw_h, _ in checking_torrents.values():
                    self._observed_checking_hashes.add(raw_h)

                ch_json = json.dumps(list(self._observed_checking_hashes))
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
                    for raw_h, info in (live or {}).items():
                        hl = raw_h.lower()
                        if hl in checking_hashes:
                            continue
                        cur_state = str(info.get('state', '')).lower()
                        if cur_state not in INACTIVE_STATES and 'check' not in cur_state:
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
        else:
            if st.get('is_active'):
                cooldown = max(3, int(st.get('cooldown_sec', 10)))
                last_seen = float(st.get('last_check_seen_at') or 0)
                if (now - last_seen) >= cooldown:
                    with self._lock:
                        all_checked = list(self._observed_checking_hashes | set(st.get('checked_hashes') or []))
                        if st.get('pause_checked_on_finish', 1) and all_checked:
                            send_qb_command(ip, port, 'stop', '|'.join(all_checked))

                        checked_lower = {h.lower() for h in all_checked}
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

---

#### `tests_smoke.py`
```python
<<<<<<< SEARCH
def test_turbo_recheck_logic():
    from core.turbo_recheck import turbo_recheck_ctrl, CHECKING_STATES, ACTIVE_STATES
    st = turbo_recheck_ctrl.get_state()
    assert isinstance(st, dict) and 'is_active' in st and 'cooldown_sec' in st
    assert 'checkingup' in CHECKING_STATES and 'uploading' in ACTIVE_STATES
    turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15, pause_checked_on_finish=1)
    st2 = turbo_recheck_ctrl.get_state()
    assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15 and st2['pause_checked_on_finish'] == 1
    turbo_recheck_ctrl.save_settings(enabled=0, scope_mode='ALL', cooldown_sec=10, pause_checked_on_finish=1)
=======
def test_turbo_recheck_logic():
    from core.turbo_recheck import turbo_recheck_ctrl, INACTIVE_STATES
    prev = turbo_recheck_ctrl.get_state()
    try:
        assert isinstance(prev, dict) and 'is_active' in prev and 'cooldown_sec' in prev
        assert 'pausedup' in INACTIVE_STATES
        turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15, pause_checked_on_finish=1)
        st2 = turbo_recheck_ctrl.get_state()
        assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15 and st2['pause_checked_on_finish'] == 1
    finally:
        turbo_recheck_ctrl.save_settings(
            enabled=prev.get('enabled', 1),
            scope_mode=prev.get('scope_mode', 'ALL'),
            cooldown_sec=prev.get('cooldown_sec', 10),
            pause_checked_on_finish=prev.get('pause_checked_on_finish', 1)
        )
>>>>>>> REPLACE
```

---

Закидывай в **Patcher Studio** (`python apply_patch.py --gui`), жми **«🚀 ПРИМЕНИТЬ ПАТЧ»** и перезапускай `tbr PRO`!  
Убедись, что галочка **«Включить Турбо-Речек»** во вкладке «Автопилот» стоит — теперь он гарантированно активируется при любом речеке, даже если других раздач 0, а проверенный торрент железно отправится в паузу сразу по окончании! 🚀