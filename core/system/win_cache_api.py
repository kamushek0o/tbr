# core/system/win_cache_api.py
import os
import sys
import ctypes
import subprocess
from utils.helpers import write_error_log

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
            ("dwAllocationGranularity", wintypes.DWORD), ("wProcessorLevel", wintypes.WORD),
            ("wProcessorRevision", wintypes.WORD),
        ]

    class _SYSTEM_MEMORY_LIST_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("ZeroPageCount", ctypes.c_size_t), ("FreePageCount", ctypes.c_size_t),
            ("ModifiedPageCount", ctypes.c_size_t), ("ModifiedNoWritePageCount", ctypes.c_size_t),
            ("BadPageCount", ctypes.c_size_t), ("PageCountByPriority", ctypes.c_size_t * 8),
            ("RepurposedPagesByPriority", ctypes.c_size_t * 8), ("ModifiedPageCountPageFile", ctypes.c_size_t),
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


def check_admin_and_privilege(force=False):
    global _PRIV_CHECKED, _HAS_PRIVILEGE, _IS_ADMIN, _PRIV_ERROR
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

    priv_ok = False
    priv_err = ""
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
            luid = _LUID()
            if not advapi32.LookupPrivilegeValueW(None, "SeProfileSingleProcessPrivilege", ctypes.byref(luid)):
                priv_err = f"LookupPrivilegeValueW err={ctypes.get_last_error()}"
            else:
                tp = _TOKEN_PRIVILEGES()
                tp.PrivilegeCount = 1
                tp.Privileges[0].Luid = luid
                tp.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
                ctypes.set_last_error(0)
                res = advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
                last_err = ctypes.get_last_error()
                priv_ok = bool(res) and (last_err == 0)
                if not priv_ok:
                    priv_err = f"AdjustTokenPrivileges res={bool(res)} err={last_err}"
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
    _PRIV_ERROR = priv_err
    _PRIV_CHECKED = True
    return _IS_ADMIN, _HAS_PRIVILEGE


def get_memory_breakdown():
    if not IS_WINDOWS:
        return {
            'is_windows': False, 'is_admin': False, 'has_privilege': False,
            'total_mb': 0.0, 'free_mb': 0.0, 'free_pct': 0.0,
            'standby_mb': 0.0, 'modified_mb': 0.0, 'used_pct': 0.0, 'exact_lists': False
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

    free_pct = round((free_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
    return {
        'is_windows': True, 'is_admin': is_adm, 'has_privilege': has_priv, 'priv_error': _PRIV_ERROR,
        'exact_lists': exact, 'total_mb': round(total_mb, 1), 'free_mb': round(free_mb, 1),
        'free_pct': free_pct, 'standby_mb': round(standby_mb, 1),
        'modified_mb': round(modified_mb, 1), 'used_pct': round(used_pct, 1),
    }


def purge_windows_cache(flush_modified=False):
    if not IS_WINDOWS:
        return False, "Доступно только на Windows", None

    _, has_priv = check_admin_and_privilege(force=True)
    if not has_priv:
        return False, "Недостаточно прав: запустите tbr от имени Администратора", None

    before = get_memory_breakdown()
    try:
        ntdll = _bind_ntdll(ctypes.WinDLL('ntdll', use_last_error=True))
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
        'before_free_mb': before['free_mb'], 'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'], 'standby_after_mb': after['standby_mb'],
        'freed_mb': freed_mb, 'flushed_modified': bool(flush_modified),
    }


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def request_uac_elevation():
    """Запрашивает окно Windows UAC и перезапускает текущий tbr с правами Администратора."""
    if not IS_WINDOWS:
        return False, "Доступно только на Windows"

    _, has_priv = check_admin_and_privilege(force=True)
    if has_priv:
        return False, "Приложение уже запущено с правами Администратора"

    clean_args = [a for a in sys.argv[1:] if a != '--wait-restart'] + ['--wait-restart']
    if getattr(sys, 'frozen', False):
        exe = os.path.abspath(sys.executable)
        arg_list = clean_args
        params = subprocess.list2cmdline(arg_list)
        work_dir = os.path.dirname(exe)
    else:
        exe = os.path.abspath(sys.executable)
        script = os.path.abspath(sys.argv[0])
        arg_list = [script] + clean_args
        params = subprocess.list2cmdline(arg_list)
        work_dir = os.path.dirname(script)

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
