# core/system/win_cache_ctrl.py
import time
import datetime
import threading
from utils.config import cfg
from utils.helpers import write_log, write_error_log
from core.ops.app_state_db import app_state_db
from core.qb.qb_api import detect_qbittorrent_port, get_qb_preferences
from core.system.win_cache_api import IS_WINDOWS, check_admin_and_privilege, get_memory_breakdown, purge_windows_cache

DEFAULT_SETTINGS = {
    'auto_enabled': 0,
    'min_free_pct': 12.0,
    'min_standby_mb': 1024,
    'cooldown_sec': 300,
    'flush_modified': 0,
    'flush_paged_pool': 0,
}


class WinCacheController:
    def __init__(self):
        self._lock = threading.Lock()
        self._last_eval_ts = 0.0
        self._last_profile_clean_ts = 0.0
        self._unachievable_streak = 0
        self._init_tables()
        if IS_WINDOWS:
            check_admin_and_privilege(force=True)

    def _init_tables(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS win_cache_settings (
                            id INTEGER PRIMARY KEY CHECK(id = 1),
                            auto_enabled INTEGER NOT NULL DEFAULT 0,
                            min_free_pct REAL NOT NULL DEFAULT 12.0,
                            min_standby_mb INTEGER NOT NULL DEFAULT 1024,
                            cooldown_sec INTEGER NOT NULL DEFAULT 300,
                            flush_modified INTEGER NOT NULL DEFAULT 0,
                            flush_paged_pool INTEGER NOT NULL DEFAULT 0,
                            last_clean_ts REAL NOT NULL DEFAULT 0
                        );
                        CREATE TABLE IF NOT EXISTS win_cache_history (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            ts REAL NOT NULL,
                            trigger_type TEXT NOT NULL,
                            freed_mb REAL NOT NULL,
                            before_free_mb REAL NOT NULL,
                            after_free_mb REAL NOT NULL,
                            standby_before_mb REAL NOT NULL,
                            flushed_modified INTEGER NOT NULL DEFAULT 0,
                            details TEXT NOT NULL DEFAULT ''
                        );
                        CREATE INDEX IF NOT EXISTS idx_wincache_ts ON win_cache_history(ts DESC);
                    """)
                    conn.execute("INSERT OR IGNORE INTO win_cache_settings (id) VALUES (1)")
                    cols = {r['name'] for r in conn.execute("PRAGMA table_info(win_cache_settings)").fetchall()}
                    if 'flush_paged_pool' not in cols:
                        conn.execute("ALTER TABLE win_cache_settings ADD COLUMN flush_paged_pool INTEGER NOT NULL DEFAULT 0")
            except Exception as e:
                write_error_log("win_cache_ctrl init", e)

    def get_settings(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    row = conn.execute("SELECT * FROM win_cache_settings WHERE id = 1").fetchone()
                    if row:
                        return dict(row)
            except Exception:
                pass
        return {'id': 1, **DEFAULT_SETTINGS, 'last_clean_ts': 0.0}

    def save_settings(self, data):
        auto_en = 1 if data.get('auto_enabled') else 0
        raw_free = data.get('min_free_pct')
        raw_sb = data.get('min_standby_mb')
        raw_cd = data.get('cooldown_sec')
        min_free = max(1.0, min(60.0, float(12.0 if raw_free in (None, '') else raw_free)))
        min_sb = max(128, min(65536, int(1024 if raw_sb in (None, '') else raw_sb)))
        cd = max(60, min(3600, int(300 if raw_cd in (None, '') else raw_cd)))
        flush_mod = 1 if data.get('flush_modified') else 0
        flush_paged = 1 if data.get('flush_paged_pool') else 0
        self._unachievable_streak = 0

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    """UPDATE win_cache_settings
                       SET auto_enabled = ?, min_free_pct = ?, min_standby_mb = ?,
                           cooldown_sec = ?, flush_modified = ?, flush_paged_pool = ?
                       WHERE id = 1""",
                    (auto_en, min_free, min_sb, cd, flush_mod, flush_paged)
                )
        app_state_db.add_audit_event('system', 'Настройки кэша Windows', f"auto={bool(auto_en)}, ram<{min_free}%, standby>={min_sb}MB, cd={cd}s, paged={bool(flush_paged)}", actor='admin')
        return self.get_settings()

    def _get_24h_stats(self):
        since = time.time() - 86400
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    s_row = conn.execute("SELECT COALESCE(SUM(freed_mb), 0) AS tot FROM win_cache_history WHERE ts >= ?", (since,)).fetchone()
                    l_row = conn.execute("SELECT * FROM win_cache_history ORDER BY id DESC LIMIT 1").fetchone()
                    hist = [dict(r) for r in conn.execute("SELECT * FROM win_cache_history ORDER BY id DESC LIMIT 12").fetchall()]
                    for h in hist:
                        h['time'] = datetime.datetime.fromtimestamp(h['ts']).strftime('%H:%M:%S')
                    return round(float(s_row['tot'] or 0.0), 1), (dict(l_row) if l_row else None), hist
            except Exception:
                return 0.0, None, []

    def get_qb_memory_advisor(self):
        ip, port = detect_qbittorrent_port(cfg.config)
        if not port:
            return {'qb_online': False, 'supported': False, 'limit_mib': None}
        prefs = get_qb_preferences(ip, port)
        if not prefs:
            return {'qb_online': False, 'supported': False, 'limit_mib': None}
        if 'memory_working_set_limit' in prefs:
            return {'qb_online': True, 'supported': True, 'limit_mib': int(prefs.get('memory_working_set_limit') or 0)}
        return {'qb_online': True, 'supported': False, 'limit_mib': None}

    def get_status(self):
        mem = get_memory_breakdown()
        st = self.get_settings()
        freed_24h, last_ev, hist = self._get_24h_stats()
        last_str = datetime.datetime.fromtimestamp(last_ev['ts']).strftime('%d.%m %H:%M:%S') if last_ev else 'Ещё не выполнялась'
        unachievable = bool(mem.get('exact_lists') and float(st.get('min_free_pct') or 0) > float(mem.get('avail_pct') or 0))
        return {
            'memory': mem, 'settings': st, 'freed_24h_mb': freed_24h,
            'last_clean_fmt': last_str, 'last_event': last_ev,
            'history': hist, 'qb_advisor': self.get_qb_memory_advisor(),
            'unachievable_warn': unachievable, 'backoff_active': self._unachievable_streak > 0,
        }

    def execute_clean(self, trigger_type='manual', details='', actor='system', override_flush=None, override_paged=None):
        if not IS_WINDOWS:
            return False, "Доступно только на Windows", None

        with self._lock:
            st = self.get_settings()
            flush_mod = bool(st.get('flush_modified')) if override_flush is None else bool(override_flush)
            flush_paged = bool(st.get('flush_paged_pool')) if override_paged is None else bool(override_paged)
            ok, msg, res = purge_windows_cache(flush_modified=flush_mod, flush_paged_pool=flush_paged)
            if not ok or not res:
                return False, msg, None

            paged_note = f" • Пул -{res['paged_freed_mb']} МБ" if (flush_paged and res.get('paged_freed_mb', 0) > 0) else ""
            full_det = f"{details}{paged_note}".strip(" •")
            now = time.time()
            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute("UPDATE win_cache_settings SET last_clean_ts = ? WHERE id = 1", (now,))
                    conn.execute(
                        """INSERT INTO win_cache_history
                           (ts, trigger_type, freed_mb, before_free_mb, after_free_mb, standby_before_mb, flushed_modified, details)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (now, trigger_type, res['freed_mb'], res['before_free_mb'], res['after_free_mb'], res['standby_before_mb'], 1 if flush_mod else 0, full_det[:160])
                    )
                    conn.execute("DELETE FROM win_cache_history WHERE ts < ?", (now - 14 * 86400,))

            lbl = {'manual': 'Ручная очистка кэша RAM', 'auto_ram': 'Автоочистка кэша RAM', 'profile_enter': 'Очистка кэша (профиль тюнера)'}.get(trigger_type, 'Очистка кэша RAM')
            aud_det = f"Освобождено +{res['freed_mb']} МБ ({res['before_free_mb']} → {res['after_free_mb']} МБ)" + (f" • {full_det}" if full_det else "")
            write_log('system', f"{lbl}: {aud_det}")
            app_state_db.add_audit_event('system', lbl, aud_det, actor=actor)
            return True, f"Освобождено {res['freed_mb']} МБ ({res['before_free_mb']} → {res['after_free_mb']} МБ){paged_note}", res

    def tick_auto_clean(self):
        if not IS_WINDOWS:
            return
        now = time.monotonic()
        if (now - self._last_eval_ts) < 10.0:
            return
        self._last_eval_ts = now

        st = self.get_settings()
        if not st.get('auto_enabled'):
            return
        eff_cd = max(60, int(st.get('cooldown_sec') or 300))
        if self._unachievable_streak > 0:
            eff_cd = max(eff_cd, 1800)
        if (time.time() - float(st.get('last_clean_ts') or 0)) < eff_cd:
            return

        mem = get_memory_breakdown()
        if not mem.get('has_privilege') or not mem.get('exact_lists'):
            return

        min_free_pct = float(st.get('min_free_pct') or 12.0)
        if mem.get('avail_pct', 0.0) >= min_free_pct:
            self._unachievable_streak = 0

        if mem['free_pct'] < min_free_pct and mem['standby_mb'] >= float(st.get('min_standby_mb') or 1024):
            ok, _, res = self.execute_clean(
                trigger_type='auto_ram',
                details=f"RAM своб. {mem['free_pct']}% (<{st['min_free_pct']}%), Standby {mem['standby_mb']} МБ",
                actor='autopilot'
            )
            if ok and res and mem.get('total_mb', 0) > 0:
                after_pct = (float(res['after_free_mb']) / float(mem['total_mb'])) * 100.0
                self._unachievable_streak = (self._unachievable_streak + 1) if after_pct < min_free_pct else 0

    def on_profile_enter(self, profile_name):
        if not IS_WINDOWS:
            return
        now = time.monotonic()
        if (now - self._last_profile_clean_ts) < 60.0:
            return
        mem = get_memory_breakdown()
        if not mem.get('has_privilege') or mem.get('standby_mb', 0) < 256.0:
            return
        self._last_profile_clean_ts = now
        self.execute_clean(trigger_type='profile_enter', details=f"Профиль «{profile_name}»", actor='tuner')


win_cache_ctrl = WinCacheController()
