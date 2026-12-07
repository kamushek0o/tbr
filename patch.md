Нашёл! В `core/system/win_cache_api.py` **64-битный баг `ctypes` (у тебя Python 3.14 x64!)**:

У `GetCurrentProcess()`, `OpenProcessToken()`, `LookupPrivilegeValueW()`, `AdjustTokenPrivileges()`, `CloseHandle()`, `NtQuerySystemInformation()` и `NtSetSystemInformation()` **не заданы `.argtypes` и `.restype`**:
- `GetCurrentProcess()` без `restype = wintypes.HANDLE` возвращает 32-битный `c_int(-1)` вместо 64-битного `HANDLE`;
- `OpenProcessToken()` без `argtypes` получает обрезанный 32-битный хэндл (`0x00000000FFFFFFFF` вместо `0xFFFFFFFFFFFFFFFF`) и валится;
- Плюс `_PRIV_CHECKED` кэшировался навечно, а UI при `is_admin=True, has_privilege=False` всё равно писал «Нет прав Админа» без кода ошибки Win32.

### План
1. В `core/system/win_cache_api.py` прописываем строгие 64-битные `.argtypes` и `.restype` на все вызовы `kernel32`, `advapi32`, `shell32`, `ntdll` + сохраняем точный Win32 `priv_error` для диагностики.
2. В `web/static/win_cache_ui.js` показываем реальный статус (`is_admin` + `priv_error`, если привилегия урезана политикой), а в `elevateToAdmin()` даём серверу 2.2с на выход перед поллингом `/api/version`.

---

#### `core/system/win_cache_api.py`
```python
<<<<<<< SEARCH
_PRIV_CHECKED = False
_HAS_PRIVILEGE = False
_IS_ADMIN = False
=======
_PRIV_CHECKED = False
_HAS_PRIVILEGE = False
_IS_ADMIN = False
_PRIV_ERROR = ""
>>>>>>> REPLACE
<<<<<<< SEARCH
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
                priv_ok = bool(res) and (ctypes.get_last_error() == 0)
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
=======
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
>>>>>>> REPLACE
<<<<<<< SEARCH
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

    free_mb, standby_mb, modified_mb, exact = avail_mb, 0.0, 0.0, False
    if has_priv:
        try:
            ntdll = ctypes.WinDLL('ntdll', use_last_error=True)
            info = _SYSTEM_MEMORY_LIST_INFORMATION()
            ret_len = ctypes.c_ulong(0)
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
        'is_windows': True, 'is_admin': is_adm, 'has_privilege': has_priv, 'exact_lists': exact,
        'total_mb': round(total_mb, 1), 'free_mb': round(free_mb, 1), 'free_pct': free_pct,
        'standby_mb': round(standby_mb, 1), 'modified_mb': round(modified_mb, 1), 'used_pct': round(used_pct, 1),
    }
=======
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
>>>>>>> REPLACE
<<<<<<< SEARCH
    try:
        ntdll = ctypes.WinDLL('ntdll', use_last_error=True)
        if flush_modified:
            cmd_mod = ctypes.c_int(_CMD_FLUSH_MODIFIED)
            st_mod = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_mod), ctypes.sizeof(cmd_mod))
            if st_mod != 0:
                return False, f"Ошибка сброса Modified List (NTSTATUS=0x{st_mod & 0xFFFFFFFF:08X})", None

        cmd_sb = ctypes.c_int(_CMD_PURGE_STANDBY)
        st_sb = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_sb), ctypes.sizeof(cmd_sb))
=======
    try:
        ntdll = _bind_ntdll(ctypes.WinDLL('ntdll', use_last_error=True))
        if flush_modified:
            cmd_mod = ctypes.c_int(_CMD_FLUSH_MODIFIED)
            st_mod = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_mod), ctypes.sizeof(cmd_mod))
            if st_mod != 0:
                return False, f"Ошибка сброса Modified List (NTSTATUS=0x{st_mod & 0xFFFFFFFF:08X})", None

        cmd_sb = ctypes.c_int(_CMD_PURGE_STANDBY)
        st_sb = ntdll.NtSetSystemInformation(_SYS_MEMORY_LIST_INFO, ctypes.byref(cmd_sb), ctypes.sizeof(cmd_sb))
>>>>>>> REPLACE
```

#### `web/static/win_cache_ui.js`
```javascript
<<<<<<< SEARCH
        const hasPriv = Boolean(mem.has_privilege);
        document.getElementById('wc-admin-warn')?.classList.toggle('hidden', hasPriv);
        document.getElementById('wc-btn-clean-now').disabled = !hasPriv;
        if (badge) { badge.className = hasPriv ? 'badge badge-up' : 'badge badge-stall'; badge.textContent = hasPriv ? '🟢 Права Администратора OK' : '⚠️ Нет прав Админа'; }
=======
        const hasPriv = Boolean(mem.has_privilege);
        const isAdm = Boolean(mem.is_admin);
        const warnBox = document.getElementById('wc-admin-warn');
        warnBox?.classList.toggle('hidden', hasPriv);
        if (!hasPriv && isAdm && warnBox) {
            const msgEl = warnBox.querySelector('span');
            if (msgEl) msgEl.innerHTML = `⚠️ Процесс уже Администратор, но не выдана привилегия <code>SeProfileSingleProcessPrivilege</code> (${escapeHtml(mem.priv_error || 'err')}).`;
            document.getElementById('wc-btn-elevate')?.classList.add('hidden');
        } else {
            document.getElementById('wc-btn-elevate')?.classList.remove('hidden');
        }
        document.getElementById('wc-btn-clean-now').disabled = !hasPriv;
        if (badge) {
            badge.className = hasPriv ? 'badge badge-up' : 'badge badge-stall';
            badge.textContent = hasPriv ? '🟢 Права Администратора OK' : (isAdm ? '⚠️ Админ без SeProfile' : '⚠️ Нет прав Админа');
        }
>>>>>>> REPLACE
<<<<<<< SEARCH
        if (btn) btn.textContent = '🔄 Перезапуск tbr...';
        const poll = setInterval(async () => {
            try {
                const r = await fetch('/api/version');
                if (r.ok) { clearInterval(poll); window.location.reload(); }
            } catch (_) {}
        }, 1200);
=======
        if (btn) btn.textContent = '🔄 Перезапуск tbr...';
        setTimeout(() => {
            const poll = setInterval(async () => {
                try {
                    const r = await fetch('/api/version');
                    if (r.ok) { clearInterval(poll); window.location.reload(); }
                } catch (_) {}
            }, 1200);
        }, 2200);
>>>>>>> REPLACE
```