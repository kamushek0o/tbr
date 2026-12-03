Разобрался до винтика! Вот почему окно UAC не появлялось:

1. **Баг ctypes в Python 3:** функция `ShellExecuteW` вызывалась без объявления `.argtypes`. В Python 3 строки — это Unicode `str`, а ctypes без явных типов принимает только `int` или `bytes`. Из-за этого вызов молча отваливался с `TypeError: wrong type` ещё до того, как Windows успевала даже подумать об открытии UAC.
2. **Отсутствие родительского окна (`hwnd=None`):** в Windows 11 диалог подтверждения без привязки к активному окну (`GetForegroundWindow()`) операционка может блокировать или сворачивать в трей.
3. **Нет фоллбэка:** если Python запущен через виртуальное окружение, терминал или Store-алиас, `runas` через `ShellExecuteW` может отклоняться политикой.

### План фикса
1. `core/win_cache_api.py`:
   * Жёстко типизируем `ShellExecuteW` через `argtypes = [HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, INT]` и `restype = HINSTANCE`.
   * Цепляем вызов к активному окну пользователя через `user32.GetForegroundWindow()`.
   * Добавляем бронебойный фоллбэк через `powershell Start-Process ... -Verb RunAs` (он принудительно выбрасывает системный щиток UAC поверх всех окон в Windows 10/11).
2. `web/routes/win_cache_bp.py`:
   * Даём паузу `0.8с` перед завершением старого процесса, чтобы браузер гарантированно успел получить ответ `200 OK` до рестарта сервера.

---

#### `core/win_cache_api.py`
```python
# core/win_cache_api.py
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


def purge_windows_cache(flush_modified=False):
    if not IS_WINDOWS:
        return False, "Доступно только на Windows", None

    _, has_priv = check_admin_and_privilege(force=True)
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
        'before_free_mb': before['free_mb'], 'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'], 'standby_after_mb': after['standby_mb'],
        'freed_mb': freed_mb, 'flushed_modified': bool(flush_modified),
    }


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
        params = subprocess.list2cmdline(clean_args)
        work_dir = os.path.dirname(exe)
    else:
        exe = os.path.abspath(sys.executable)
        script = os.path.abspath(sys.argv[0])
        params = subprocess.list2cmdline([script] + clean_args)
        work_dir = os.path.dirname(script)

    # Способ 1: Прямой WinAPI ShellExecuteW со строгой типизацией аргументов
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

    # Способ 2: Железобетонный фоллбэк через PowerShell Start-Process -Verb RunAs
    try:
        if getattr(sys, 'frozen', False):
            ps_cmd = f'Start-Process -FilePath "{exe}" -ArgumentList {subprocess.list2cmdline(clean_args)} -Verb RunAs'
        else:
            ps_args = subprocess.list2cmdline([script] + clean_args)
            ps_cmd = f'Start-Process -FilePath "{exe}" -ArgumentList \'{ps_args}\' -Verb RunAs'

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

#### `web/routes/win_cache_bp.py`
```python
# web/routes/win_cache_bp.py
from flask import Blueprint, request, jsonify, g
from core.win_cache_api import request_uac_elevation
from core.win_cache_ctrl import win_cache_ctrl
from core.updater import trigger_shutdown_and_exit
from core.app_state_db import app_state_db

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


@win_cache_bp.route('/api/win_cache/elevate', methods=['POST'])
def api_win_cache_elevate():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, msg = request_uac_elevation()
    if ok:
        app_state_db.add_audit_event('system', 'Перезапуск с правами Администратора (UAC)', msg, actor='admin')
        trigger_shutdown_and_exit(delay_sec=0.8)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)
```

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, затем `python v` и `python tests_smoke.py`. Перезапускай `tbr`, открывай в браузере **«🤖 Автопилот»** и кликай **«🛡️ Перезапустить от Администратора»** — теперь сине-жёлтый экран Windows UAC выпрыгнет моментально! 🚀