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
