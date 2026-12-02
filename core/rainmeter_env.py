# core/rainmeter_env.py
import os
import json
import shutil
import tempfile
import subprocess
import urllib.request
from core.version import get_app_version
from utils.helpers import write_error_log

RAINMETER_SITE = "https://www.rainmeter.net/"
RAINMETER_RELEASES = "https://github.com/rainmeter/rainmeter/releases"
RAINMETER_API_LATEST = "https://api.github.com/repos/rainmeter/rainmeter/releases/latest"

_FONT_FILE_MAP = {
    'Segoe UI': ('seguisb.ttf', 'segoeui.ttf'),
    'Consolas': ('consola.ttf', 'consolab.ttf'),
    'Arial': ('arial.ttf',),
    'Verdana': ('verdana.ttf',),
    'Tahoma': ('tahoma.ttf',),
}


def find_rainmeter_exe():
    if os.name != 'nt':
        return ''
    cands = [
        os.path.expandvars(r"%ProgramFiles%\Rainmeter\Rainmeter.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Rainmeter\Rainmeter.exe"),
        os.path.expandvars(r"%LocalAppData%\Programs\Rainmeter\Rainmeter.exe"),
    ]
    for p in cands:
        if p and os.path.isfile(p):
            return p

    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (r"SOFTWARE\Rainmeter", r"SOFTWARE\WOW6432Node\Rainmeter"):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        exe = os.path.join(str(val), "Rainmeter.exe")
                        if os.path.isfile(exe):
                            return exe
                except OSError:
                    pass
    except Exception:
        pass
    return ''


def is_rainmeter_running():
    if os.name != 'nt':
        return False
    try:
        import psutil
        for p in psutil.process_iter(['name']):
            if (p.info.get('name') or '').lower() == 'rainmeter.exe':
                return True
    except Exception:
        pass
    return False


def get_rainmeter_skins_dir():
    """Сначала читает SkinPath из %APPDATA%\\Rainmeter\\Rainmeter.ini, иначе Documents / OneDrive\\Documents."""
    if os.name != 'nt':
        return ''
    ini_p = os.path.join(os.environ.get('APPDATA', ''), 'Rainmeter', 'Rainmeter.ini')
    if os.path.isfile(ini_p):
        try:
            with open(ini_p, 'r', encoding='utf-8-sig', errors='ignore') as f:
                for line in f:
                    s = line.strip()
                    if s.lower().startswith('skinpath='):
                        sp = os.path.expandvars(s.split('=', 1)[1].strip().strip('"'))
                        if sp:
                            return os.path.normpath(sp)
        except Exception:
            pass

    home = os.path.expanduser('~')
    candidates = [
        os.path.join(home, 'Documents', 'Rainmeter', 'Skins'),
        os.path.join(home, 'OneDrive', 'Documents', 'Rainmeter', 'Skins'),
        os.path.join(home, 'OneDrive', 'Документы', 'Rainmeter', 'Skins'),
    ]
    onedrive_env = os.environ.get('OneDrive', '').strip()
    if onedrive_env:
        candidates.append(os.path.join(onedrive_env, 'Documents', 'Rainmeter', 'Skins'))
        candidates.append(os.path.join(onedrive_env, 'Документы', 'Rainmeter', 'Skins'))

    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            raw_d, _ = winreg.QueryValueEx(k, "Personal")
            reg_docs = os.path.expandvars(str(raw_d))
            if reg_docs:
                candidates.insert(1, os.path.join(reg_docs, 'Rainmeter', 'Skins'))
    except Exception:
        pass

    for c in candidates:
        if os.path.isdir(c):
            return os.path.normpath(c)
    return os.path.normpath(candidates[0])


def collect_font_bytes(font_name):
    if os.name != 'nt':
        return None, None
    fonts_dir = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    for fname in _FONT_FILE_MAP.get(font_name, ()):
        fp = os.path.join(fonts_dir, fname)
        if os.path.isfile(fp):
            try:
                with open(fp, 'rb') as f:
                    return fname, f.read()
            except Exception:
                pass
    return None, None


def ensure_skin_fonts(skin_dir, font_name='Segoe UI'):
    if not skin_dir:
        return False, 'Папка скина не определена'
    fonts_dir = os.path.join(skin_dir, '@Resources', 'Fonts')
    os.makedirs(fonts_dir, exist_ok=True)
    fname, raw = collect_font_bytes(font_name)
    if not fname or not raw:
        return True, 'Используется системный шрифт'
    dst = os.path.join(fonts_dir, fname)
    tmp = dst + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(raw)
    os.replace(tmp, dst)
    return True, f'Шрифт {fname} скопирован в @Resources\\Fonts'


def check_rainmeter_env():
    if os.name != 'nt':
        return {
            'is_windows': False, 'local_supported': False,
            'rainmeter_installed': False, 'rainmeter_running': False,
            'rainmeter_exe': '', 'skins_dir': '', 'skins_dir_exists': False,
            'skin_installed': False, 'fonts_ok': False,
            'site_url': RAINMETER_SITE, 'releases_url': RAINMETER_RELEASES,
            'message': 'Локальная установка недоступна (сервер работает в Linux/Docker), можно скачать .rmskin для Windows-ПК.'
        }

    rm_exe = find_rainmeter_exe()
    skins_dir = get_rainmeter_skins_dir()
    tbr_skin_dir = os.path.join(skins_dir, 'tbrPRO') if skins_dir else ''
    skin_ini = os.path.join(tbr_skin_dir, 'tbrPRO.ini') if tbr_skin_dir else ''
    fonts_dir = os.path.join(tbr_skin_dir, '@Resources', 'Fonts') if tbr_skin_dir else ''
    fonts_ok = os.path.isdir(fonts_dir) and any(f.lower().endswith('.ttf') for f in os.listdir(fonts_dir))

    return {
        'is_windows': True, 'local_supported': True,
        'rainmeter_installed': bool(rm_exe), 'rainmeter_running': is_rainmeter_running(),
        'rainmeter_exe': rm_exe, 'skins_dir': skins_dir,
        'skins_dir_exists': bool(skins_dir and os.path.isdir(skins_dir)),
        'skin_installed': bool(skin_ini and os.path.isfile(skin_ini)),
        'fonts_ok': fonts_ok, 'site_url': RAINMETER_SITE, 'releases_url': RAINMETER_RELEASES,
        'message': 'Rainmeter найден и готов к установке скина' if rm_exe else 'Rainmeter не установлен на этом ПК'
    }


def download_rainmeter_installer():
    if os.name != 'nt':
        return {'success': False, 'error': 'Скачивание .exe инсталлятора доступно только на Windows'}
    cur_ver = get_app_version()
    try:
        req = urllib.request.Request(
            RAINMETER_API_LATEST,
            headers={'User-Agent': f'tbr-pro/{cur_ver}', 'Accept': 'application/vnd.github+json'}
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            rel = json.loads(resp.read().decode('utf-8'))
        assets = rel.get('assets') or []
        exe_asset = next((a for a in assets if str(a.get('name', '')).lower().endswith('.exe')), None)
        if not exe_asset:
            return {'success': False, 'error': 'В последнем релизе Rainmeter на GitHub не найден .exe'}

        dl_dir = os.path.join(os.path.expanduser('~'), 'Downloads')
        if not os.path.isdir(dl_dir):
            dl_dir = tempfile.gettempdir()
        fname = os.path.basename(str(exe_asset.get('name') or 'Rainmeter-Installer.exe'))
        dst = os.path.join(dl_dir, fname)
        tmp = dst + '.tmp'

        dl_req = urllib.request.Request(exe_asset['browser_download_url'], headers={'User-Agent': f'tbr-pro/{cur_ver}'})
        with urllib.request.urlopen(dl_req, timeout=60.0) as r, open(tmp, 'wb') as out:
            shutil.copyfileobj(r, out, length=65536)
        os.replace(tmp, dst)
        return {'success': True, 'path': dst, 'version': str(rel.get('tag_name') or ''), 'filename': fname}
    except Exception as e:
        write_error_log('download_rainmeter_installer', e)
        return {'success': False, 'error': f'Ошибка загрузки Rainmeter: {e}'}


def launch_rainmeter_installer(exe_path):
    if os.name != 'nt':
        return False, 'Доступно только на Windows'
    ap = os.path.abspath(str(exe_path or '').strip())
    base = os.path.basename(ap).lower()
    if not os.path.isfile(ap) or not (base.startswith('rainmeter') and base.endswith('.exe')):
        return False, 'Файл установщика Rainmeter не найден'
    try:
        os.startfile(ap)
        return True, f'Запущен установщик {os.path.basename(ap)}'
    except Exception as e:
        return False, str(e)


def refresh_rainmeter_cli(rm_exe):
    if os.name != 'nt' or not rm_exe or not os.path.isfile(rm_exe) or not is_rainmeter_running():
        return False
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.Popen([rm_exe, '!RefreshApp'], creationflags=flags)
        subprocess.Popen([rm_exe, '!ActivateConfig', 'tbrPRO', 'tbrPRO.ini'], creationflags=flags)
        return True
    except Exception:
        return False
