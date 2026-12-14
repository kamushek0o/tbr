# core/rainmeter/rainmeter_fonts.py
import os
import urllib.request
from utils.helpers import APP_DATA_DIR, write_error_log

FONTS_CACHE_DIR = os.path.join(APP_DATA_DIR, "fonts_cache")
os.makedirs(FONTS_CACHE_DIR, exist_ok=True)

AVAILABLE_FONTS_CATALOG = [
    {'name': 'Segoe UI', 'label': 'Segoe UI (System)', 'web': False, 'files': ('segoeui.ttf', 'seguisb.ttf')},
    {'name': 'Arial', 'label': 'Arial', 'web': False, 'files': ('arial.ttf', 'arialbd.ttf')},
    {'name': 'Verdana', 'label': 'Verdana', 'web': False, 'files': ('verdana.ttf', 'verdanab.ttf')},
    {'name': 'Tahoma', 'label': 'Tahoma', 'web': False, 'files': ('tahoma.ttf', 'tahomabd.ttf')},
    {'name': 'Trebuchet MS', 'label': 'Trebuchet MS', 'web': False, 'files': ('trebuc.ttf', 'trebucbd.ttf')},
    {'name': 'Impact', 'label': 'Impact', 'web': False, 'files': ('impact.ttf',)},
    {'name': 'Georgia', 'label': 'Georgia', 'web': False, 'files': ('georgia.ttf', 'georgiab.ttf')},
    {'name': 'Times New Roman', 'label': 'Times New Roman', 'web': False, 'files': ('times.ttf', 'timesbd.ttf')},
    {'name': 'Comic Sans MS', 'label': 'Comic Sans MS', 'web': False, 'files': ('comic.ttf', 'comicbd.ttf')},
    {'name': 'Consolas', 'label': 'Consolas (Mono)', 'web': False, 'files': ('consola.ttf', 'consolab.ttf')},
    {'name': 'Courier New', 'label': 'Courier New', 'web': False, 'files': ('cour.ttf', 'courbd.ttf')},
    {'name': 'Inter', 'label': 'Inter (Google)', 'web': True, 'file': 'Inter.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf'},
    {'name': 'Roboto', 'label': 'Roboto (Google)', 'web': True, 'file': 'Roboto.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/roboto/Roboto%5Bwdth%2Cwght%5D.ttf'},
    {'name': 'Open Sans', 'label': 'Open Sans (Google)', 'web': True, 'file': 'OpenSans.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/opensans/OpenSans%5Bwdth%2Cwght%5D.ttf'},
    {'name': 'Montserrat', 'label': 'Montserrat (Google)', 'web': True, 'file': 'Montserrat.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf'},
    {'name': 'JetBrains Mono', 'label': 'JetBrains Mono (Google)', 'web': True, 'file': 'JetBrainsMono.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf'},
    {'name': 'Fira Code', 'label': 'Fira Code (Google)', 'web': True, 'file': 'FiraCode.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/firacode/FiraCode%5Bwght%5D.ttf'},
    {'name': 'Ubuntu', 'label': 'Ubuntu (Google)', 'web': True, 'file': 'Ubuntu.ttf', 'url': 'https://raw.githubusercontent.com/google/fonts/main/ofl/ubuntu/Ubuntu-Regular.ttf'},
]


def list_available_fonts():
    return AVAILABLE_FONTS_CATALOG


def _download_google_font(font_meta):
    url = font_meta.get('url')
    fname = font_meta.get('file') or f"{font_meta['name']}.ttf"
    if not url:
        return None
    dst = os.path.join(FONTS_CACHE_DIR, fname)
    if os.path.isfile(dst) and os.path.getsize(dst) > 1024:
        with open(dst, 'rb') as f:
            return fname, f.read()
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'tbr-pro-fonts/4.4'})
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            data = resp.read()
            if len(data) > 1024:
                tmp = dst + '.tmp'
                with open(tmp, 'wb') as f:
                    f.write(data)
                os.replace(tmp, dst)
                return fname, data
    except Exception as e:
        write_error_log(f"download font {font_meta['name']}", e)
    return None


def collect_font_bytes(font_name):
    meta = next((f for f in AVAILABLE_FONTS_CATALOG if f['name'].lower() == str(font_name).lower()), None)
    if not meta:
        meta = AVAILABLE_FONTS_CATALOG[0]

    cached_f = os.path.join(FONTS_CACHE_DIR, meta.get('file', f"{meta['name']}.ttf"))
    if os.path.isfile(cached_f):
        try:
            with open(cached_f, 'rb') as f:
                return os.path.basename(cached_f), f.read()
        except Exception:
            pass

    if meta.get('web'):
        res = _download_google_font(meta)
        if res:
            return res

    if os.name == 'nt':
        fonts_dir = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
        for fname in meta.get('files', ()):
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
    return True, f'Шрифт {fname} готов в @Resources\\Fonts'
