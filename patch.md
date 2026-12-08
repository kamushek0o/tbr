Добавляю всё сразу:
1. **Выгружаемый пул (`Paged Pool`) и рабочие наборы:**
   - Читаем точный размер `Выгружаемого пула` (`KernelPaged`) через `kernel32.K32GetPerformanceInfo` (совпадает с Диспетчером задач 1-в-1).
   - Новая опция **«Сбрасывать системный кэш и выгружаемый пул»**: перед очисткой Standby List вызывает `NtSetSystemInformation(SystemFileCacheInformation=21)` (`MinimumWorkingSet=-1, MaximumWorkingSet=-1` с `SeIncreaseQuotaPrivilege`) + `MemoryEmptyWorkingSets` (`cmd=2`), сбрасывая незанятые страницы пула/кэша и сразу вычищая их из Standby.
2. **Метрика «Доступно (Free + Standby)»** в карточке UI — сразу видна сумма как в Диспетчере задач.
3. **Анти-луп защита:** если `Порог чистой RAM (< %)` задан выше, чем физически доступно (`Free + Standby`), автоочистка сделает 1 попытку, увидит недостижимость порога, выведет предупреждение в UI и автоматически увеличит паузу до **30 минут** вместо цикла каждые 5 минут.

### План
1. Вынести UAC-перезапуск в `core/system/win_uac.py` (чтобы `win_cache_api.py` держался `< 300` строк), добавить `K32GetPerformanceInfo` и сброс системного кэша/выгружаемого пула в `core/system/win_cache_api.py`.
2. Добавить `flush_paged_pool` и анти-луп бэк-офф в `core/system/win_cache_ctrl.py` + `web/routes/win_cache_bp.py`.
3. Обновить карточку `web/templates/partials/tab_win_cache.html`, `web/static/win_cache_ui.js` и список `v`.

---

#### `core/system/win_uac.py`
```python
# core/system/win_uac.py
import os
import sys
import ctypes
import subprocess
from utils.helpers import write_error_log

IS_WINDOWS = (os.name == 'nt')


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def request_uac_elevation(has_privilege=False):
    """Запрашивает окно Windows UAC и перезапускает текущий tbr с правами Администратора."""
    if not IS_WINDOWS:
        return False, "Доступно только на Windows"
    if has_privilege:
        return False, "Приложение уже запущено с правами Администратора"

    clean_args = [a for a in sys.argv[1:] if a != '--wait-restart'] + ['--wait-restart']
    if getattr(sys, 'frozen', False):
        exe = os.path.abspath(sys.executable)
        arg_list = clean_args
        work_dir = os.path.dirname(exe)
    else:
        exe = os.path.abspath(sys.executable)
        script = os.path.abspath(sys.argv[0])
        arg_list = [script] + clean_args
        work_dir = os.path.dirname(script)
    params = subprocess.list2cmdline(arg_list)

    try:
        from ctypes import wintypes
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
        shell32.ShellExecuteW.argtypes = [
            wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.INT
        ]
        shell32.ShellExecuteW.restype = wintypes.HINSTANCE

        hwnd = None
        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow() or None
        except Exception:
            pass

        rc = shell32.ShellExecuteW(hwnd, "runas", exe, params, work_dir, 1)
        hinst = int(rc) if rc else 0
        if hinst > 32:
            return True, "Окно UAC подтверждено. Перезапуск tbr от имени Администратора..."
        if hinst in (5, 1223):
            return False, "Запрос прав Администратора отклонён пользователем (UAC)"
    except Exception as e:
        write_error_log("ShellExecuteW runas", e)

    try:
        ps_args = ", ".join(_ps_quote(a) for a in arg_list)
        ps_cmd = f"Start-Process -FilePath {_ps_quote(exe)} -ArgumentList @({ps_args}) -Verb RunAs"
        res = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', ps_cmd],
            capture_output=True, text=True, cwd=work_dir,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        )
        if res.returncode == 0:
            return True, "Окно UAC подтверждено. Перезапуск tbr от имени Администратора..."
        err_out = (res.stderr or res.stdout or "").strip()
        if "0x800704C7" in err_out or "canceled" in err_out.lower():
            return False, "Запрос прав Администратора отклонён пользователем (UAC)"
        return False, f"Ошибка UAC: {err_out[:160] or f'code {res.returncode}'}"
    except Exception as e:
        write_error_log("PowerShell runas fallback", e)
        return False, f"Не удалось вызвать окно UAC: {e}"
```

#### `core/system/win_cache_api.py`
```python
# core/system/win_cache_api.py
import os
import ctypes
from core.system.win_uac import request_uac_elevation as _uac_elevate

IS_WINDOWS = (os.name == 'nt')

_SYS_FILE_CACHE_INFO = 21
_SYS_MEMORY_LIST_INFO = 80
_CMD_EMPTY_WORKING_SETS = 2
_CMD_FLUSH_MODIFIED = 3
_CMD_PURGE_STANDBY = 4
_TOKEN_ADJUST_PRIVILEGES = 0x0020
_TOKEN_QUERY = 0x0008
_SE_PRIVILEGE_ENABLED = 0x00000002

_PRIV_CHECKED = False
_HAS_PRIVILEGE = False
_HAS_QUOTA_PRIV = False
_IS_ADMIN = False
_PRIV_ERROR = ""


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
            ("wProcessorArchitecture", wintypes.WORD), ("wReserved", wintypes.WORD),
            ("dwPageSize", wintypes.DWORD), ("lpMinimumApplicationAddress", ctypes.c_void_p),
            ("lpMaximumApplicationAddress", ctypes.c_void_p), ("dwActiveProcessorMask", ctypes.c_size_t),
            ("dwNumberOfProcessors", wintypes.DWORD), ("dwProcessorType", wintypes.DWORD),
            ("dwAllocationGranularity", ctypes.c_size_t if False else wintypes.DWORD),
            ("wProcessorLevel", wintypes.WORD), ("wProcessorRevision", wintypes.WORD),
        ]

    class _SYSTEM_MEMORY_LIST_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("ZeroPageCount", ctypes.c_size_t), ("FreePageCount", ctypes.c_size_t),
            ("ModifiedPageCount", ctypes.c_size_t), ("ModifiedNoWritePageCount", ctypes.c_size_t),
            ("BadPageCount", ctypes.c_size_t), ("PageCountByPriority", ctypes.c_size_t * 8),
            ("RepurposedPagesByPriority", ctypes.c_size_t * 8), ("ModifiedPageCountPageFile", ctypes.c_size_t),
        ]

    class _PERFORMANCE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t), ("CommitPeak", ctypes.c_size_t),
            ("PhysicalTotal", ctypes.c_size_t), ("PhysicalAvailable", ctypes.c_size_t),
            ("SystemCache", ctypes.c_size_t), ("KernelTotal", ctypes.c_size_t),
            ("KernelPaged", ctypes.c_size_t), ("KernelNonpaged", ctypes.c_size_t),
            ("PageSize", ctypes.c_size_t),
            ("HandleCount", wintypes.DWORD), ("ProcessCount", wintypes.DWORD), ("ThreadCount", wintypes.DWORD),
        ]

    class _SYSTEM_FILECACHE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("CurrentSize", ctypes.c_size_t), ("PeakSize", ctypes.c_size_t),
            ("PageFaultCount", wintypes.ULONG),
            ("MinimumWorkingSet", ctypes.c_size_t), ("MaximumWorkingSet", ctypes.c_size_t),
            ("CurrentSizeIncludingTransitionInPages", ctypes.c_size_t),
            ("PeakSizeIncludingTransitionInPages", ctypes.c_size_t),
            ("TransitionRePurposeCount", wintypes.ULONG), ("Flags", wintypes.ULONG),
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


def _bind_ntdll(ntdll):
    ntdll.NtQuerySystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    ntdll.NtQuerySystemInformation.restype = ctypes.c_long
    ntdll.NtSetSystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]
    ntdll.NtSetSystemInformation.restype = ctypes.c_long
    return ntdll


def _enable_privilege(advapi32, h_token, priv_name):
    luid = _LUID()
    if not advapi32.LookupPrivilegeValueW(None, priv_name, ctypes.byref(luid)):
        return False, f"LookupPrivilegeValueW({priv_name}) err={ctypes.get_last_error()}"
    tp = _TOKEN_PRIVILEGES()
    tp.PrivilegeCount = 1
    tp.Privileges[0].Luid = luid
    tp.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
    ctypes.set_last_error(0)
    res = advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
    last_err = ctypes.get_last_error()
    ok = bool(res) and (last_err == 0)
    return ok, ("" if ok else f"AdjustTokenPrivileges({priv_name}) res={bool(res)} err={last_err}")


def check_admin_and_privilege(force=False):
    global _PRIV_CHECKED, _HAS_PRIVILEGE, _HAS_QUOTA_PRIV, _IS_ADMIN, _PRIV_ERROR
    if not IS_WINDOWS:
        return False, False
    if _PRIV_CHECKED and not force:
        return _IS_ADMIN, _HAS_PRIVILEGE

    try:
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
        shell32.IsUserAnAdmin.argtypes = []
        shell32.IsUserAnAdmin.restype = wintypes.BOOL
        _IS_ADMIN = bool(shell32.IsUserAnAdmin())
    except Exception:
        _IS_ADMIN = False

    priv_ok, quota_ok, priv_err = False, False, ""
    h_token = ctypes.c_void_p()
    kernel32 = None
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_LUID)]
        advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
        advapi32.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_TOKEN_PRIVILEGES),
            wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p
        ]
        advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY, ctypes.byref(h_token)):
            priv_err = f"OpenProcessToken err={ctypes.get_last_error()}"
        else:
            priv_ok, priv_err = _enable_privilege(advapi32, h_token, "SeProfileSingleProcessPrivilege")
            quota_ok, _ = _enable_privilege(advapi32, h_token, "SeIncreaseQuotaPrivilege")
    except Exception as e:
        priv_ok = False
        priv_err = str(e)
    finally:
        if h_token.value and kernel32 is not None:
            try:
                kernel32.CloseHandle(h_token)
            except Exception:
                pass

    _HAS_PRIVILEGE = priv_ok
    _HAS_QUOTA_PRIV = quota_ok
    _PRIV_ERROR = priv_err
    _PRIV_CHECKED = True
    return _IS_ADMIN, _HAS_PRIVILEGE


def _get_kernel_pool_mb():
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.K32GetPerformanceInfo.argtypes = [ctypes.POINTER(_PERFORMANCE_INFORMATION), wintypes.DWORD]
        kernel32.K32GetPerformanceInfo.restype = wintypes.BOOL
        pi = _PERFORMANCE_INFORMATION()
        pi.cb = ctypes.sizeof(pi)
        if kernel32.K32GetPerformanceInfo(ctypes.byref(pi), pi.cb):
            pg_mb = float(pi.PageSize or 4096) / (1024.0 * 1024.0)
            return round(pi.KernelPaged * pg_mb, 1), round(pi.KernelNonpaged * pg_mb, 1)
    except Exception:
        pass
    return 0.0, 0.0


def get_memory_breakdown():
    if not IS_WINDOWS:
        return {
            'is_windows': False, 'is_admin': False, 'has_privilege': False, 'priv_error': '',
            'total_mb': 0.0, 'free_mb': 0.0, 'free_pct': 0.0, 'avail_mb': 0.0, 'avail_pct': 0.0,
            'standby_mb': 0.0, 'modified_mb': 0.0, 'paged_pool_mb': 0.0, 'nonpaged_pool_mb': 0.0,
            'used_pct': 0.0, 'exact_lists': False
        }

    is_adm, has_priv = check_admin_and_privilege(force=not _HAS_PRIVILEGE)
    total_mb, avail_mb, used_pct = 0.0, 0.0, 0.0
    try:
        import psutil
        vm = psutil.virtual_memory()
        total_mb = vm.total / (1024 * 1024)
        avail_mb = vm.available / (1024 * 1024)
        used_pct = float(vm.percent)
    except Exception:
        pass

    free_mb, standby_mb, modified_mb, exact = avail_mb, 0.0, 0.0, False
    if has_priv:
        try:
            ntdll = _bind_ntdll(ctypes.WinDLL('ntdll', use_last_error=True))
            info = _SYSTEM_MEMORY_LIST_INFORMATION()
            ret_len = wintypes.ULONG(0)
            status = ntdll.NtQuerySystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(ret_len))
            if status == 0:
                page_mb = _get_page_size() / (1024.0 * 1024.0)
                free_mb = (info.ZeroPageCount + info.FreePageCount) * page_mb
                standby_mb = sum(info.PageCountByPriority) * page_mb
                modified_mb = (info.ModifiedPageCount + info.ModifiedNoWritePageCount) * page_mb
                exact = True
        except Exception:
            pass

    paged_mb, nonpaged_mb = _get_kernel_pool_mb()
    free_pct = round((free_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
    avail_calc = (free_mb + standby_mb) if exact else avail_mb
    avail_pct = round((avail_calc / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
    return {
        'is_windows': True, 'is_admin': is_adm, 'has_privilege': has_priv, 'priv_error': _PRIV_ERROR,
        'exact_lists': exact, 'total_mb': round(total_mb, 1), 'free_mb': round(free_mb, 1),
        'free_pct': free_pct, 'avail_mb': round(avail_calc, 1), 'avail_pct': avail_pct,
        'standby_mb': round(standby_mb, 1), 'modified_mb': round(modified_mb, 1),
        'paged_pool_mb': paged_mb, 'nonpaged_pool_mb': nonpaged_mb, 'used_pct': round(used_pct, 1),
    }


def purge_windows_cache(flush_modified=False, flush_paged_pool=False):
    if not IS_WINDOWS:
        return False, "Доступно только на Windows", None

    _, has_priv = check_admin_and_privilege(force=True)
    if not has_priv:
        return False, "Недостаточно прав: запустите tbr от имени Администратора", None

    before = get_memory_breakdown()
    try:
        ntdll = _bind_ntdll(ctypes.WinDLL('ntdll', use_last_error=True))
        if flush_paged_pool:
            if _HAS_QUOTA_PRIV:
                sfci = _SYSTEM_FILECACHE_INFORMATION()
                sfci.MinimumWorkingSet = ctypes.c_size_t(-1).value
                sfci.MaximumWorkingSet = ctypes.c_size_t(-1).value
                ntdll.NtSetSystemInformation(_SYS_FILE_CACHE_INFO, ctypes.byref(sfci), ctypes.sizeof(sfci))
            cmd_ws = ctypes.c_int(_CMD_EMPTY_WORKING_SETS)
            ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_ws), ctypes.sizeof(cmd_ws))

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
    paged_delta = round(max(0.0, before['paged_pool_mb'] - after['paged_pool_mb']), 1)
    return True, "Очистка выполнена", {
        'before_free_mb': before['free_mb'], 'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'], 'standby_after_mb': after['standby_mb'],
        'paged_before_mb': before['paged_pool_mb'], 'paged_after_mb': after['paged_pool_mb'],
        'paged_freed_mb': paged_delta, 'freed_mb': freed_mb,
        'flushed_modified': bool(flush_modified), 'flushed_paged_pool': bool(flush_paged_pool),
    }


def request_uac_elevation():
    _, has_priv = check_admin_and_privilege(force=True)
    return _uac_elevate(has_privilege=has_priv)
```

#### `core/system/win_cache_ctrl.py`
```python
<<<<<<< SEARCH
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
=======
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
>>>>>>> REPLACE
<<<<<<< SEARCH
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
=======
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
>>>>>>> REPLACE
<<<<<<< SEARCH
                    conn.execute("INSERT OR IGNORE INTO win_cache_settings (id) VALUES (1)")
            except Exception as e:
=======
                    conn.execute("INSERT OR IGNORE INTO win_cache_settings (id) VALUES (1)")
                    cols = {r['name'] for r in conn.execute("PRAGMA table_info(win_cache_settings)").fetchall()}
                    if 'flush_paged_pool' not in cols:
                        conn.execute("ALTER TABLE win_cache_settings ADD COLUMN flush_paged_pool INTEGER NOT NULL DEFAULT 0")
            except Exception as e:
>>>>>>> REPLACE
<<<<<<< SEARCH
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
=======
        cd = max(60, min(3600, int(data.get('cooldown_sec', 300) or 300)))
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
>>>>>>> REPLACE
<<<<<<< SEARCH
        return {
            'memory': mem, 'settings': st, 'freed_24h_mb': freed_24h,
            'last_clean_fmt': last_str, 'last_event': last_ev,
            'history': hist, 'qb_advisor': self.get_qb_memory_advisor(),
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
=======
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
>>>>>>> REPLACE
```

#### `web/routes/win_cache_bp.py`
```python
<<<<<<< SEARCH
    override_flush = d.get('flush_modified') if 'flush_modified' in d else None
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg, res = win_cache_ctrl.execute_clean(trigger_type='manual', details='Ручная очистка из панели', actor=actor, override_flush=override_flush)
=======
    override_flush = d.get('flush_modified') if 'flush_modified' in d else None
    override_paged = d.get('flush_paged_pool') if 'flush_paged_pool' in d else None
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg, res = win_cache_ctrl.execute_clean(trigger_type='manual', details='Ручная очистка из панели', actor=actor, override_flush=override_flush, override_paged=override_paged)
>>>>>>> REPLACE
```

#### `web/templates/partials/tab_win_cache.html`
```html
<<<<<<< SEARCH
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
                <div class="tuner-field grow-1"><span class="lbl-micro">Порог чистой RAM (&lt; %)</span><input id="wc-min-free" type="number" min="2" max="60" step="1" class="form-control tuner-num-input" value="12"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Мин. кэш Standby (МБ)</span><input id="wc-min-sb" type="number" min="128" max="65536" step="128" class="form-control tuner-num-input" value="1024"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Пауза (60..3600с)</span><input id="wc-cooldown" type="number" min="60" max="3600" step="30" class="form-control tuner-num-input" value="300"></div>
            </div>
            <label class="row-gap pointer lbl-xs" style="color:var(--warning);">
                <input id="wc-flush-mod" type="checkbox">
                <span>Сбрасывать кэш записи (Modified) перед очисткой <b>(при частых срабатываниях увеличивает нагрузку на HDD!)</b></span>
            </label>
        </div>
=======
        <div class="tuner-telemetry-grid mb-10">
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Чистая свободная RAM</div><div id="wc-free-val" class="val-sm accent-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Доступно (Free + Standby)</div><div id="wc-avail-val" class="val-sm">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Кэш чтения (Standby)</div><div id="wc-standby-val" class="val-sm blue-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Очередь записи (Modified)</div><div id="wc-mod-val" class="val-sm orange-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Выгружаемый пул (Paged)</div><div id="wc-paged-val" class="val-sm">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Освобождено за 24ч</div><div id="wc-24h-val" class="val-sm purple-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Последняя очистка</div><div id="wc-last-val" class="val-sm" style="font-size:12px;">—</div></div>
        </div>

        <div id="wc-loop-warn" class="card hidden mb-10" style="background:rgba(243,156,18,0.12); border:1px solid var(--warning); color:#f39c12; padding:7px 10px; font-size:12px;">
            ⚠️ Порог чистой RAM выше всего доступного объёма (Free+Standby). Включён анти-луп 30 мин — снизьте порог до 1–3% или повысьте Мин. Standby.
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
                <div class="tuner-field grow-1"><span class="lbl-micro">Порог чистой RAM (&lt; %)</span><input id="wc-min-free" type="number" min="2" max="60" step="1" class="form-control tuner-num-input" value="12"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Мин. кэш Standby (МБ)</span><input id="wc-min-sb" type="number" min="128" max="65536" step="128" class="form-control tuner-num-input" value="1024"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Пауза (60..3600с)</span><input id="wc-cooldown" type="number" min="60" max="3600" step="30" class="form-control tuner-num-input" value="300"></div>
            </div>
            <label class="row-gap pointer lbl-xs mb-6" style="color:var(--warning);">
                <input id="wc-flush-mod" type="checkbox">
                <span>Сбрасывать кэш записи (Modified) перед очисткой <b>(при частых срабатываниях увеличивает нагрузку на HDD!)</b></span>
            </label>
            <label class="row-gap pointer lbl-xs" style="color:var(--info);">
                <input id="wc-flush-paged" type="checkbox">
                <span>Сбрасывать системный кэш и выгружаемый пул (Working Sets / Paged Pool) перед очисткой Standby</span>
            </label>
        </div>
>>>>>>> REPLACE
```

#### `web/static/win_cache_ui.js`
```javascript
<<<<<<< SEARCH
        document.getElementById('wc-free-val').textContent = mem.exact_lists ? `${_fmtMbOrGb(mem.free_mb)} (${mem.free_pct}%)` : `~${_fmtMbOrGb(mem.free_mb)} (avail)`;
        document.getElementById('wc-standby-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.standby_mb) : 'нужны права Адм.';
        document.getElementById('wc-mod-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.modified_mb) : 'нужны права Адм.';
        document.getElementById('wc-24h-val').textContent = _fmtMbOrGb(d.freed_24h_mb || 0);
        document.getElementById('wc-last-val').textContent = d.last_clean_fmt || '—';
=======
        document.getElementById('wc-free-val').textContent = mem.exact_lists ? `${_fmtMbOrGb(mem.free_mb)} (${mem.free_pct}%)` : `~${_fmtMbOrGb(mem.free_mb)} (avail)`;
        const avEl = document.getElementById('wc-avail-val');
        if (avEl) avEl.textContent = `${_fmtMbOrGb(mem.avail_mb)} (${mem.avail_pct ?? 0}%)`;
        document.getElementById('wc-standby-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.standby_mb) : 'нужны права Адм.';
        document.getElementById('wc-mod-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.modified_mb) : 'нужны права Адм.';
        const pgEl = document.getElementById('wc-paged-val');
        if (pgEl) pgEl.textContent = mem.paged_pool_mb ? _fmtMbOrGb(mem.paged_pool_mb) : '—';
        document.getElementById('wc-24h-val').textContent = _fmtMbOrGb(d.freed_24h_mb || 0);
        document.getElementById('wc-last-val').textContent = d.last_clean_fmt || '—';
        document.getElementById('wc-loop-warn')?.classList.toggle('hidden', !d.unachievable_warn);
>>>>>>> REPLACE
<<<<<<< SEARCH
            document.getElementById('wc-cooldown').value = st.cooldown_sec ?? 300;
            document.getElementById('wc-flush-mod').checked = Boolean(st.flush_modified);
        }
=======
            document.getElementById('wc-cooldown').value = st.cooldown_sec ?? 300;
            document.getElementById('wc-flush-mod').checked = Boolean(st.flush_modified);
            const fpChk = document.getElementById('wc-flush-paged');
            if (fpChk) fpChk.checked = Boolean(st.flush_paged_pool);
        }
>>>>>>> REPLACE
<<<<<<< SEARCH
            cooldown_sec: parseInt(document.getElementById('wc-cooldown').value) || 300,
            flush_modified: document.getElementById('wc-flush-mod').checked
        };
=======
            cooldown_sec: parseInt(document.getElementById('wc-cooldown').value) || 300,
            flush_modified: document.getElementById('wc-flush-mod').checked,
            flush_paged_pool: document.getElementById('wc-flush-paged')?.checked || false
        };
>>>>>>> REPLACE
<<<<<<< SEARCH
async function cleanWinCacheNow() {
    const flushMod = document.getElementById('wc-flush-mod').checked, btn = document.getElementById('wc-btn-clean-now');
    if (btn) btn.disabled = true;
    try {
        const res = await api('/api/win_cache/clean', 'POST', { flush_modified: flushMod });
=======
async function cleanWinCacheNow() {
    const flushMod = document.getElementById('wc-flush-mod').checked;
    const flushPaged = document.getElementById('wc-flush-paged')?.checked || false;
    const btn = document.getElementById('wc-btn-clean-now');
    if (btn) btn.disabled = true;
    try {
        const res = await api('/api/win_cache/clean', 'POST', { flush_modified: flushMod, flush_paged_pool: flushPaged });
>>>>>>> REPLACE
```

#### `v`
```python
<<<<<<< SEARCH
    "core/system/win_cache_api.py", "core/system/win_cache_ctrl.py", "core/autopilot/turbo_recheck.py",
=======
    "core/system/win_uac.py", "core/system/win_cache_api.py", "core/system/win_cache_ctrl.py", "core/autopilot/turbo_recheck.py",
>>>>>>> REPLACE
```