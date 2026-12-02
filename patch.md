Понял, погнали прикручивать живой двойной график (`Dual Histogram`) и фиксить пути установки Rainmeter.

### План
1. `core/desktop_snapshot.py` — добавляем чистые числовые поля без единиц (`up_mbps`, `dl_mbps`, `up_mbs`, `dl_mbs`, `channel_cap_mbps`, `channel_cap_mbs`, `disk_used_pct`) в снимок RAM.
2. `core/rainmeter_env.py` — правим порядок поиска папки скинов: сначала `SkinPath` из `%APPDATA%\Rainmeter\Rainmeter.ini`, затем `%USERPROFILE%\Documents\Rainmeter\Skins` и OneDrive (`OneDrive\Documents\Rainmeter\Skins` / `OneDrive\Документы\Rainmeter\Skins`).
3. `core/rainmeter_gen.py` — настраиваем `Meter=Histogram` с двумя потоками (`MeasureName` + `MeasureName2`, `BothColor`), фиксированной шкалой `MaxValue` от потолка канала (`AutoScale=0`), фоновой сеткой на `Shape`, шкалами `Bar` и сохранением в `utf-8-sig` строго в `Skins\tbrPRO\tbrPRO.ini`.
4. `web/routes/rainmeter_bp.py` — выводим новые чистые поля в плоском JSON `/api/widget/desktop` в строгом порядке для `WebParser`.
5. `web/templates/partials/tab_rainmeter.html` & `web/static/rainmeter_ui.js` — добавляем настройки графика (показ Up+DL, режим `Только отдача` / `Отдача + Загрузка`, высота `40–120 px`, цвета линий, прозрачность заливки, сетка) с мгновенным SVG-превью.

---

#### `core/desktop_snapshot.py`
```python
# core/desktop_snapshot.py
import time
import threading
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.private_vault import get_hidden_hashes

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_SNAPSHOT = {
    'qb_status': 'waiting',
    'qb_port': 0,
    'up_mbs': 0.0,
    'dl_mbs': 0.0,
    'up_mbps': 0.0,
    'dl_mbps': 0.0,
    'up_speed_mbs': 0.0,
    'dl_speed_mbs': 0.0,
    'up_speed_mbps': 0.0,
    'dl_speed_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init,
    'channel_cap_mbs': round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2),
    'channel_pct': 0.0,
    'disk_path': '—',
    'disk_free_gb': 0.0,
    'disk_total_gb': 0.0,
    'disk_free_pct': 0.0,
    'disk_used_pct': 0.0,
    'tuner_mode': 'off',
    'tuner_mode_name': 'Выключен',
    'tuner_slots': 0,
    'alert_level': 'ok',
    'alert_text': 'Ожидание...',
    'top1_name': '—', 'top1_mbs': 0.0, 'top1_mbps': 0.0,
    'top2_name': '—', 'top2_mbs': 0.0, 'top2_mbps': 0.0,
    'top3_name': '—', 'top3_mbs': 0.0, 'top3_mbps': 0.0,
    'updated_ts': 0,
}


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port):
    up_bps = int((tr or {}).get('up_info_speed') or 0)
    dl_bps = int((tr or {}).get('dl_info_speed') or 0)
    up_mbs = round(up_bps / (1024 * 1024), 2)
    dl_mbs = round(dl_bps / (1024 * 1024), 2)
    up_mbps = round((up_bps * 8) / 1_000_000.0, 1)
    dl_mbps = round((dl_bps * 8) / 1_000_000.0, 1)
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_mbs = round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    disk = get_monitored_disk_info(live)
    free_b = int(disk.get('free_bytes') or 0)
    tot_b = int(disk.get('total_bytes') or 0)
    free_gb = round(free_b / (1024 ** 3), 1)
    tot_gb = round(tot_b / (1024 ** 3), 1)
    free_pct = round((free_b / tot_b) * 100.0, 1) if tot_b > 0 else 0.0
    used_pct = round(max(0.0, 100.0 - free_pct), 1) if tot_b > 0 else 0.0

    t_mode = (tuner_st or {}).get('mode', 'off')
    if t_mode == 'off' or t_mode not in (profiles_map or {}):
        t_name = 'Выключен'
        t_slots = int(((tuner_st or {}).get('baseline') or {}).get('max_uploads') or 0)
    else:
        p_obj = profiles_map[t_mode]
        t_name = str(p_obj.get('name') or t_mode)
        t_slots = int(((tuner_st or {}).get('current_limits') or {}).get('max_uploads') or 0)

    min_disk_gib = float(cfg.getint('Alert_Disk_Min_GiB', 0) or 0)
    if not qb_up:
        qb_st, al_lvl, al_txt = 'offline', 'crit', 'qBittorrent не отвечает'
    elif min_disk_gib > 0 and tot_b > 0 and free_gb < min_disk_gib:
        qb_st, al_lvl, al_txt = 'online', 'warn', f'Мало места: {free_gb} GiB'
    else:
        qb_st, al_lvl, al_txt = 'online', 'ok', 'OK'

    hidden = get_hidden_hashes(live) if live else set()
    visible_active = [
        v for h, v in (live or {}).items()
        if h.lower() not in hidden and int(v.get('upspeed') or 0) > 0
    ]
    visible_active.sort(key=lambda x: int(x.get('upspeed') or 0), reverse=True)

    tops = []
    for i in range(3):
        if i < len(visible_active):
            t_item = visible_active[i]
            sp = int(t_item.get('upspeed') or 0)
            nm = str(t_item.get('name') or '—').replace('"', "'")[:34]
            tops.append((nm, round(sp / (1024 * 1024), 2), round((sp * 8) / 1_000_000.0, 1)))
        else:
            tops.append(('—', 0.0, 0.0))

    snap = {
        'qb_status': qb_st,
        'qb_port': int(port or 0),
        'up_mbs': up_mbs,
        'dl_mbs': dl_mbs,
        'up_mbps': up_mbps,
        'dl_mbps': dl_mbps,
        'up_speed_mbs': up_mbs,
        'dl_speed_mbs': dl_mbs,
        'up_speed_mbps': up_mbps,
        'dl_speed_mbps': dl_mbps,
        'channel_cap_mbps': cap_mbps,
        'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '—'),
        'disk_free_gb': free_gb,
        'disk_total_gb': tot_gb,
        'disk_free_pct': free_pct,
        'disk_used_pct': used_pct,
        'tuner_mode': t_mode,
        'tuner_mode_name': t_name,
        'tuner_slots': t_slots,
        'alert_level': al_lvl,
        'alert_text': al_txt,
        'top1_name': tops[0][0], 'top1_mbs': tops[0][1], 'top1_mbps': tops[0][2],
        'top2_name': tops[1][0], 'top2_mbs': tops[1][1], 'top2_mbps': tops[1][2],
        'top3_name': tops[2][0], 'top3_mbs': tops[2][1], 'top3_mbps': tops[2][2],
        'updated_ts': int(time.time()),
    }
    with _LOCK:
        _SNAPSHOT.update(snap)


def get_desktop_snapshot():
    with _LOCK:
        return dict(_SNAPSHOT)
```

---

#### `core/rainmeter_env.py`
```python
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
```

---

#### `core/rainmeter_gen.py`
```python
# core/rainmeter_gen.py
import os
import io
import json
import struct
import zipfile
from copy import deepcopy
from utils.config import cfg
from core.version import get_app_version
from core.rainmeter_env import (
    get_rainmeter_skins_dir, find_rainmeter_exe,
    collect_font_bytes, ensure_skin_fonts, refresh_rainmeter_cli
)

DEFAULT_RM_CONFIG = {
    'layout': 'standard',        # compact | standard | radar
    'speed_unit': 'mbs',         # mbs | mbps
    'show_speed': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_graph': True,
    'show_top3': True,
    'graph_mode': 'up_dl',       # up | up_dl
    'graph_height': 56,          # 40..120
    'graph_up_color': '#2ECC71',
    'graph_dl_color': '#3498DB',
    'graph_opacity': 75,         # 10..100
    'graph_grid': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',
    'bg_color': '#1A1A20',
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'bg_opacity': 88,
    'frosted_glass': True,
    'border_radius': 12,
    'padding': 12,
    'font_name': 'Segoe UI',
    'font_size': 10,
    'poll_sec': 2,
    'enable_controls': False,
    'server_url': ''
}


def get_saved_rm_config():
    res = deepcopy(DEFAULT_RM_CONFIG)
    raw = cfg.get('Rainmeter_Config_JSON', '').strip()
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                res.update(d)
        except Exception:
            pass
    return res


def save_rm_config(patch):
    cur = get_saved_rm_config()
    if isinstance(patch, dict):
        for k in DEFAULT_RM_CONFIG:
            if k in patch:
                cur[k] = patch[k]
    cur['bg_opacity'] = max(0, min(100, int(cur.get('bg_opacity', 88) or 0)))
    cur['graph_opacity'] = max(10, min(100, int(cur.get('graph_opacity', 75) or 75)))
    cur['graph_height'] = max(40, min(120, int(cur.get('graph_height', 56) or 56)))
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_size'] = max(8, min(18, int(cur.get('font_size', 10) or 10)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    cur['disk_warn_gb'] = max(0, min(10000, int(cur.get('disk_warn_gb', 20) or 0)))
    if cur.get('graph_mode') not in ('up', 'up_dl'):
        cur['graph_mode'] = 'up_dl'
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


def _hex_to_rgb_tuple(hex_col, fallback=(26, 26, 32)):
    h = str(hex_col or '').strip().lstrip('#')
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _rgb_str(tup):
    return f"{tup[0]},{tup[1]},{tup[2]}"


def generate_rainmeter_ini(rm_cfg, server_url, api_token):
    c = dict(DEFAULT_RM_CONFIG)
    c.update(rm_cfg or {})
    layout = c['layout'] if c['layout'] in ('compact', 'standard', 'radar') else 'standard'
    is_mbps = (c['speed_unit'] == 'mbps')
    unit_lbl = 'Mbit/s' if is_mbps else 'MiB/s'
    sp_suf = 'mbps' if is_mbps else 'mbs'

    w = 270 if layout == 'compact' else (310 if layout == 'standard' else 340)
    pad, rad, fs = int(c['padding']), int(c['border_radius']), int(c['font_size'])
    bg_alpha = int(round((int(c['bg_opacity']) / 100.0) * 255))
    gr_alpha = int(round((int(c['graph_opacity']) / 100.0) * 255))
    gr_h = int(c['graph_height'])
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_def = cap_mbps if is_mbps else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    bg_rgb = _rgb_str(_hex_to_rgb_tuple(c['bg_color'], (26, 26, 32)))
    txt_rgb = _rgb_str(_hex_to_rgb_tuple(c['text_color'], (255, 255, 255)))
    acc_rgb = _rgb_str(_hex_to_rgb_tuple(c['accent_color'], (46, 204, 113)))
    up_t = _hex_to_rgb_tuple(c['graph_up_color'], (46, 204, 113))
    dl_t = _hex_to_rgb_tuple(c['graph_dl_color'], (52, 152, 219))
    both_t = ((up_t[0] + dl_t[0]) // 2, (up_t[1] + dl_t[1]) // 2, (up_t[2] + dl_t[2]) // 2)

    lines = ["[Rainmeter]", "Update=1000", "AccurateText=1", "DynamicWindowSize=1"]
    if c.get('frosted_glass'):
        lines += ["Blur=1", f"BlurRegion=2,0,0,{w},#CURRENTCONFIGHEIGHT#,{rad}"]

    lines += [
        "", "[Variables]",
        f"ServerURL={server_url.rstrip('/')}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs}",
        f"SkinW={w}", f"Pad={pad}", f"Radius={rad}", f"GraphH={gr_h}", f"ChannelCap={cap_def}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"PollSec={int(c['poll_sec'])}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop", "Header=Authorization: Bearer #ApiToken#", "UpdateRate=#PollSec#",
        f'RegExp=(?siU)"qb_status":\\s*"([^"]*)".*?"up_{sp_suf}":\\s*([0-9.]+).*?"dl_{sp_suf}":\\s*([0-9.]+).*?"channel_cap_{sp_suf}":\\s*([0-9.]+).*?"channel_pct":\\s*([0-9.]+).*?"disk_path":\\s*"([^"]*)".*?"disk_free_gb":\\s*([0-9.]+).*?"disk_used_pct":\\s*([0-9.]+).*?"tuner_mode_name":\\s*"([^"]*)".*?"tuner_slots":\\s*([0-9]+).*?"alert_text":\\s*"([^"]*)".*?"top1_name":\\s*"([^"]*)".*?"top1_{sp_suf}":\\s*([0-9.]+).*?"top2_name":\\s*"([^"]*)".*?"top2_{sp_suf}":\\s*([0-9.]+).*?"top3_name":\\s*"([^"]*)".*?"top3_{sp_suf}":\\s*([0-9.]+)',
        "",
        "[MeasureQbStatus]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=1",
        "[MeasureCap]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=4",
        "[MeasureUp]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=2", "MinValue=0", "MaxValue=([MeasureCap] > 0 ? [MeasureCap] : #ChannelCap#)", "DynamicVariables=1",
        "[MeasureDl]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=3", "MinValue=0", "MaxValue=([MeasureCap] > 0 ? [MeasureCap] : #ChannelCap#)", "DynamicVariables=1",
        "[MeasureChanPct]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=5", "MinValue=0", "MaxValue=100",
        "[MeasureDiskPath]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=6",
        "[MeasureDiskFree]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=7",
        "[MeasureDiskUsedPct]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=8", "MinValue=0", "MaxValue=100",
        "[MeasureTunerName]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=9",
        "[MeasureTunerSlots]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=10",
        "[MeasureAlert]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=11",
        "[MeasureTop1Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=12",
        "[MeasureTop1Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=13",
        "[MeasureTop2Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=14",
        "[MeasureTop2Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=15",
        "[MeasureTop3Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=16",
        "[MeasureTop3Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=17",
        "", "[StyleText]", "FontFace=#FontName#", "FontSize=#FontSize#", "FontColor=#TxtCol#", "AntiAlias=1",
        "", "[MeterBg]", "Meter=Shape",
        "Shape=Rectangle 0,0,#SkinW#,(#CURRENTCONFIGHEIGHT#),#Radius# | Fill Color #BgCol# | StrokeWidth 1 | Stroke Color 255,255,255,30",
        "DynamicVariables=1",
        "", "[MeterTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=#Pad#",
        f"Text=tbr PRO v{get_app_version()}", "FontColor=#AccCol#", "FontWeight=700", 'LeftMouseUpAction=["#ServerURL#"]',
    ]

    if c.get('show_qb_status', True) and layout != 'compact':
        lines += ["[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText", "X=(#SkinW#-#Pad#)", "Y=#Pad#", "StringAlign=Right", "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlert", "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}"]
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=8R", "MeasureName=MeasureUp", f"Text=UP: %1 {unit_lbl}", "FontColor=#UpGraphCol#", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "X=(#SkinW#-#Pad#)", "Y=0r", "StringAlign=Right", "MeasureName=MeasureDl", f"Text=DL: %1 {unit_lbl}", f"FontColor={_rgb_str(dl_t)},255",
        ]
    if c.get('show_channel_bar', True) and layout != 'compact':
        lines += [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R", "MeasureName=MeasureChanPct", "Text=Канал: %1%", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=5", "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]
    if c.get('show_disk', True):
        lines += [
            "[MeterDisk]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R", "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree", "Text=Диск %1 свободно %2 GiB", "FontColor=230,126,34,255",
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsedPct", "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=4", "BarOrientation=Horizontal", "BarColor=230,126,34,255", "SolidColor=255,255,255,25",
        ]
    if c.get('show_tuner', True) and layout != 'compact':
        lines += ["[MeterTuner]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R", "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots", "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}"]

    if c.get('show_graph', True):
        bg_lines = ["[MeterGraphBg]", "Meter=Shape", "X=#Pad#", "Y=8R", "Shape=Rectangle 0,0,(#SkinW#-#Pad#*2),#GraphH#,4 | Fill Color 0,0,0,75 | StrokeWidth 0"]
        if c.get('graph_grid', True):
            bg_lines += [
                "Shape2=Line 0,(#GraphH#*0.25),(#SkinW#-#Pad#*2),(#GraphH#*0.25) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                "Shape3=Line 0,(#GraphH#*0.50),(#SkinW#-#Pad#*2),(#GraphH#*0.50) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                "Shape4=Line 0,(#GraphH#*0.75),(#SkinW#-#Pad#*2),(#GraphH#*0.75) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            ]
        lines += bg_lines + ["[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp"]
        if c.get('graph_mode', 'up_dl') == 'up_dl':
            lines += ["MeasureName2=MeasureDl", "SecondaryColor=#DlGraphCol#", "BothColor=#BothGraphCol#"]
        lines += ["X=0r", "Y=0r", "W=(#SkinW#-#Pad#*2)", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]

    if c.get('show_top3', True) and layout == 'radar':
        for i in (1, 2, 3):
            lines += [f"[MeterTop{i}]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", f"Y={'6R' if i == 1 else '2R'}", "W=(#SkinW#-#Pad#*2)", "ClipString=1", f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Spd", f"Text={i}. %1 (%2 {unit_lbl})", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#"]

    lines += ["[MeterBottomPad]", "Meter=String", "X=#Pad#", "Y=#Pad#", "H=1", "Text= "]
    return "\r\n".join(lines) + "\r\n"


def install_rainmeter_local(rm_cfg, server_url, api_token):
    if os.name != 'nt':
        return False, 'Локальная установка доступна только на Windows'
    skins_dir = get_rainmeter_skins_dir()
    if not skins_dir:
        return False, 'Папка скинов Rainmeter не найдена'

    skin_dir = os.path.join(skins_dir, 'tbrPRO')
    os.makedirs(skin_dir, exist_ok=True)
    ensure_skin_fonts(skin_dir, rm_cfg.get('font_name', 'Segoe UI'))

    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    ini_path = os.path.join(skin_dir, 'tbrPRO.ini')
    tmp_path = ini_path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(ini_text.encode('utf-8-sig'))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, ini_path)

    rm_exe = find_rainmeter_exe()
    refreshed = refresh_rainmeter_cli(rm_exe)
    msg = f"Скин установлен в {ini_path}" + (" и активирован в Rainmeter!" if refreshed else " (запустите Rainmeter и обновите скины).")
    return True, msg


def build_rmskin_bytes(rm_cfg, server_url, api_token):
    ver = get_app_version()
    rmskin_ini = f"[rmskin]\r\nName=tbrPRO\r\nAuthor=tbr PRO\r\nVersion={ver}\r\nMinimumRainmeter=4.5.0\r\nLoadType=Skin\r\nLoad=tbrPRO\\tbrPRO.ini\r\n"
    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    font_fname, font_bytes = collect_font_bytes(rm_cfg.get('font_name', 'Segoe UI'))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('RMSKIN.ini', rmskin_ini.encode('utf-8-sig'))
        zf.writestr('Skins/tbrPRO/tbrPRO.ini', ini_text.encode('utf-8-sig'))
        if font_fname and font_bytes:
            zf.writestr(f'Skins/tbrPRO/@Resources/Fonts/{font_fname}', font_bytes)

    zip_bytes = buf.getvalue()
    footer = struct.pack('<Q', len(zip_bytes)) + b'\x00' + b'RMSKIN\x00'
    return zip_bytes + footer, f"tbrPRO_{ver}.rmskin"
```

---

#### `web/routes/rainmeter_bp.py`
```python
# web/routes/rainmeter_bp.py
import os
import json
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from core.desktop_snapshot import get_desktop_snapshot
from core.profiles_db import profiles_db
from core.rainmeter_env import (
    check_rainmeter_env, download_rainmeter_installer,
    launch_rainmeter_installer, ensure_skin_fonts
)
from core.rainmeter_gen import (
    get_saved_rm_config, save_rm_config,
    install_rainmeter_local, build_rmskin_bytes
)
from core.app_state_db import app_state_db

rainmeter_bp = Blueprint('rainmeter_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


def _get_safe_viewer_token():
    """Возвращает read-only API-токен уровня viewer (при отсутствии создаёт профиль Rainmeter Viewer)."""
    profs = profiles_db.list_profiles()
    viewer = next((p for p in profs if p.get('role') == 'viewer' and p.get('api_token')), None)
    if viewer:
        return viewer['api_token'], viewer.get('name', 'Viewer')
    pid, _, api_tok, _ = profiles_db.create_profile('Rainmeter Viewer', 'viewer', login='rainmeter_viewer')
    if pid and api_tok:
        return api_tok, 'Rainmeter Viewer'
    return '', ''


def _resolve_server_url(cfg_obj):
    u = str(cfg_obj.get('server_url') or '').strip().rstrip('/')
    if u.startswith(('http://', 'https://')):
        return u
    return request.host_url.rstrip('/')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    """Плоский JSON-эндпоинт для Rainmeter WebParser + Histogram: читает строго из RAM."""
    snap = get_desktop_snapshot()
    ordered_keys = (
        'qb_status', 'up_mbs', 'dl_mbs', 'up_mbps', 'dl_mbps',
        'channel_cap_mbs', 'channel_cap_mbps', 'channel_pct',
        'disk_path', 'disk_free_gb', 'disk_used_pct', 'tuner_mode_name',
        'tuner_slots', 'alert_text', 'top1_name', 'top1_mbs', 'top1_mbps',
        'top2_name', 'top2_mbs', 'top2_mbps', 'top3_name', 'top3_mbs', 'top3_mbps',
        'up_speed_mbs', 'dl_speed_mbs', 'up_speed_mbps', 'dl_speed_mbps',
        'qb_port', 'disk_total_gb', 'disk_free_pct', 'tuner_mode', 'alert_level', 'updated_ts'
    )
    ordered = {k: snap.get(k) for k in ordered_keys}
    return Response(json.dumps(ordered, ensure_ascii=False), mimetype='application/json', headers={'Cache-Control': 'no-store'})


@rainmeter_bp.route('/api/rainmeter/status')
def api_rainmeter_status():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    _, viewer_name = _get_safe_viewer_token()
    return jsonify({
        'env': check_rainmeter_env(),
        'config': get_saved_rm_config(),
        'viewer_profile_name': viewer_name
    })


@rainmeter_bp.route('/api/rainmeter/config', methods=['POST'])
def api_rainmeter_config():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    saved = save_rm_config(d)
    return jsonify({'success': True, 'config': saved})


@rainmeter_bp.route('/api/rainmeter/prepare', methods=['POST'])
def api_rainmeter_prepare():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    env = check_rainmeter_env()
    if not env.get('local_supported'):
        return jsonify({'success': False, 'env': env, 'error': env.get('message')})

    rm_cfg = get_saved_rm_config()
    actions = []
    downloaded = None

    if env.get('skins_dir'):
        tbr_dir = os.path.join(env['skins_dir'], 'tbrPRO')
        ok_f, msg_f = ensure_skin_fonts(tbr_dir, rm_cfg.get('font_name', 'Segoe UI'))
        if ok_f:
            actions.append(msg_f)

    if not env.get('rainmeter_installed'):
        dl = download_rainmeter_installer()
        if dl.get('success'):
            downloaded = dl
            actions.append(f"Скачан установщик Rainmeter {dl.get('version')}: {dl.get('path')}")
        else:
            return jsonify({'success': False, 'env': env, 'error': dl.get('error'), 'actions': actions}), 400

    return jsonify({'success': True, 'env': check_rainmeter_env(), 'actions': actions, 'downloaded': downloaded})


@rainmeter_bp.route('/api/rainmeter/launch_installer', methods=['POST'])
def api_rainmeter_launch_installer():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    path = (request.get_json(silent=True) or {}).get('path', '')
    ok, msg = launch_rainmeter_installer(path)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)


@rainmeter_bp.route('/api/rainmeter/install', methods=['POST'])
def api_rainmeter_install():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    rm_cfg = save_rm_config(d) if d else get_saved_rm_config()
    token, _ = _get_safe_viewer_token()
    ok, msg = install_rainmeter_local(rm_cfg, _resolve_server_url(rm_cfg), token)
    if ok:
        app_state_db.add_audit_event('system', 'Установка Rainmeter скина', msg, actor='admin')
    return jsonify({'success': ok, 'message': msg, 'env': check_rainmeter_env()}), (200 if ok else 400)


@rainmeter_bp.route('/api/rainmeter/download_rmskin')
def api_rainmeter_download_rmskin():
    if _not_admin():
        return "Только для Admin", 403
    rm_cfg = get_saved_rm_config()
    token, _ = _get_safe_viewer_token()
    raw_bytes, fname = build_rmskin_bytes(rm_cfg, _resolve_server_url(rm_cfg), token)
    return Response(
        raw_bytes,
        mimetype='application/octet-stream',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}"}
    )
```

---

#### `web/templates/partials/tab_rainmeter.html`
```html
<!-- Конструктор десктопного виджета Rainmeter -->
<div class="card admin-only" id="rainmeter-card" style="grid-column: 1 / -1;">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🖥️ ВИДЖЕТ ДЛЯ РАБОЧЕГО СТОЛА (RAINMETER)</div>
            <span id="rm-env-badge" class="badge badge-pause">Проверка...</span>
            <span id="rm-viewer-badge" class="badge badge-dl" title="В конфиг вшивается только read-only токен Viewer">🔒 Токен: Viewer</span>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <button class="btn btn-secondary btn-xs" onclick="prepareRainmeterParts()">🔎 Проверить и скачать недостающие части</button>
            <button id="rm-btn-launch-inst" class="btn btn-xs hidden" onclick="launchRainmeterExe()">🚀 Запустить установщик</button>
            <button id="rm-btn-install" class="btn btn-xs" onclick="installRainmeterLocal()">⚡ Установить в Rainmeter</button>
            <button class="btn btn-secondary btn-xs" onclick="downloadRmskinPkg()">📦 Скачать .rmskin</button>
        </div>
    </div>

    <div id="rm-env-status-box" class="card mb-10" style="background:var(--bg-input); padding:8px 12px; font-size:12px;">
        Проверка окружения Rainmeter...
    </div>

    <div class="tuner-columns-grid">
        <!-- Левая колонка: Настройки конструктора -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">⚙️ МАКЕТ И МОДУЛИ</span>
                <button class="btn btn-xs" onclick="saveRainmeterCfg()">💾 Сохранить</button>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Макет размера</span>
                    <select id="rm-layout" class="form-control" onchange="onRmLayoutPresetChange()">
                        <option value="compact">Компактный (скорость + диск)</option>
                        <option value="standard">Стандартный (+ канал, qB, тюнер)</option>
                        <option value="radar">Расширенный («Сидбокс-радар» + график + Топ-3)</option>
                    </select>
                </div>
                <div class="tuner-field">
                    <span class="lbl-micro">Единицы скорости</span>
                    <select id="rm-speed-unit" class="form-control" onchange="onRmCfgChange()">
                        <option value="mbs">МБ/с (MiB/s)</option>
                        <option value="mbps">Мбит/с (Mbit/s)</option>
                    </select>
                </div>
            </div>

            <div class="row-wrap mb-8" style="gap:10px;">
                <label class="lbl-xs pointer"><input id="rm-show-speed" type="checkbox" checked onchange="onRmCfgChange()"> Скорость Up/DL</label>
                <label class="lbl-xs pointer"><input id="rm-show-chan" type="checkbox" checked onchange="onRmCfgChange()"> Полоса канала %</label>
                <label class="lbl-xs pointer"><input id="rm-show-disk" type="checkbox" checked onchange="onRmCfgChange()"> Место на диске</label>
                <label class="lbl-xs pointer"><input id="rm-show-qb" type="checkbox" checked onchange="onRmCfgChange()"> Статус qB и алерты</label>
                <label class="lbl-xs pointer"><input id="rm-show-tuner" type="checkbox" checked onchange="onRmCfgChange()"> Режим авто-тюнера</label>
                <label class="lbl-xs pointer"><input id="rm-show-top3" type="checkbox" checked onchange="onRmCfgChange()"> Топ-3 раздачи</label>
            </div>

            <div class="tuner-section-title">ГРАФИК СКОРОСТИ (HISTOGRAM)</div>
            <div class="tuner-box mb-8" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6" style="gap:8px;">
                    <label class="lbl-xs pointer"><input id="rm-show-graph" type="checkbox" checked onchange="onRmCfgChange()"> <b>Показывать график скорости (Up + DL)</b></label>
                    <label class="lbl-xs pointer"><input id="rm-graph-grid" type="checkbox" checked onchange="onRmCfgChange()"> Сетка фона</label>
                </div>
                <div class="tuner-fields-row mb-6">
                    <div class="tuner-field grow-1">
                        <span class="lbl-micro">Режим графика</span>
                        <select id="rm-graph-mode" class="form-control" onchange="onRmCfgChange()">
                            <option value="up_dl">Отдача + Загрузка (Up &amp; DL)</option>
                            <option value="up">Только отдача (Up)</option>
                        </select>
                    </div>
                    <div class="tuner-field grow-1">
                        <span class="lbl-micro">Высота графика: <b id="rm-graph-h-lbl">56 px</b></span>
                        <input id="rm-graph-h" type="range" min="40" max="120" value="56" oninput="onRmCfgChange()">
                    </div>
                </div>
                <div class="tuner-fields-row">
                    <div class="tuner-field"><span class="lbl-micro">Цвет Up</span><input id="rm-graph-up-col" type="color" class="form-control" style="height:30px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет DL</span><input id="rm-graph-dl-col" type="color" class="form-control" style="height:30px; padding:2px;" value="#3498DB" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field grow-1">
                        <span class="lbl-micro">Заливка под графиком: <b id="rm-graph-op-lbl">75%</b></span>
                        <input id="rm-graph-op" type="range" min="10" max="100" value="75" oninput="onRmCfgChange()">
                    </div>
                </div>
            </div>

            <div class="tuner-section-title">ВНЕШНИЙ ВИД И ПОВЕДЕНИЕ</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Цветовая схема</span>
                    <select id="rm-theme-mode" class="form-control" onchange="syncRmThemeMode()">
                        <option value="custom">Свои цвета</option>
                        <option value="sync">Синхронизировать с темой tbr</option>
                    </select>
                </div>
                <div class="tuner-field"><span class="lbl-micro">Фон</span><input id="rm-bg-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#1A1A20" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Текст</span><input id="rm-txt-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#FFFFFF" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Акцент</span><input id="rm-acc-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8 align-end">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Прозрачность фона: <b id="rm-opacity-lbl">88%</b></span>
                    <input id="rm-opacity" type="range" min="0" max="100" value="88" oninput="onRmCfgChange()">
                </div>
                <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:6px;">
                    <input id="rm-frosted" type="checkbox" checked onchange="onRmCfgChange()"> Матовое стекло (Win10/11)
                </label>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Скругление (px)</span><input id="rm-radius" type="number" min="0" max="30" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Отступы (px)</span><input id="rm-padding" type="number" min="4" max="32" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Шрифт (@Resources\Fonts)</span>
                    <select id="rm-font" class="form-control" onchange="onRmCfgChange()">
                        <option value="Segoe UI">Segoe UI</option>
                        <option value="Consolas">Consolas</option>
                        <option value="Arial">Arial</option>
                        <option value="Verdana">Verdana</option>
                        <option value="Tahoma">Tahoma</option>
                    </select>
                </div>
                <div class="tuner-field"><span class="lbl-micro">Размер</span><input id="rm-font-size" type="number" min="8" max="18" value="10" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Опрос (1..10 с)</span><input id="rm-poll-sec" type="number" min="1" max="10" value="2" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Порог диска (GiB)</span><input id="rm-disk-warn" type="number" min="0" value="20" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">URL сервера (пусто = авто)</span><input id="rm-server-url" class="form-control" placeholder="http://127.0.0.1:5000"></div>
            </div>

            <div style="border-top:1px dashed var(--border); padding-top:6px;">
                <label class="row-gap pointer lbl-xs">
                    <input id="rm-enable-controls" type="checkbox" onchange="onRmCfgChange()">
                    <span>Опционально: быстрые кнопки на виджете (выкл по умолчанию)</span>
                </label>
                <div id="rm-controls-warn" class="lbl-xs orange-txt hidden" style="margin-top:4px;">
                    ⚠️ Внимание: скин Rainmeter хранится открытым текстом в Documents — по умолчанию вшивается только read-only Viewer-токен.
                </div>
            </div>
        </div>

        <!-- Правая колонка: Живое предпросмотр-окно поверх обоев -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">🖼️ ЖИВОЕ ПРЕВЬЮ (РАБОЧИЙ СТОЛ)</span>
                <span class="lbl-xs muted-text">Обновляется мгновенно</span>
            </div>
            <div id="rm-preview-wallpaper" style="flex:1; min-height:310px; border-radius:8px; padding:18px; display:flex; align-items:center; justify-content:center; background: radial-gradient(circle at 20% 20%, #1e3a5f 0%, #0f172a 45%, #311042 100%); border:1px solid var(--border); overflow:hidden;">
                <div id="rm-preview-box" style="width:310px; border:1px solid rgba(255,255,255,0.14); transition:all 0.15s ease;"></div>
            </div>
        </div>
    </div>
</div>
```

---

#### `web/static/rainmeter_ui.js`
```javascript
// web/static/rainmeter_ui.js
let _rmLastInstallerPath = '';
let _rmLiveSnap = null;

async function loadRainmeterTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const [stRes, snapRes] = await Promise.all([api('/api/rainmeter/status'), api('/api/widget/desktop')]);
        if (snapRes.ok) _rmLiveSnap = await snapRes.json();
        if (!stRes.ok) return;
        const d = await stRes.json();
        _applyRmEnvStatus(d.env || {});
        _applyRmCfgToForm(d.config || {});
        if (d.viewer_profile_name) {
            const vb = document.getElementById('rm-viewer-badge');
            if (vb) vb.textContent = `🔒 Токен: ${d.viewer_profile_name} (Viewer)`;
        }
        renderRainmeterPreview();
    } catch (e) {}
}

function _applyRmEnvStatus(env) {
    const badge = document.getElementById('rm-env-badge');
    const box = document.getElementById('rm-env-status-box');
    const instBtn = document.getElementById('rm-btn-install');
    if (!badge || !box) return;

    if (!env.local_supported) {
        badge.className = 'badge badge-stall';
        badge.textContent = 'Linux / Docker';
        if (instBtn) instBtn.disabled = true;
        box.innerHTML = `ℹ️ ${escapeHtml(env.message)} <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">rainmeter.net</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
        return;
    }

    if (instBtn) instBtn.disabled = false;
    if (env.rainmeter_installed) {
        badge.className = 'badge badge-up';
        badge.textContent = env.rainmeter_running ? '🟢 Rainmeter запущен' : '🟡 Rainmeter установлен';
        box.innerHTML = `
            ✅ <b>Rainmeter найден:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br>
            <span class="lbl-xs muted-text">Папка скинов: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>
        `;
    } else {
        badge.className = 'badge badge-err';
        badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `
            ⚠️ <b>Rainmeter не установлен на этом ПК.</b> Нажмите <b>«Проверить и скачать недостающие части»</b> справа или скачайте вручную:
            <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">Официальный сайт</a> •
            <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>
        `;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };
    sv('rm-layout', c.layout || 'standard');
    sv('rm-speed-unit', c.speed_unit || 'mbs');
    sc('rm-show-speed', c.show_speed); sc('rm-show-chan', c.show_channel_bar);
    sc('rm-show-disk', c.show_disk); sc('rm-show-qb', c.show_qb_status);
    sc('rm-show-tuner', c.show_tuner); sc('rm-show-graph', c.show_graph);
    sc('rm-show-top3', c.show_top3); sc('rm-enable-controls', c.enable_controls);
    sv('rm-graph-mode', c.graph_mode || 'up_dl');
    sv('rm-graph-h', c.graph_height ?? 56);
    sv('rm-graph-up-col', c.graph_up_color || '#2ECC71');
    sv('rm-graph-dl-col', c.graph_dl_color || '#3498DB');
    sv('rm-graph-op', c.graph_opacity ?? 75);
    sc('rm-graph-grid', c.graph_grid !== false);
    sv('rm-theme-mode', c.theme_mode || 'custom');
    sv('rm-bg-color', c.bg_color || '#1A1A20');
    sv('rm-txt-color', c.text_color || '#FFFFFF');
    sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88);
    sc('rm-frosted', c.frosted_glass);
    sv('rm-radius', c.border_radius ?? 12);
    sv('rm-padding', c.padding ?? 12);
    sv('rm-font', c.font_name || 'Segoe UI');
    sv('rm-font-size', c.font_size ?? 10);
    sv('rm-poll-sec', c.poll_sec ?? 2);
    sv('rm-disk-warn', c.disk_warn_gb ?? 20);
    sv('rm-server-url', c.server_url || '');
    if (c.theme_mode === 'sync') syncRmThemeMode();
    onRmCfgChange();
}

function onRmLayoutPresetChange() {
    const lay = document.getElementById('rm-layout')?.value;
    const sc = (id, val) => { const e = document.getElementById(id); if (e) e.checked = val; };
    if (lay === 'compact') {
        sc('rm-show-chan', false); sc('rm-show-qb', false); sc('rm-show-tuner', false); sc('rm-show-graph', false); sc('rm-show-top3', false);
    } else if (lay === 'standard') {
        sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', false); sc('rm-show-top3', false);
    } else {
        sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', true); sc('rm-show-top3', true);
    }
    onRmCfgChange();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value;
    const gc = id => Boolean(document.getElementById(id)?.checked);
    return {
        layout: gv('rm-layout') || 'standard',
        speed_unit: gv('rm-speed-unit') || 'mbs',
        show_speed: gc('rm-show-speed'), show_channel_bar: gc('rm-show-chan'),
        show_disk: gc('rm-show-disk'), show_qb_status: gc('rm-show-qb'),
        show_tuner: gc('rm-show-tuner'), show_graph: gc('rm-show-graph'),
        show_top3: gc('rm-show-top3'), enable_controls: gc('rm-enable-controls'),
        graph_mode: gv('rm-graph-mode') || 'up_dl',
        graph_height: parseInt(gv('rm-graph-h')) || 56,
        graph_up_color: gv('rm-graph-up-col') || '#2ECC71',
        graph_dl_color: gv('rm-graph-dl-col') || '#3498DB',
        graph_opacity: parseInt(gv('rm-graph-op')) || 75,
        graph_grid: gc('rm-graph-grid'),
        theme_mode: gv('rm-theme-mode') || 'custom',
        bg_color: gv('rm-bg-color') || '#1A1A20',
        text_color: gv('rm-txt-color') || '#FFFFFF',
        accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: parseInt(gv('rm-opacity')) || 0,
        frosted_glass: gc('rm-frosted'),
        border_radius: parseInt(gv('rm-radius')) || 0,
        padding: parseInt(gv('rm-padding')) || 12,
        font_name: gv('rm-font') || 'Segoe UI',
        font_size: parseInt(gv('rm-font-size')) || 10,
        poll_sec: parseInt(gv('rm-poll-sec')) || 2,
        disk_warn_gb: parseInt(gv('rm-disk-warn')) || 20,
        server_url: (gv('rm-server-url') || '').trim()
    };
}

function syncRmThemeMode() {
    if (document.getElementById('rm-theme-mode')?.value === 'sync') {
        const cs = getComputedStyle(document.documentElement);
        const normHex = v => (/^#[0-9a-f]{6}$/i.test(v.trim()) ? v.trim() : null);
        const bg = normHex(cs.getPropertyValue('--bg-panel')), tx = normHex(cs.getPropertyValue('--text')), ac = normHex(cs.getPropertyValue('--accent'));
        if (bg) document.getElementById('rm-bg-color').value = bg;
        if (tx) document.getElementById('rm-txt-color').value = tx;
        if (ac) document.getElementById('rm-acc-color').value = ac;
    }
    onRmCfgChange();
}

function onRmCfgChange() {
    const setLbl = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setLbl('rm-opacity-lbl', `${document.getElementById('rm-opacity')?.value ?? 88}%`);
    setLbl('rm-graph-h-lbl', `${document.getElementById('rm-graph-h')?.value ?? 56} px`);
    setLbl('rm-graph-op-lbl', `${document.getElementById('rm-graph-op')?.value ?? 75}%`);
    document.getElementById('rm-controls-warn')?.classList.toggle('hidden', !document.getElementById('rm-enable-controls')?.checked);
    renderRainmeterPreview();
}

function _buildDualGraphSvg(c) {
    const h = c.graph_height, fillOp = (c.graph_opacity / 100).toFixed(2);
    const grid = c.graph_grid
        ? `<line x1="0" y1="${h*0.25}" x2="260" y2="${h*0.25}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.5}" x2="260" y2="${h*0.5}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.75}" x2="260" y2="${h*0.75}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/>`
        : '';
    const upPts = `0,${h*0.78} 35,${h*0.65} 70,${h*0.42} 105,${h*0.55} 140,${h*0.22} 175,${h*0.34} 210,${h*0.18} 260,${h*0.28}`;
    const dlPts = `0,${h*0.88} 35,${h*0.82} 70,${h*0.75} 105,${h*0.62} 140,${h*0.70} 175,${h*0.52} 210,${h*0.60} 260,${h*0.66}`;
    let paths = `<polygon points="0,${h} ${upPts} 260,${h}" fill="${c.graph_up_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_up_color}" stroke-width="2" points="${upPts}"/>`;
    if (c.graph_mode === 'up_dl') {
        paths += `<polygon points="0,${h} ${dlPts} 260,${h}" fill="${c.graph_dl_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_dl_color}" stroke-width="2" points="${dlPts}"/>`;
    }
    return `<svg viewBox="0 0 260 ${h}" preserveAspectRatio="none" style="width:100%; height:${h}px; background:rgba(0,0,0,0.3); border-radius:4px; margin-bottom:6px; display:block;">${grid}${paths}</svg>`;
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || {
        qb_status: 'online', up_mbs: 42.5, dl_mbs: 3.1, up_mbps: 356.5, dl_mbps: 26.0,
        channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64,
        tuner_mode_name: 'Производительность', tuner_slots: 48, alert_text: 'OK',
        top1_name: 'Ubuntu 24.04 LTS ISO', top1_mbs: 18.4, top1_mbps: 154.3,
        top2_name: 'Debian 12 Netinst', top2_mbs: 11.2, top2_mbps: 93.9,
        top3_name: 'Arch Linux x86_64', top3_mbs: 6.8, top3_mbps: 57.0
    };
    const isMbps = c.speed_unit === 'mbps', unit = isMbps ? 'Mbit/s' : 'MiB/s';
    const upVal = isMbps ? (s.up_mbps ?? s.up_speed_mbps) : (s.up_mbs ?? s.up_speed_mbs);
    const dlVal = isMbps ? (s.dl_mbps ?? s.dl_speed_mbps) : (s.dl_mbs ?? s.dl_speed_mbs);
    const rgb = typeof hexToRgb === 'function' ? hexToRgb(c.bg_color) : { r: 26, g: 26, b: 32 };
    const w = c.layout === 'compact' ? 270 : (c.layout === 'standard' ? 310 : 340);

    box.style.width = `${w}px`; box.style.padding = `${c.padding}px`;
    box.style.borderRadius = `${c.border_radius}px`;
    box.style.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${(c.bg_opacity / 100).toFixed(2)})`;
    box.style.color = c.text_color; box.style.fontFamily = `'${c.font_name}', sans-serif`;
    box.style.fontSize = `${c.font_size + 2}px`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';

    const warnDisk = s.disk_free_gb > 0 && s.disk_free_gb < c.disk_warn_gb;
    let html = `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.accent_color};">⚡ tbr PRO</b>` +
        (c.show_qb_status && c.layout !== 'compact' ? `<span style="font-size:${c.font_size}px; opacity:0.75;">${s.qb_status === 'offline' ? '🔴 offline' : '🟢 ' + escapeHtml(s.alert_text)}</span>` : '') + `</div>`;
    if (c.show_speed) html += `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.graph_up_color};">UP: ${upVal} ${unit}</b><span style="color:${c.graph_dl_color};">DL: ${dlVal} ${unit}</span></div>`;
    if (c.show_channel_bar && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75;">Канал: ${s.channel_pct}%</div><div style="height:5px; background:rgba(255,255,255,0.15); border-radius:3px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.channel_pct)}%; background:${c.accent_color}; border-radius:3px;"></div></div>`;
    if (c.show_disk) html += `<div style="font-size:${c.font_size}px; color:${warnDisk ? '#e74c3c' : '#e67e22'};">Диск ${escapeHtml(s.disk_path)} свободно ${s.disk_free_gb} GiB</div><div style="height:4px; background:rgba(255,255,255,0.12); border-radius:2px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.disk_used_pct)}%; background:${warnDisk ? '#e74c3c' : '#e67e22'}; border-radius:2px;"></div></div>`;
    if (c.show_tuner && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75; margin-bottom:6px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`;
    if (c.show_graph) html += _buildDualGraphSvg(c);
    if (c.show_top3 && c.layout === 'radar') {
        [1, 2, 3].forEach(i => {
            const nm = s[`top${i}_name`] || '—', sp = isMbps ? s[`top${i}_mbps`] : s[`top${i}_mbs`];
            html += `<div style="font-size:${c.font_size}px; opacity:0.78; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${i}. ${escapeHtml(nm)} (${sp} ${unit})</div>`;
        });
    }
    if (c.enable_controls) html += `<div class="row-gap" style="margin-top:6px;"><span class="badge badge-pause">⏸️ Пауза</span><span class="badge badge-up">▶️ Пуск</span></div>`;
    box.innerHTML = html;
}

async function saveRainmeterCfg() {
    const res = await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    if (res.ok) alert('✅ Настройки конструктора Rainmeter сохранены');
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box');
    if (box) box.innerHTML = '⏳ Проверка Rainmeter, шрифтов и загрузка недостающих компонентов...';
    const res = await api('/api/rainmeter/prepare', 'POST');
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    if (d.downloaded?.path) {
        _rmLastInstallerPath = d.downloaded.path;
        document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden');
    }
    if (!res.ok || !d.success) return alert(d.error || 'Ошибка подготовки Rainmeter');
    alert('✅ Проверка завершена:\n' + (d.actions || []).join('\n'));
}

async function launchRainmeterExe() {
    if (!_rmLastInstallerPath) return;
    const res = await api('/api/rainmeter/launch_installer', 'POST', { path: _rmLastInstallerPath });
    const d = await res.json();
    alert(d.message || d.error);
}

async function installRainmeterLocal() {
    const res = await api('/api/rainmeter/install', 'POST', _collectRmCfg());
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    alert(d.message || d.error);
}

async function downloadRmskinPkg() {
    await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    window.location.href = '/api/rainmeter/download_rmskin';
}
```

---

Кидай в `patch.md`, прогоняй `python apply_patch.py`, жми `Ctrl+F5` в браузере и нажимай **«⚡ Установить в Rainmeter»** (или скачивай `.rmskin`)!
Теперь `SkinPath` подтянется прямо из `%APPDATA%\Rainmeter\Rainmeter.ini` (с фоллбэком на OneDrive/Documents), `.ini` запишется в `utf-8-sig` на один уровень глубже `Skins\tbrPRO\tbrPRO.ini`, а на виджете заиграет живой двойной `Histogram` (`UP` + `DL` + цвет их пересечения) с фиксированной шкалой от потолка канала!