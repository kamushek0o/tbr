Принято, бро! Собираем полноценный контроллер памяти Windows для усмирения `mmap`-аппетитов `libtorrent 2.x` через WinAPI `NtQuerySystemInformation` / `NtSetSystemInformation` — без лишнего дёрганья HDD и с жёсткой защитой от запуска без прав/на Linux.

### План работ
1. **Слой WinAPI (`core/win_cache_api.py`):** безопасная проверка ОС и привилегии `SeProfileSingleProcessPrivilege` (на Linux/Docker тихо отключается); точная разбивка памяти (`Free+Zeroed`, `Standby`, `Modified`) через `SystemMemoryListInformation (0x50)` с фоллбэком на `psutil`; раздельная очистка `MemoryPurgeStandbyList (4)` и опционально `MemoryFlushModifiedList (3)`.
2. **Контроллер и БД (`core/win_cache_ctrl.py`):** хранение настроек и суточной статистики очисток в `app_state.db`, цикл телеметрии (раз в 10с) с двойным условием (`чистая RAM % < порог` и `Standby >= мин. МБ`) + защитный кулдаун, антидребезг при входе в профиль авто-тюнера, чтение `memory_working_set_limit` из qBittorrent и аудит.
3. **Интеграция с авто-тюнером (`core/tuner_presets.py`, `core/tuner_engine.py`, `tab_tuner.html`, `tuner_ui.js`):** галочка *«Разово очищать кэш Windows при входе в профиль»* в конструкторе профилей (для пресета *Игровой* включена из коробки) и вызов телеметрии кэша в тике движка.
4. **API и UI (`web/routes/win_cache_bp.py`, `web/app.py`, `tab_win_cache.html`, `win_cache_ui.js`, `tab_automation.html`, `index.html`, `automation.js`, `v`):** защищённые `Admin`-маршруты, детальная панель памяти, советник по `qBittorrent`, настройки триггеров, жёлтая плашка при отсутствии прав админа и ручная кнопка очистки с отчётом *до → после*.

---

#### `core/win_cache_api.py`
```python
# core/win_cache_api.py
import os
import ctypes

IS_WINDOWS = (os.name == 'nt')

_SYS_MEMORY_LIST_INFO = 80
_CMD_FLUSH_MODIFIED = 3
_CMD_PURGE_STANDBY = 4
_TOKEN_ADJUST_PRIVILEGES = 0x0020
_TOKEN_QUERY = 0x0008
_SE_PRIVILEGE_ENABLED = 0x00000002

_PRIV_CHECKED = False
_HAS_PRIVILEGE = False
_IS_ADMIN = False


if IS_WINDOWS:
    from ctypes import wintypes

    class _LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class _LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]

    class _TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", _LUID_AND_ATTRIBUTES * 1)]

    class _SYSTEM_INFO(ctypes.Structure):
        _fields_ = [
            ("wProcessorArchitecture", wintypes.WORD),
            ("wReserved", wintypes.WORD),
            ("dwPageSize", wintypes.DWORD),
            ("lpMinimumApplicationAddress", ctypes.c_void_p),
            ("lpMaximumApplicationAddress", ctypes.c_void_p),
            ("dwActiveProcessorMask", ctypes.c_size_t),
            ("dwNumberOfProcessors", wintypes.DWORD),
            ("dwProcessorType", wintypes.DWORD),
            ("dwAllocationGranularity", wintypes.DWORD),
            ("wProcessorLevel", wintypes.WORD),
            ("wProcessorRevision", wintypes.WORD),
        ]

    class _SYSTEM_MEMORY_LIST_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("ZeroPageCount", ctypes.c_size_t),
            ("FreePageCount", ctypes.c_size_t),
            ("ModifiedPageCount", ctypes.c_size_t),
            ("ModifiedNoWritePageCount", ctypes.c_size_t),
            ("BadPageCount", ctypes.c_size_t),
            ("PageCountByPriority", ctypes.c_size_t * 8),
            ("RepurposedPagesByPriority", ctypes.c_size_t * 8),
            ("ModifiedPageCountPageFile", ctypes.c_size_t),
        ]


def _get_page_size():
    if not IS_WINDOWS:
        return 4096
    try:
        si = _SYSTEM_INFO()
        ctypes.windll.kernel32.GetSystemInfo(ctypes.byref(si))
        return int(si.dwPageSize or 4096)
    except Exception:
        return 4096


def check_admin_and_privilege(force=False):
    global _PRIV_CHECKED, _HAS_PRIVILEGE, _IS_ADMIN
    if not IS_WINDOWS:
        return False, False
    if _PRIV_CHECKED and not force:
        return _IS_ADMIN, _HAS_PRIVILEGE

    try:
        _IS_ADMIN = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        _IS_ADMIN = False

    priv_ok = False
    h_token = ctypes.c_void_p()
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)

        if advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY, ctypes.byref(h_token)):
            luid = _LUID()
            if advapi32.LookupPrivilegeValueW(None, "SeProfileSingleProcessPrivilege", ctypes.byref(luid)):
                tp = _TOKEN_PRIVILEGES()
                tp.PrivilegeCount = 1
                tp.Privileges[0].Luid = luid
                tp.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
                ctypes.set_last_error(0)
                res = advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
                err = ctypes.get_last_error()
                priv_ok = bool(res) and (err == 0)
    except Exception:
        priv_ok = False
    finally:
        if h_token.value:
            try:
                ctypes.windll.kernel32.CloseHandle(h_token)
            except Exception:
                pass

    _HAS_PRIVILEGE = priv_ok
    _PRIV_CHECKED = True
    return _IS_ADMIN, _HAS_PRIVILEGE


def get_memory_breakdown():
    if not IS_WINDOWS:
        return {
            'is_windows': False, 'is_admin': False, 'has_privilege': False,
            'total_mb': 0.0, 'free_mb': 0.0, 'free_pct': 0.0,
            'standby_mb': 0.0, 'modified_mb': 0.0, 'used_pct': 0.0, 'exact_lists': False
        }

    is_adm, has_priv = check_admin_and_privilege()
    total_mb, avail_mb, used_pct = 0.0, 0.0, 0.0
    try:
        import psutil
        vm = psutil.virtual_memory()
        total_mb = vm.total / (1024 * 1024)
        avail_mb = vm.available / (1024 * 1024)
        used_pct = float(vm.percent)
    except Exception:
        pass

    free_mb = avail_mb
    standby_mb = 0.0
    modified_mb = 0.0
    exact = False

    if has_priv:
        try:
            ntdll = ctypes.WinDLL('ntdll', use_last_error=True)
            info = _SYSTEM_MEMORY_LIST_INFORMATION()
            ret_len = ctypes.c_ulong(0)
            status = ntdll.NtQuerySystemInformation(
                _SYS_MEMORY_LIST_INFO, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(ret_len)
            )
            if status == 0:
                page_mb = _get_page_size() / (1024.0 * 1024.0)
                free_mb = (info.ZeroPageCount + info.FreePageCount) * page_mb
                standby_mb = sum(info.PageCountByPriority) * page_mb
                modified_mb = (info.ModifiedPageCount + info.ModifiedNoWritePageCount) * page_mb
                exact = True
        except Exception:
            pass

    free_pct = round((free_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
    return {
        'is_windows': True,
        'is_admin': is_adm,
        'has_privilege': has_priv,
        'exact_lists': exact,
        'total_mb': round(total_mb, 1),
        'free_mb': round(free_mb, 1),
        'free_pct': free_pct,
        'standby_mb': round(standby_mb, 1),
        'modified_mb': round(modified_mb, 1),
        'used_pct': round(used_pct, 1),
    }


def purge_windows_cache(flush_modified=False):
    if not IS_WINDOWS:
        return False, "Доступно только на Windows", None

    is_adm, has_priv = check_admin_and_privilege(force=True)
    if not has_priv:
        return False, "Недостаточно прав: запустите tbr от имени Администратора", None

    before = get_memory_breakdown()
    try:
        ntdll = ctypes.WinDLL('ntdll', use_last_error=True)
        if flush_modified:
            cmd_mod = ctypes.c_int(_CMD_FLUSH_MODIFIED)
            st_mod = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_mod), ctypes.sizeof(cmd_mod))
            if st_mod != 0:
                return False, f"Ошибка сброса Modified List (NTSTATUS=0x{st_mod & 0xFFFFFFFF:08X})", None

        cmd_sb = ctypes.c_int(_CMD_PURGE_STANDBY)
        st_sb = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_sb), ctypes.sizeof(cmd_sb))
        if st_sb != 0:
            return False, f"Ошибка очистки Standby List (NTSTATUS=0x{st_sb & 0xFFFFFFFF:08X})", None
    except Exception as e:
        return False, f"Сбой WinAPI: {e}", None

    after = get_memory_breakdown()
    freed_mb = round(max(0.0, after['free_mb'] - before['free_mb']), 1)
    return True, "Очистка выполнена", {
        'before_free_mb': before['free_mb'],
        'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'],
        'standby_after_mb': after['standby_mb'],
        'freed_mb': freed_mb,
        'flushed_modified': bool(flush_modified),
    }
```

#### `core/win_cache_ctrl.py`
```python
# core/win_cache_ctrl.py
import time
import datetime
import threading
from utils.config import cfg
from utils.helpers import write_log, write_error_log
from core.app_state_db import app_state_db
from core.qb_api import detect_qbittorrent_port, get_qb_preferences
from core.win_cache_api import IS_WINDOWS, check_admin_and_privilege, get_memory_breakdown, purge_windows_cache

DEFAULT_SETTINGS = {
    'auto_enabled': 0,
    'min_free_pct': 12.0,
    'min_standby_mb': 1024,
    'cooldown_sec': 300,
    'flush_modified': 0,
}


class WinCacheController:
    def __init__(self):
        self._lock = threading.Lock()
        self._last_eval_ts = 0.0
        self._last_profile_clean_ts = 0.0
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
        min_free = max(2.0, min(60.0, float(data.get('min_free_pct', 12.0) or 12.0)))
        min_sb = max(128, min(65536, int(data.get('min_standby_mb', 1024) or 1024)))
        cd = max(60, min(3600, int(data.get('cooldown_sec', 300) or 300)))
        flush_mod = 1 if data.get('flush_modified') else 0

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    """UPDATE win_cache_settings
                       SET auto_enabled = ?, min_free_pct = ?, min_standby_mb = ?,
                           cooldown_sec = ?, flush_modified = ?
                       WHERE id = 1""",
                    (auto_en, min_free, min_sb, cd, flush_mod)
                )
        app_state_db.add_audit_event('system', 'Настройки кэша Windows', f"auto={bool(auto_en)}, ram<{min_free}%, standby>={min_sb}MB, cd={cd}s", actor='admin')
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
        return {
            'memory': mem,
            'settings': st,
            'freed_24h_mb': freed_24h,
            'last_clean_fmt': last_str,
            'last_event': last_ev,
            'history': hist,
            'qb_advisor': self.get_qb_memory_advisor(),
        }

    def execute_clean(self, trigger_type='manual', details='', actor='system', override_flush=None):
        if not IS_WINDOWS:
            return False, "Доступно только на Windows", None

        with self._lock:
            st = self.get_settings()
            flush_mod = bool(st.get('flush_modified')) if override_flush is None else bool(override_flush)
            ok, msg, res = purge_windows_cache(flush_modified=flush_mod)
            if not ok or not res:
                return False, msg, None

            now = time.time()
            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute("UPDATE win_cache_settings SET last_clean_ts = ? WHERE id = 1", (now,))
                    conn.execute(
                        """INSERT INTO win_cache_history
                           (ts, trigger_type, freed_mb, before_free_mb, after_free_mb, standby_before_mb, flushed_modified, details)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (now, trigger_type, res['freed_mb'], res['before_free_mb'], res['after_free_mb'], res['standby_before_mb'], 1 if flush_mod else 0, details[:160])
                    )
                    conn.execute("DELETE FROM win_cache_history WHERE ts < ?", (now - 14 * 86400,))

            lbl = {'manual': 'Ручная очистка кэша RAM', 'auto_ram': 'Автоочистка кэша RAM', 'profile_enter': 'Очистка кэша (профиль тюнера)'}.get(trigger_type, 'Очистка кэша RAM')
            aud_det = f"Освобождено +{res['freed_mb']} МБ ({res['before_free_mb']} → {res['after_free_mb']} МБ)" + (f" • {details}" if details else "")
            write_log('system', f"{lbl}: {aud_det}")
            app_state_db.add_audit_event('system', lbl, aud_det, actor=actor)
            return True, f"Освобождено {res['freed_mb']} МБ ({res['before_free_mb']} → {res['after_free_mb']} МБ)", res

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
        if (time.time() - float(st.get('last_clean_ts') or 0)) < max(60, int(st.get('cooldown_sec') or 300)):
            return

        mem = get_memory_breakdown()
        if not mem.get('has_privilege') or not mem.get('exact_lists'):
            return

        if mem['free_pct'] < float(st.get('min_free_pct') or 12.0) and mem['standby_mb'] >= float(st.get('min_standby_mb') or 1024):
            self.execute_clean(
                trigger_type='auto_ram',
                details=f"RAM своб. {mem['free_pct']}% (<{st['min_free_pct']}%), Standby {mem['standby_mb']} МБ",
                actor='autopilot'
            )

    def on_profile_enter(self, profile_name):
        if not IS_WINDOWS:
            return
        now = time.monotonic()
        # Защита от дребезга при частых переключениях профилей (минимум 60с)
        if (now - self._last_profile_clean_ts) < 60.0:
            return
        mem = get_memory_breakdown()
        if not mem.get('has_privilege') or mem.get('standby_mb', 0) < 256.0:
            return
        self._last_profile_clean_ts = now
        self.execute_clean(trigger_type='profile_enter', details=f"Профиль «{profile_name}»", actor='tuner')


win_cache_ctrl = WinCacheController()
```

#### `web/routes/win_cache_bp.py`
```python
# web/routes/win_cache_bp.py
from flask import Blueprint, request, jsonify, g
from core.win_cache_ctrl import win_cache_ctrl

win_cache_bp = Blueprint('win_cache_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


@win_cache_bp.route('/api/win_cache/status')
def api_win_cache_status():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify(win_cache_ctrl.get_status())


@win_cache_bp.route('/api/win_cache/settings', methods=['POST'])
def api_win_cache_settings():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    try:
        saved = win_cache_ctrl.save_settings(d)
        return jsonify({'success': True, 'settings': saved})
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'error': f'Некорректные значения: {e}'}), 400


@win_cache_bp.route('/api/win_cache/clean', methods=['POST'])
def api_win_cache_clean():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    override_flush = d.get('flush_modified') if 'flush_modified' in d else None
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg, res = win_cache_ctrl.execute_clean(trigger_type='manual', details='Ручная очистка из панели', actor=actor, override_flush=override_flush)
    return jsonify({'success': ok, 'message': msg, 'result': res, 'status': win_cache_ctrl.get_status()}), (200 if ok else 400)
```

#### `web/templates/partials/tab_win_cache.html`
```html
<!-- Контроллер и умная очистка файлового кэша Windows (libtorrent 2.x / mmap) -->
<div class="card admin-only" id="win-cache-card">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🧹 КЭШ ПАМЯТИ WINDOWS (LIBTORRENT / MMAP)</div>
            <span id="wc-priv-badge" class="badge badge-pause">Проверка...</span>
        </div>
        <div class="row-gap">
            <button class="btn btn-secondary btn-xs" onclick="loadWinCacheStatus()">🔄</button>
            <button id="wc-btn-clean-now" class="btn btn-xs" onclick="cleanWinCacheNow()">🧹 Очистить кэш сейчас</button>
        </div>
    </div>

    <div id="wc-nonwin-stub" class="card hidden mb-8" style="background:var(--bg-input); font-size:12px;">
        ℹ️ Мониторинг и очистка системного Standby/Modified кэша доступны только на Windows.
    </div>

    <div id="wc-main-body">
        <div id="wc-admin-warn" class="hidden mb-10" style="background:rgba(243,156,18,0.14); border:1px solid var(--warning); color:#f39c12; padding:8px 10px; border-radius:6px; font-size:12px;">
            ⚠️ Для очистки кэша Windows запустите <b>tbr</b> от имени Администратора (требуется привилегия <code>SeProfileSingleProcessPrivilege</code>).
        </div>

        <div class="tuner-telemetry-grid mb-10">
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Чистая свободная RAM</div><div id="wc-free-val" class="val-sm accent-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Кэш чтения (Standby)</div><div id="wc-standby-val" class="val-sm blue-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Очередь записи (Modified)</div><div id="wc-mod-val" class="val-sm orange-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Освобождено за 24ч</div><div id="wc-24h-val" class="val-sm purple-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Последняя очистка</div><div id="wc-last-val" class="val-sm" style="font-size:12px;">—</div></div>
        </div>

        <div id="wc-qb-advisor" class="card mb-10" style="background:var(--bg-input); padding:8px 10px; font-size:12px;">
            Советник qBittorrent: проверка...
        </div>

        <div class="tuner-box mb-10">
            <div class="row-between mb-8">
                <label class="row-gap pointer lbl-xs"><input id="wc-auto-en" type="checkbox"> <b>Включить умную автоочистку Standby List</b></label>
                <button class="btn btn-xs" onclick="saveWinCacheSettings()">💾 Сохранить настройки</button>
            </div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Порог чистой RAM (&lt; %)</span>
                    <input id="wc-min-free" type="number" min="2" max="60" step="1" class="form-control tuner-num-input" value="12">
                </div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Мин. кэш Standby (МБ)</span>
                    <input id="wc-min-sb" type="number" min="128" max="65536" step="128" class="form-control tuner-num-input" value="1024">
                </div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Пауза между очистками (60..3600с)</span>
                    <input id="wc-cooldown" type="number" min="60" max="3600" step="30" class="form-control tuner-num-input" value="300">
                </div>
            </div>
            <label class="row-gap pointer lbl-xs" style="color:var(--warning);">
                <input id="wc-flush-mod" type="checkbox">
                <span>Сбрасывать кэш записи (Modified) перед очисткой <b>(при частых срабатываниях увеличивает нагрузку на HDD!)</b></span>
            </label>
        </div>

        <div class="scroll-box" style="max-height:130px; border:1px solid var(--border); border-radius:6px;">
            <table>
                <thead><tr><th>Время</th><th>Триггер</th><th>Освобождено</th><th>Было → Стало</th><th>Детали</th></tr></thead>
                <tbody id="wc-history-tbody"><tr><td colspan="5" class="center-msg">Нет записей</td></tr></tbody>
            </table>
        </div>
    </div>
</div>
```

#### `web/static/win_cache_ui.js`
```javascript
// web/static/win_cache_ui.js
function _fmtMbOrGb(mb) {
    const v = Number(mb) || 0;
    return v >= 1024 ? `${(v / 1024).toFixed(2)} GiB` : `${v.toFixed(0)} МБ`;
}

async function loadWinCacheStatus() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    const card = document.getElementById('win-cache-card');
    if (!card) return;
    try {
        const res = await api('/api/win_cache/status');
        if (!res.ok) return;
        const d = await res.json();
        const mem = d.memory || {};
        const st = d.settings || {};
        const adv = d.qb_advisor || {};

        const stub = document.getElementById('wc-nonwin-stub');
        const body = document.getElementById('wc-main-body');
        const badge = document.getElementById('wc-priv-badge');

        if (!mem.is_windows) {
            stub?.classList.remove('hidden');
            body?.classList.add('hidden');
            if (badge) { badge.className = 'badge badge-pause'; badge.textContent = 'Только Windows'; }
            document.getElementById('wc-btn-clean-now').disabled = true;
            return;
        }
        stub?.classList.add('hidden');
        body?.classList.remove('hidden');

        const hasPriv = Boolean(mem.has_privilege);
        document.getElementById('wc-admin-warn')?.classList.toggle('hidden', hasPriv);
        document.getElementById('wc-btn-clean-now').disabled = !hasPriv;
        if (badge) {
            badge.className = hasPriv ? 'badge badge-up' : 'badge badge-stall';
            badge.textContent = hasPriv ? '🟢 Права Администратора OK' : '⚠️ Нет прав Админа';
        }

        document.getElementById('wc-free-val').textContent = mem.exact_lists
            ? `${_fmtMbOrGb(mem.free_mb)} (${mem.free_pct}%)`
            : `~${_fmtMbOrGb(mem.free_mb)} (avail)`;
        document.getElementById('wc-standby-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.standby_mb) : 'нужны права Адм.';
        document.getElementById('wc-mod-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.modified_mb) : 'нужны права Адм.';
        document.getElementById('wc-24h-val').textContent = _fmtMbOrGb(d.freed_24h_mb || 0);
        document.getElementById('wc-last-val').textContent = d.last_clean_fmt || '—';

        const advBox = document.getElementById('wc-qb-advisor');
        if (advBox) {
            if (!adv.qb_online) {
                advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> клиент сейчас не отвечает.';
            } else if (!adv.supported) {
                advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> параметр <code>memory_working_set_limit</code> не поддерживается этой версией qB (возможно, libtorrent 1.x).';
            } else if (adv.limit_mib === 0) {
                advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> лимит рабочего набора памяти (<code>memory_working_set_limit</code>) сейчас <b>0 (без ограничений)</b>. Аппетиты <code>mmap</code> можно дополнительно ограничить в настройках qB (Дополнительно → Лимит рабочего набора).';
            } else {
                advBox.innerHTML = `✅ <b>Советник qBittorrent:</b> задано ограничение памяти <code>memory_working_set_limit = ${adv.limit_mib} MiB</code>.`;
            }
        }

        if (document.activeElement?.closest('#win-cache-card') === null) {
            document.getElementById('wc-auto-en').checked = Boolean(st.auto_enabled);
            document.getElementById('wc-min-free').value = st.min_free_pct ?? 12;
            document.getElementById('wc-min-sb').value = st.min_standby_mb ?? 1024;
            document.getElementById('wc-cooldown').value = st.cooldown_sec ?? 300;
            document.getElementById('wc-flush-mod').checked = Boolean(st.flush_modified);
        }

        const tbody = document.getElementById('wc-history-tbody');
        const hist = d.history || [];
        const trMap = { manual: 'Ручная', auto_ram: 'Порог RAM', profile_enter: 'Профиль' };
        tbody.innerHTML = hist.length ? hist.map(h => `
            <tr>
                <td>${escapeHtml(h.time)}</td>
                <td><span class="badge badge-pause">${escapeHtml(trMap[h.trigger_type] || h.trigger_type)}</span></td>
                <td class="accent-txt"><b>+${h.freed_mb} МБ</b></td>
                <td>${Math.round(h.before_free_mb)} → ${Math.round(h.after_free_mb)} МБ</td>
                <td class="muted-text" style="white-space:normal;">${escapeHtml(h.details)}</td>
            </tr>
        `).join('') : '<tr><td colspan="5" class="center-msg">Очисток пока не было</td></tr>';
    } catch (e) {}
}

async function saveWinCacheSettings() {
    const payload = {
        auto_enabled: document.getElementById('wc-auto-en').checked,
        min_free_pct: parseFloat(document.getElementById('wc-min-free').value) || 12,
        min_standby_mb: parseInt(document.getElementById('wc-min-sb').value) || 1024,
        cooldown_sec: parseInt(document.getElementById('wc-cooldown').value) || 300,
        flush_modified: document.getElementById('wc-flush-mod').checked
    };
    const res = await api('/api/win_cache/settings', 'POST', payload);
    const d = await res.json();
    if (!res.ok || !d.success) return alert(d.error || 'Ошибка сохранения');
    alert('✅ Настройки контроллера кэша сохранены');
    loadWinCacheStatus();
}

async function cleanWinCacheNow() {
    const flushMod = document.getElementById('wc-flush-mod').checked;
    const btn = document.getElementById('wc-btn-clean-now');
    if (btn) btn.disabled = true;
    try {
        const res = await api('/api/win_cache/clean', 'POST', { flush_modified: flushMod });
        const d = await res.json();
        alert(d.success ? `✅ ${d.message}` : `❌ ${d.message || d.error}`);
        loadWinCacheStatus();
    } finally {
        if (btn) btn.disabled = false;
    }
}

setInterval(() => {
    const tab = document.getElementById('tab-automation');
    if (tab && tab.classList.contains('active') && !document.hidden && (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin')) {
        loadWinCacheStatus();
    }
}, 10000);
```

---

#### `core/tuner_presets.py`
```python
<<<<<<< SEARCH
    'cooldown_sec': 150, 'step_up_size': 4,
    'yield_to_turtle': True,
    'guards': {
=======
    'cooldown_sec': 150, 'step_up_size': 4,
    'yield_to_turtle': True,
    'clear_win_cache_on_enter': False,
    'guards': {
>>>>>>> REPLACE
<<<<<<< SEARCH
            'cooldown_sec': 180, 'step_up_size': 2, 'yield_to_turtle': True,
            'guards': {
=======
            'cooldown_sec': 180, 'step_up_size': 2, 'yield_to_turtle': True,
            'clear_win_cache_on_enter': True,
            'guards': {
>>>>>>> REPLACE
```

#### `core/tuner_engine.py`
```python
<<<<<<< SEARCH
from core.tuner_telemetry import telemetry_collector
from core.tuner_switcher import auto_switch_engine
from core.desktop_snapshot import update_desktop_snapshot
=======
from core.tuner_telemetry import telemetry_collector
from core.tuner_switcher import auto_switch_engine
from core.desktop_snapshot import update_desktop_snapshot
from core.win_cache_ctrl import win_cache_ctrl
>>>>>>> REPLACE
<<<<<<< SEARCH
            p_obj = profiles[new_mode]
            upd['mode'] = new_mode
            upd['current_limits_json'] = '{}'
            upd['last_reason'] = f"Профиль «{p_obj['icon']} {p_obj['name']}»"
            update_tuner_state(**upd)
            self._warn_streak = 0
            return True, f"Активный профиль: {p_obj['name']}"
=======
            p_obj = profiles[new_mode]
            prev_mode = st.get('mode')
            upd['mode'] = new_mode
            upd['current_limits_json'] = '{}'
            upd['last_reason'] = f"Профиль «{p_obj['icon']} {p_obj['name']}»"
            update_tuner_state(**upd)
            self._warn_streak = 0
            if new_mode != prev_mode and (p_obj.get('config') or {}).get('clear_win_cache_on_enter'):
                win_cache_ctrl.on_profile_enter(p_obj['name'])
            return True, f"Активный профиль: {p_obj['name']}"
>>>>>>> REPLACE
<<<<<<< SEARCH
        update_desktop_snapshot(
            live, tr, tel, st, profiles, qb_up, port,
            top_group_by=rm_c.get('top_group_by', 'torrents'),
            top_period=rm_c.get('top_period', 'all')
        )

        if not qb_up:
=======
        update_desktop_snapshot(
            live, tr, tel, st, profiles, qb_up, port,
            top_group_by=rm_c.get('top_group_by', 'torrents'),
            top_period=rm_c.get('top_period', 'all')
        )
        win_cache_ctrl.tick_auto_clean()

        if not qb_up:
>>>>>>> REPLACE
<<<<<<< SEARCH
            if sw_pid in profiles and sw_pid != mode:
                mode = sw_pid
                prof = profiles[mode]['config']
                update_tuner_state(mode=mode, active_rule_id=win_rid, current_limits_json='{}', last_reason=sw_reason)
                add_tuner_history(profiles[mode]['name'], 'auto_switch', sw_reason, tel, cur_slots, cur_slots)
                self._warn_streak = 0
                st['current_limits'] = {}
            elif win_rid != st.get('active_rule_id'):
=======
            if sw_pid in profiles and sw_pid != mode:
                mode = sw_pid
                prof = profiles[mode]['config']
                update_tuner_state(mode=mode, active_rule_id=win_rid, current_limits_json='{}', last_reason=sw_reason)
                add_tuner_history(profiles[mode]['name'], 'auto_switch', sw_reason, tel, cur_slots, cur_slots)
                self._warn_streak = 0
                st['current_limits'] = {}
                if prof.get('clear_win_cache_on_enter'):
                    win_cache_ctrl.on_profile_enter(profiles[mode]['name'])
            elif win_rid != st.get('active_rule_id'):
>>>>>>> REPLACE
<<<<<<< SEARCH
        if not cur_limits:
            init_lim = _compute_derived_limits(prof.get('max_uploads_start', 25), prof, tel['max_channel_bps'], baseline=base)
            self._apply_if_changed(ip, port, {}, init_lim, p_label, 'start', f"Включён профиль «{p_label}»")
            return
=======
        if not cur_limits:
            init_lim = _compute_derived_limits(prof.get('max_uploads_start', 25), prof, tel['max_channel_bps'], baseline=base)
            self._apply_if_changed(ip, port, {}, init_lim, p_label, 'start', f"Включён профиль «{p_label}»")
            if prof.get('clear_win_cache_on_enter'):
                win_cache_ctrl.on_profile_enter(p_label)
            return
>>>>>>> REPLACE
```

#### `web/app.py`
```python
<<<<<<< SEARCH
from web.routes.tuner_bp import tuner_bp
from web.routes.rainmeter_bp import rainmeter_bp
=======
from web.routes.tuner_bp import tuner_bp
from web.routes.rainmeter_bp import rainmeter_bp
from web.routes.win_cache_bp import win_cache_bp
>>>>>>> REPLACE
<<<<<<< SEARCH
for bp in (
    torrents_bp, merger_bp, analytics_bp, automation_bp, settings_bp, profiles_bp,
    widget_bp, system_bp, tools_bp, timers_bp, insights_bp, social_bp,
    safety_bp, hygiene_bp, batch_bp, net_ops_bp, inbox_ops_bp,
    deep_analytics_bp, ux_bp, hardcore_bp, tuner_bp, rainmeter_bp
):
=======
for bp in (
    torrents_bp, merger_bp, analytics_bp, automation_bp, settings_bp, profiles_bp,
    widget_bp, system_bp, tools_bp, timers_bp, insights_bp, social_bp,
    safety_bp, hygiene_bp, batch_bp, net_ops_bp, inbox_ops_bp,
    deep_analytics_bp, ux_bp, hardcore_bp, tuner_bp, rainmeter_bp, win_cache_bp
):
>>>>>>> REPLACE
```

#### `web/templates/partials/tab_tuner.html`
```html
<<<<<<< SEARCH
                    <label class="row-gap pointer lbl-xs no-wrap"><input id="tp-yield-turtle" type="checkbox"> Не мешать ручному лимиту скорости в qB</label>
                </div>
            </details>
=======
                    <label class="row-gap pointer lbl-xs no-wrap"><input id="tp-yield-turtle" type="checkbox"> Не мешать ручному лимиту скорости в qB</label>
                    <label class="row-gap pointer lbl-xs no-wrap"><input id="tp-clear-cache" type="checkbox"> 🧹 Разово очищать кэш Windows при входе в профиль</label>
                </div>
            </details>
>>>>>>> REPLACE
```

#### `web/static/tuner_ui.js`
```javascript
<<<<<<< SEARCH
    sv('tp-cd-sec', p.cooldown_sec); sv('tp-step-up', p.step_up_size); sc('tp-yield-turtle', p.yield_to_turtle);
=======
    sv('tp-cd-sec', p.cooldown_sec); sv('tp-step-up', p.step_up_size); sc('tp-yield-turtle', p.yield_to_turtle);
    sc('tp-clear-cache', p.clear_win_cache_on_enter);
>>>>>>> REPLACE
<<<<<<< SEARCH
        cooldown_sec: iv('tp-cd-sec'), step_up_size: iv('tp-step-up'), yield_to_turtle: cb('tp-yield-turtle'),
=======
        cooldown_sec: iv('tp-cd-sec'), step_up_size: iv('tp-step-up'), yield_to_turtle: cb('tp-yield-turtle'),
        clear_win_cache_on_enter: cb('tp-clear-cache'),
>>>>>>> REPLACE
```

#### `web/templates/partials/tab_automation.html`
```html
<<<<<<< SEARCH
        {% include 'partials/tab_tuner.html' %}
        {% include 'partials/tab_auto_extras.html' %}
=======
        {% include 'partials/tab_tuner.html' %}
        {% include 'partials/tab_win_cache.html' %}
        {% include 'partials/tab_auto_extras.html' %}
>>>>>>> REPLACE
```

#### `web/templates/index.html`
```html
<<<<<<< SEARCH
<script src="/static/tuner_ui.js?v={{ v }}"></script>
<script src="/static/tuner_rules_ui.js?v={{ v }}"></script>
=======
<script src="/static/tuner_ui.js?v={{ v }}"></script>
<script src="/static/tuner_rules_ui.js?v={{ v }}"></script>
<script src="/static/win_cache_ui.js?v={{ v }}"></script>
>>>>>>> REPLACE
```

#### `web/static/automation.js`
```javascript
<<<<<<< SEARCH
    if (typeof loadDndDigestAndTagging === 'function') loadDndDigestAndTagging();
    if (typeof loadTunerTab === 'function') loadTunerTab();
}
=======
    if (typeof loadDndDigestAndTagging === 'function') loadDndDigestAndTagging();
    if (typeof loadTunerTab === 'function') loadTunerTab();
    if (typeof loadWinCacheStatus === 'function') loadWinCacheStatus();
}
>>>>>>> REPLACE
```

#### `v`
```python
<<<<<<< SEARCH
    "core/desktop_snapshot.py", "core/rainmeter_env.py", "core/rainmeter_fonts.py",
    "core/rainmeter_presets.py", "core/rainmeter_templates.py", "core/rainmeter_gen.py",
=======
    "core/desktop_snapshot.py", "core/rainmeter_env.py", "core/rainmeter_fonts.py",
    "core/rainmeter_presets.py", "core/rainmeter_templates.py", "core/rainmeter_gen.py",
    "core/win_cache_api.py", "core/win_cache_ctrl.py",
>>>>>>> REPLACE
<<<<<<< SEARCH
    "web/routes/tuner_bp.py", "web/routes/rainmeter_bp.py",
=======
    "web/routes/tuner_bp.py", "web/routes/rainmeter_bp.py", "web/routes/win_cache_bp.py",
>>>>>>> REPLACE
<<<<<<< SEARCH
    "web/templates/partials/tab_tuner.html", "web/templates/partials/tab_rainmeter.html",
=======
    "web/templates/partials/tab_tuner.html", "web/templates/partials/tab_rainmeter.html", "web/templates/partials/tab_win_cache.html",
>>>>>>> REPLACE
<<<<<<< SEARCH
    "web/static/tuner_ui.js", "web/static/tuner_rules_ui.js", "web/static/rainmeter_ui.js",
=======
    "web/static/tuner_ui.js", "web/static/tuner_rules_ui.js", "web/static/rainmeter_ui.js", "web/static/win_cache_ui.js",
>>>>>>> REPLACE
```

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, проверяй `python v`, жми `Ctrl+F5` в браузере и загляни во вкладку **«🤖 Автопилот»** под авто-тюнером! Если `tbr` запущен от Администратора — сразу увидишь живую разбивку `Чистая свободная` / `Standby` / `Modified` и сможешь протестировать кнопку очистки. 🚀