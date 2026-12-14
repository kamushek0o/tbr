# core/system/win_cache_api.py
import os
import ctypes
import threading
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
_PRIV_LOCK = threading.Lock()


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
    with _PRIV_LOCK:
        return _check_admin_and_privilege_locked(force=force)


def _check_admin_and_privilege_locked(force=False):
    global _PRIV_CHECKED, _HAS_PRIVILEGE, _HAS_QUOTA_PRIV, _IS_ADMIN, _PRIV_ERROR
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
