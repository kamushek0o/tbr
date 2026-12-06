# core/turbo_recheck.py
import json
import time
import threading
from utils.helpers import write_log, write_error_log
from core.app_state_db import app_state_db
from core.disk_monitor import _get_mount_key
from core.qb_api import detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info, send_qb_command
from core.lineage_notes_events import push_activity

CHECKING_STATES = {'checkingup', 'checkingdl', 'checkingresumedata'}
ACTIVE_STATES = {'uploading', 'downloading', 'stalledup', 'stalleddl', 'forcedup', 'forceddl', 'queuedup', 'queueddl'}


class TurboRecheckController:
    def __init__(self):
        self._lock = threading.Lock()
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
                            paused_hashes_json TEXT NOT NULL DEFAULT '[]',
                            target_drive TEXT NOT NULL DEFAULT '',
                            started_at REAL NOT NULL DEFAULT 0,
                            last_check_seen_at REAL NOT NULL DEFAULT 0
                        );
                    """)
                    conn.execute("INSERT OR IGNORE INTO turbo_recheck_state (id) VALUES (1)")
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
                        return d
            except Exception:
                pass
        return {
            'id': 1, 'enabled': 0, 'is_active': 0, 'scope_mode': 'ALL',
            'cooldown_sec': 10, 'paused_hashes': [], 'target_drive': '',
            'started_at': 0, 'last_check_seen_at': 0
        }

    def save_settings(self, enabled=None, scope_mode=None, cooldown_sec=None):
        st = self.get_state()
        en = int(enabled) if enabled is not None else st['enabled']
        mode = 'SAME_DISK' if str(scope_mode).upper() == 'SAME_DISK' else 'ALL'
        cd = max(3, min(300, int(cooldown_sec if cooldown_sec is not None else st['cooldown_sec'])))

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    "UPDATE turbo_recheck_state SET enabled = ?, scope_mode = ?, cooldown_sec = ? WHERE id = 1",
                    (en, mode, cd)
                )
        app_state_db.add_audit_event('automation', 'Настройки Турбо-Речека', f"enabled={bool(en)}, scope={mode}, cd={cd}s", actor='admin')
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
        is_checking_now = any(str(v.get('state', '')).lower() in CHECKING_STATES for v in live.values())
        if not is_checking_now:
            hashes = st['paused_hashes']
            send_qb_command(ip, port, 'start', '|'.join(hashes))
            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute(
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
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
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )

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
            if str(info.get('state', '')).lower() in CHECKING_STATES:
                checking_torrents[raw_h.lower()] = info

        if checking_torrents:
            with self._lock:
                with app_state_db._lock:
                    with app_state_db._get_conn() as conn:
                        conn.execute("UPDATE turbo_recheck_state SET last_check_seen_at = ? WHERE id = 1", (now,))

                if not st.get('is_active'):
                    checking_drives = set()
                    for info in checking_torrents.values():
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
                        if cur_state in ACTIVE_STATES:
                            if scope_mode == 'SAME_DISK':
                                p = info.get('content_path') or info.get('save_path') or ''
                                if _get_mount_key(p) not in checking_drives:
                                    continue
                            snapshot_hashes.append(raw_h)

                    if snapshot_hashes:
                        with app_state_db._lock:
                            with app_state_db._get_conn() as conn:
                                conn.execute(
                                    """UPDATE turbo_recheck_state
                                       SET is_active = 1, paused_hashes_json = ?, target_drive = ?,
                                           started_at = ?, last_check_seen_at = ?
                                       WHERE id = 1""",
                                    (json.dumps(snapshot_hashes), target_drive_lbl, now, now)
                                )
                        send_qb_command(ip, port, 'stop', '|'.join(snapshot_hashes))
                        log_msg = f"Приостановлено {len(snapshot_hashes)} активных раздач для монопольной проверки ({target_drive_lbl})"
                        write_log('automation', f"Турбо-речек: {log_msg}")
                        app_state_db.add_audit_event('automation', 'Турбо-речек активирован', log_msg)
                        push_activity('turbo_recheck', log_msg)
        else:
            if st.get('is_active'):
                cooldown = max(3, int(st.get('cooldown_sec', 10)))
                last_seen = float(st.get('last_check_seen_at') or 0)
                if (now - last_seen) >= cooldown:
                    with self._lock:
                        hashes = st.get('paused_hashes') or []
                        if hashes:
                            send_qb_command(ip, port, 'start', '|'.join(hashes))

                        with app_state_db._lock:
                            with app_state_db._get_conn() as conn:
                                conn.execute(
                                    "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
                                )
                        log_msg = f"Проверка завершена. Возобновлено {len(hashes)} раздач из слепка"
                        write_log('automation', f"Турбо-речек: {log_msg}")
                        app_state_db.add_audit_event('automation', 'Турбо-речек завершён', log_msg)
                        push_activity('turbo_recheck', log_msg)


turbo_recheck_ctrl = TurboRecheckController()
