За дело, бро! Разворачиваем полную кастомизацию виджета Rainmeter уровня вкладки «Аналитика»: шрифты (18 штук с подкачкой Google Fonts), нативные двухцветные `LinearGradient`, логарифмическая шкала `log10` (рассчитываемая на бэкенде в Python без формул в скине), Топ-3..10 раздач, дирижёр порядка блоков с кнопками `↑`/`↓` и сохранение пресетов в `app_state.db`.

### План работ
1. **Безопасность и хранение пресетов (`web/security.py`, `core/rainmeter_presets.py`, `core/rainmeter_fonts.py`):**
   * Принимаем read-only `?token=...` и `X-API-Token` без редиректов на HTML (строгий 401 для `/api/*`).
   * Создаём модуль `core/rainmeter_presets.py` с CRUD пресетов в `app_state.db`.
   * Модуль `core/rainmeter_fonts.py` с каталогом на 18 шрифтов (системные, Comic Sans, Trebuchet, Impact, Georgia, Google Fonts) и кэшированием `.ttf`.
2. **Математика и RAM-срез (`core/desktop_snapshot.py`, `core/rainmeter_env.py`):**
   * Расширяем срез до 10 слотов (`top1..top10` + `other`), отдаём чистые `up_mib`/`dl_mib`/`up_mbps`/`dl_mbps` и форматированные скорости под выбранную точность (0, 1, 2 знака).
   * Вычисляем логарифмическую нормализацию `log10` (0..100) прямо в Python для 24ч столбиков и Топ-N.
   * В `core/rainmeter_env.py` делаем задержку 0.35с между `!RefreshApp` и `!ActivateConfig`.
3. **Генератор скина и шаблоны (`core/rainmeter_templates.py`, `core/rainmeter_gen.py`):**
   * Нативный `WebParser`: родитель без RegExp, дочерние меры с простым `(?m)^ключ=([^\r\n]*)`, готовые числовые `MaxValue`.
   * Нативные градиенты Rainmeter Shape (`Fill LinearGradient ...`).
   * Динамический расчёт X/Y для 1-колоночной и 2-колоночной сетки (240–600 px) по пользовательскому списку порядка блоков.
4. **Маршруты, UI и превью (`web/routes/rainmeter_bp.py`, `web/templates/partials/tab_rainmeter.html`, `web/static/rainmeter_ui.js`, `v`):**
   * Роуты пресетов и докачки шрифтов; полный интерфейс с 1-клик темами, ползунками градиентов, порядком блоков и живым Live Preview.

---

#### `core/rainmeter_fonts.py`
```python
# core/rainmeter_fonts.py
import os
import urllib.request
from utils.helpers import APP_DATA_DIR, write_error_log

FONTS_CACHE_DIR = os.path.join(APP_DATA_DIR, "fonts_cache")
os.makedirs(FONTS_CACHE_DIR, exist_ok=True)

AVAILABLE_FONTS_CATALOG = [
    {'name': 'Segoe UI', 'label': 'Segoe UI (System)', 'web': False, 'files': ('seguisb.ttf', 'segoeui.ttf')},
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
                with open(dst, 'wb') as f:
                    f.write(data)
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
```

#### `core/rainmeter_presets.py`
```python
# core/rainmeter_presets.py
import json
import time
from core.app_state_db import app_state_db
from utils.helpers import write_error_log


def _ensure_table():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS rainmeter_presets (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        config_json TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                """)
                conn.commit()
        except Exception as e:
            write_error_log("rainmeter_presets init", e)


_ensure_table()


def list_rm_presets():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                rows = conn.execute("SELECT id, name, config_json, created_at FROM rainmeter_presets ORDER BY id DESC").fetchall()
                out = []
                for r in rows:
                    try:
                        cfg_d = json.loads(r['config_json'] or '{}')
                    except Exception:
                        cfg_d = {}
                    out.append({
                        'id': r['id'],
                        'name': r['name'],
                        'config': cfg_d,
                        'created_at': r['created_at']
                    })
                return out
        except Exception:
            return []


def save_rm_preset(name, config_dict):
    clean_name = str(name or 'Пресет').strip()[:48] or 'Пресет'
    cfg_json = json.dumps(config_dict or {}, ensure_ascii=False)
    now = time.time()
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO rainmeter_presets (name, config_json, created_at) VALUES (?, ?, ?)",
                    (clean_name, cfg_json, now)
                )
                conn.commit()
                return cur.lastrowid
        except Exception as e:
            write_error_log("save_rm_preset", e)
            return None


def delete_rm_preset(preset_id):
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                conn.execute("DELETE FROM rainmeter_presets WHERE id = ?", (int(preset_id),))
                conn.commit()
                return True
        except Exception:
            return False


def get_rm_preset(preset_id):
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                row = conn.execute("SELECT id, name, config_json FROM rainmeter_presets WHERE id = ?", (int(preset_id),)).fetchone()
                if row:
                    return {'id': row['id'], 'name': row['name'], 'config': json.loads(row['config_json'] or '{}')}
        except Exception:
            pass
    return None
```

#### `core/desktop_snapshot.py`
```python
# core/desktop_snapshot.py
import math
import time
import datetime
import threading
import urllib.parse
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.private_vault import get_hidden_hashes, get_vault_settings
from core.scheduler import MIN_DELTA_SEC

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_cap_mbs_init = round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2)

_SNAPSHOT = {
    'qb_status': 'waiting', 'qb_port': 0,
    'up_mib': 0.0, 'dl_mib': 0.0,
    'up_mbs': 0.0, 'dl_mbs': 0.0,
    'up_mbps': 0.0, 'dl_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init,
    'channel_cap_mbs': _cap_mbs_init,
    'channel_pct': 0.0,
    'disk_path': '-', 'disk_free_gb': 0.0, 'disk_total_gb': 0.0, 'disk_free_pct': 0.0, 'disk_used_pct': 0.0,
    'tuner_mode': 'off', 'tuner_mode_name': 'Выключен', 'tuner_slots': 0,
    'alert_level': 'ok', 'alert_text': 'Ожидание...',
    'h_max_gb': 0.0,
    'top_group_by': 'torrents', 'top_total_gb': 0.0,
    'other_gb': 0.0, 'other_pct': 0.0, 'other_norm': 0.0,
    'updated_ts': 0,
}
for _i in range(24):
    _SNAPSHOT[f'h{_i}'] = 0.0
for _i in range(1, 11):
    _SNAPSHOT[f'top{_i}_name'] = '-'
    _SNAPSHOT[f'top{_i}_gb'] = 0.0
    _SNAPSHOT[f'top{_i}_pct'] = 0.0
    _SNAPSHOT[f'top{_i}_norm'] = 0.0

_HOURLY_CACHE_TS = 0.0
_HOURLY_BUCKETS = [0.0] * 24
_HOURLY_MAX_GB = 0.0
_TOP10_CACHE_TS = 0.0
_TOP10_CACHE_GRP = ''
_TOP10_CACHE_DATA = None


def _refresh_24h_buckets_if_due():
    global _HOURLY_CACHE_TS, _HOURLY_BUCKETS, _HOURLY_MAX_GB
    now = time.time()
    if (now - _HOURLY_CACHE_TS) < 30.0:
        return _HOURLY_BUCKETS, _HOURLY_MAX_GB
    _HOURLY_CACHE_TS = now
    try:
        from core.summary_tracker import summary_tracker
        cur_hour_dt = datetime.datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0)
        start_ts = (cur_hour_dt - datetime.timedelta(hours=23)).timestamp()
        rows = summary_tracker.db.get_snapshots_since(start_ts - 3600)
        raw_bytes = [0.0] * 24
        prev = None
        for r in rows:
            if prev is not None:
                t1, t2 = float(prev['timestamp']), float(r['timestamp'])
                dt = t2 - t1
                d = max(0, int(r['total_uploaded']) - int(prev['total_uploaded']))
                if dt >= MIN_DELTA_SEC and d > 0:
                    cur_t = datetime.datetime.fromtimestamp(t1).replace(minute=0, second=0, microsecond=0).timestamp()
                    while cur_t < t2:
                        b_end = cur_t + 3600.0
                        ov = min(t2, b_end) - max(t1, cur_t)
                        idx = int((cur_t - start_ts) // 3600)
                        if ov > 0 and 0 <= idx < 24:
                            raw_bytes[idx] += d * (ov / dt)
                        cur_t = b_end
            prev = r
        max_b = max(raw_bytes) if raw_bytes else 0.0
        _HOURLY_MAX_GB = round(max_b / (1024 ** 3), 2)
        try:
            rm_c = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
        except Exception:
            rm_c = {}
        is_log = (rm_c.get('scale_24h') == 'log10')
        max_log = math.log10(1.0 + max_b) if max_b > 0 else 1.0

        buckets = []
        for b in raw_bytes:
            if max_b <= 0:
                buckets.append(0.0)
            elif is_log:
                buckets.append(round((math.log10(1.0 + max(0.0, b)) / max_log) * 100.0, 1))
            else:
                buckets.append(round((b / max_b) * 100.0, 1))
        _HOURLY_BUCKETS = buckets
    except Exception:
        pass
    return _HOURLY_BUCKETS, _HOURLY_MAX_GB


def _compute_top10_cached(live, group_by):
    global _TOP10_CACHE_TS, _TOP10_CACHE_GRP, _TOP10_CACHE_DATA
    now = time.time()
    if _TOP10_CACHE_DATA is not None and _TOP10_CACHE_GRP == group_by and (now - _TOP10_CACHE_TS) < 30.0:
        return _TOP10_CACHE_DATA

    hidden = get_hidden_hashes(live) if live else set()
    vault_tags = set(get_vault_settings().get('tags') or [])
    buckets = {}

    for h, v in (live or {}).items():
        if h.lower() in hidden:
            continue
        up = int(v.get('uploaded') or 0)
        if up <= 0:
            continue

        if group_by == 'trackers':
            tr = str(v.get('tracker') or '').strip()
            key = urllib.parse.urlparse(tr).netloc.lower().split(':')[0] if tr else 'DHT / Без трекера'
        elif group_by == 'tags':
            t_list = [tg.strip() for tg in str(v.get('tags') or '').split(',') if tg.strip() and tg.strip().lower() not in vault_tags]
            key = t_list[0] if t_list else 'Без тега'
        else:
            key = str(v.get('name') or h)
        buckets[key] = buckets.get(key, 0) + up

    total_b = sum(buckets.values())
    sorted_b = sorted(buckets.items(), key=lambda x: x[1], reverse=True)
    top10 = sorted_b[:10]
    rest_b = sum(x[1] for x in sorted_b[10:])
    max_val = top10[0][1] if top10 else 1.0

    try:
        rm_c = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
    except Exception:
        rm_c = {}
    is_log = (rm_c.get('scale_top') == 'log10')
    max_log = math.log10(1.0 + max_val) if max_val > 0 else 1.0

    res = {'top_total_gb': round(total_b / (1024 ** 3), 1)}
    for i in range(1, 11):
        if i - 1 < len(top10):
            nm, val = top10[i - 1]
            clean_nm = str(nm).replace('\r', ' ').replace('\n', ' ').replace('=', '-').replace('"', "'").strip()[:34]
            res[f'top{i}_name'] = clean_nm or '-'
            res[f'top{i}_gb'] = round(val / (1024 ** 3), 1)
            res[f'top{i}_pct'] = round((val / total_b) * 100.0, 1) if total_b > 0 else 0.0
            norm = (math.log10(1.0 + val) / max_log * 100.0) if is_log else ((val / max_val) * 100.0)
            res[f'top{i}_norm'] = round(min(100.0, max(2.0, norm)), 1)
        else:
            res[f'top{i}_name'] = '-'
            res[f'top{i}_gb'] = 0.0
            res[f'top{i}_pct'] = 0.0
            res[f'top{i}_norm'] = 0.0

    res['other_gb'] = round(rest_b / (1024 ** 3), 1)
    res['other_pct'] = round((rest_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
    other_norm = (math.log10(1.0 + rest_b) / max_log * 100.0) if is_log else ((rest_b / max_val) * 100.0)
    res['other_norm'] = round(min(100.0, max(2.0, other_norm)), 1) if rest_b > 0 else 0.0

    _TOP10_CACHE_TS = now
    _TOP10_CACHE_GRP = group_by
    _TOP10_CACHE_DATA = res
    return res


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port, top_group_by=None):
    up_bps = int((tr or {}).get('up_info_speed') or 0)
    dl_bps = int((tr or {}).get('dl_info_speed') or 0)
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_mbs = round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    disk = get_monitored_disk_info(live)
    free_b, tot_b = int(disk.get('free_bytes') or 0), int(disk.get('total_bytes') or 0)
    free_gb, tot_gb = round(free_b / (1024 ** 3), 1), round(tot_b / (1024 ** 3), 1)
    free_pct = round((free_b / tot_b) * 100.0, 1) if tot_b > 0 else 0.0
    used_pct = round(max(0.0, 100.0 - free_pct), 1) if tot_b > 0 else 0.0

    t_mode = (tuner_st or {}).get('mode', 'off')
    if t_mode == 'off' or t_mode not in (profiles_map or {}):
        t_name = 'Выключен'
        t_slots = int(((tuner_st or {}).get('baseline') or {}).get('max_uploads') or 0)
    else:
        t_name = str(profiles_map[t_mode].get('name') or t_mode)
        t_slots = int(((tuner_st or {}).get('current_limits') or {}).get('max_uploads') or 0)

    min_disk_gib = float(cfg.getint('Alert_Disk_Min_GiB', 0) or 0)
    if not qb_up:
        qb_st, al_lvl, al_txt = 'offline', 'crit', 'qB не отвечает'
    elif min_disk_gib > 0 and tot_b > 0 and free_gb < min_disk_gib:
        qb_st, al_lvl, al_txt = 'online', 'warn', f'Мало места: {free_gb} GiB'
    else:
        qb_st, al_lvl, al_txt = 'online', 'ok', 'OK'

    grp = top_group_by if top_group_by in ('torrents', 'trackers', 'tags') else _SNAPSHOT.get('top_group_by', 'torrents')
    h_buckets, h_max_gb = _refresh_24h_buckets_if_due()
    top_data = _compute_top10_cached(live, grp)

    up_mib = round(up_bps / (1024 * 1024), 2)
    dl_mib = round(dl_bps / (1024 * 1024), 2)

    snap = {
        'qb_status': qb_st, 'qb_port': int(port or 0),
        'up_mib': up_mib, 'dl_mib': dl_mib,
        'up_mbs': round(up_bps / 1_000_000.0, 2), 'dl_mbs': round(dl_bps / 1_000_000.0, 2),
        'up_mbps': round((up_bps * 8) / 1_000_000.0, 1), 'dl_mbps': round((dl_bps * 8) / 1_000_000.0, 1),
        'channel_cap_mbps': cap_mbps, 'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '-').replace('=', '-'),
        'disk_free_gb': free_gb, 'disk_total_gb': tot_gb, 'disk_free_pct': free_pct, 'disk_used_pct': used_pct,
        'tuner_mode': t_mode, 'tuner_mode_name': t_name.replace('=', '-'), 'tuner_slots': t_slots,
        'alert_level': al_lvl, 'alert_text': al_txt.replace('=', '-'),
        'h_max_gb': h_max_gb, 'top_group_by': grp,
        'updated_ts': int(time.time()),
    }
    for i in range(24):
        snap[f'h{i}'] = h_buckets[i]
    snap.update(top_data)

    with _LOCK:
        _SNAPSHOT.update(snap)


def get_desktop_snapshot():
    with _LOCK:
        return dict(_SNAPSHOT)


def format_desktop_kv(snap=None):
    data = snap if snap is not None else get_desktop_snapshot()
    lines = []
    for k, v in data.items():
        if v is None:
            clean_v = '-'
        elif isinstance(v, (int, float)):
            clean_v = str(v)
        else:
            clean_v = str(v).replace('\r', ' ').replace('\n', ' ').strip()
            if not clean_v or clean_v.lower() in ('none', 'null'):
                clean_v = '-'
        lines.append(f"{k}={clean_v}")
    return "\n".join(lines) + "\n"
```

#### `core/rainmeter_templates.py`
```python
# core/rainmeter_templates.py


def wp_child(name, key, default_val='0.0', max_val=None):
    lines = [
        f"[{name}]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]",
        f"RegExp=(?m)^{key}=([^\\r\\n]*)", "StringIndex=1", "StringIndex2=1",
        f'Substitute="":"{default_val}"', "Group=DesktopData",
    ]
    if max_val is not None:
        lines += ["MinValue=0", f"MaxValue={max_val}"]
    return lines


def build_header_block(c, layout, skin_w, pad, y, fs_title, fs_small, app_version):
    lines = [
        "[MeterTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", f"Y={y}",
        f"Text=tbr PRO v{app_version}", "FontColor=#AccCol#", f"FontSize={fs_title}", "FontWeight=800",
        'LeftMouseUpAction=["#ServerURL#"]',
    ]
    if c.get('show_qb_status', True) and layout != 'compact':
        lines += (
            wp_child("MeasureQbStatus", "qb_status", "waiting")
            + wp_child("MeasureAlertText", "alert_text", "Ожидание...")
            + [
                "[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlertText",
                f"X=({skin_w}-#Pad#)", f"Y={y}", "StringAlign=Right",
                "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={fs_small}",
            ]
        )
    y += fs_title + 8
    return lines, y


def build_speed_hist_block(c, skin_w, pad, y, fs_val, fs_small, cap_def, sp_key, unit_lbl, up_rgb, dl_rgb):
    max_num = max(0.1, float(cap_def or 100.0))
    plot_w = skin_w - pad * 2
    gh = int(c.get('graph_height', 56))

    lines = (
        wp_child("MeasureUp", f"up_{sp_key}", "0.0", max_val=max_num)
        + wp_child("MeasureDl", f"dl_{sp_key}", "0.0", max_val=max_num)
    )
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureUp",
            "X=#Pad#", f"Y={y}", f"Text=UP: %1 {unit_lbl}", f"FontColor={up_rgb},255", f"FontSize={fs_val}", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureDl",
            f"X=({skin_w}-#Pad#)", f"Y={y}", "StringAlign=Right", f"Text=DL: %1 {unit_lbl}", f"FontColor={dl_rgb},255", f"FontSize={fs_val}",
        ]
        y += fs_val + 7

    if c.get('show_graph', True):
        lines += [
            "[MeterGraphBg]", "Meter=Shape", "X=#Pad#", f"Y={y}",
            f"Shape=Rectangle 0,0,{plot_w},#GraphH#,4 | Fill Color 0,0,0,75 | StrokeWidth 0"
        ]
        if c.get('graph_grid', True):
            lines += [
                f"Shape2=Line 0,(#GraphH#*0.25),{plot_w},(#GraphH#*0.25) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                f"Shape3=Line 0,(#GraphH#*0.50),{plot_w},(#GraphH#*0.50) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                f"Shape4=Line 0,(#GraphH#*0.75),{plot_w},(#GraphH#*0.75) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            ]
        lines += ["[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp"]
        if c.get('graph_mode', 'up_dl') == 'up_dl':
            lines += ["MeasureName2=MeasureDl", "SecondaryColor=#DlGraphCol#", "BothColor=#BothGraphCol#"]
        lines += ["X=#Pad#", f"Y={y}", f"W={plot_w}", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]
        y += gh + 8

    return lines, y


def build_bars_24h_block(c, skin_w, pad, y, fs_small):
    if not c.get('show_24h_bars', True):
        return [], y
    plot_w = skin_w - pad * 2
    slot_w = max(6, plot_w // 24)
    bar_w = max(4, slot_w - 2)
    h24 = int(c.get('graph_24h_height', 40))
    sc_lbl = ' (log)' if c.get('scale_24h') == 'log10' else ''

    lines = wp_child("MeasureHMax", "h_max_gb", "0.0") + [
        "[Meter24hLabel]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureHMax", "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
        f"Text=Отдача за 24ч (пик %1 GiB/ч{sc_lbl})", "FontColor=#MutCol#", f"FontSize={fs_small}"
    ]
    y += fs_small + 5
    for i in range(24):
        lines += wp_child(f"MeasureH{i}", f"h{i}", "0.0", max_val=100.0) + [
            f"[MeterH{i}]", "Meter=Bar", f"MeasureName=MeasureH{i}",
            f"X={pad + i * slot_w}", f"Y={y}",
            f"W={bar_w}", f"H={h24}", "BarOrientation=Vertical", "BarColor=#Bar24hCol#", "SolidColor=255,255,255,22"
        ]
    y += h24 + 8
    return lines, y


def build_gauges_block(c, skin_w, pad, y, fs_small, fs_title, cap_mbps):
    plot_w = skin_w - pad * 2
    bar_h = max(3, min(14, int(c.get('bar_thickness', 5) or 5)))
    lines = []

    if c.get('show_channel_bar', True):
        lines += wp_child("MeasureChanPct", "channel_pct", "0.0", max_val=100.0) + [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
            f"Text=Канал: %1% (потолок {int(cap_mbps)} Мбит/с)", "FontColor=#MutCol#", f"FontSize={fs_small}",
        ]
        y += fs_small + 3
        lines += [
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", f"W={plot_w}", f"H={bar_h}",
            "BarOrientation=Horizontal", "BarColor=#ChanBarCol#", "SolidColor=255,255,255,30",
        ]
        y += bar_h + 7

    if c.get('show_disk', True):
        lines += (
            wp_child("MeasureDiskPath", "disk_path", "-")
            + wp_child("MeasureDiskFree", "disk_free_gb", "0.0")
            + wp_child("MeasureDiskUsed", "disk_used_pct", "0.0", max_val=100.0)
            + [
                "[MeterDisk]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree", "MeasureName3=MeasureDiskUsed",
                "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
                "Text=Диск %1 своб. %2 GiB (%3% занято)", "FontColor=#DiskBarCol#", f"FontSize={fs_small}",
            ]
        )
        y += fs_small + 3
        lines += [
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsed", "X=#Pad#", f"Y={y}", f"W={plot_w}", f"H={bar_h}",
            "BarOrientation=Horizontal", "BarColor=#DiskBarCol#", "SolidColor=255,255,255,25",
        ]
        y += bar_h + 7
    return lines, y


def build_tuner_block(c, skin_w, pad, y, fs_small):
    if not c.get('show_tuner', True):
        return [], y
    plot_w = skin_w - pad * 2
    lines = (
        wp_child("MeasureTunerName", "tuner_mode_name", "Выключен")
        + wp_child("MeasureTunerSlots", "tuner_slots", "0")
        + [
            "[MeterTuner]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots",
            "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
            "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={fs_small}",
        ]
    )
    y += fs_small + 7
    return lines, y


def build_topn_block(c, skin_w, pad, y, fs_small):
    if not c.get('show_top5', True):
        return [], y
    plot_w = skin_w - pad * 2
    n = max(3, min(10, int(c.get('top_n', 5) or 5)))
    bar_h = max(2, min(10, int(c.get('top_bar_thickness', 3) or 3)))
    grp_lbl = {'trackers': 'по трекерам', 'tags': 'по тегам'}.get(c.get('top_group_by', 'torrents'), 'по раздачам')
    sc_lbl = ' (log)' if c.get('scale_top') == 'log10' else ''

    lines = wp_child("MeasureTopTotal", "top_total_gb", "0.0") + [
        "[MeterTopTitle]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureTopTotal", "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
        f"Text=Топ-{n} ({grp_lbl}, всего %1 GiB{sc_lbl})", "FontColor=#AccCol#", f"FontSize={fs_small}", "FontWeight=700"
    ]
    y += fs_small + 5

    for i in range(1, n + 1):
        lines += (
            wp_child(f"MeasureTop{i}Name", f"top{i}_name", "-")
            + wp_child(f"MeasureTop{i}Gb", f"top{i}_gb", "0.0")
            + wp_child(f"MeasureTop{i}Pct", f"top{i}_pct", "0.0")
            + wp_child(f"MeasureTop{i}Norm", f"top{i}_norm", "0.0", max_val=100.0)
            + [
                f"[MeterTop{i}Txt]", "Meter=String", "MeterStyle=StyleText",
                f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Gb", f"MeasureName3=MeasureTop{i}Pct",
                "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
                f"Text={i}. %1 — %2 GiB (%3%)", f"FontSize={fs_small}", "FontColor=#TxtCol#",
                f"[MeterTop{i}Bar]", "Meter=Bar", f"MeasureName=MeasureTop{i}Norm", "X=#Pad#", f"Y={y + fs_small + 2}", f"W={plot_w}", f"H={bar_h}",
                "BarOrientation=Horizontal", "BarColor=#TopBarCol#", "SolidColor=255,255,255,22",
            ]
        )
        y += fs_small + bar_h + 5

    if c.get('show_other', True):
        lines += (
            wp_child("MeasureOtherGb", "other_gb", "0.0")
            + wp_child("MeasureOtherPct", "other_pct", "0.0")
            + wp_child("MeasureOtherNorm", "other_norm", "0.0", max_val=100.0)
            + [
                "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureOtherGb", "MeasureName2=MeasureOtherPct",
                "X=#Pad#", f"Y={y}", f"W={plot_w}", "ClipString=1",
                "Text=Остальные — %1 GiB (%2%)", f"FontSize={fs_small}", "FontColor=#MutCol#",
                "[MeterOtherBar]", "Meter=Bar", "MeasureName=MeasureOtherNorm", "X=#Pad#", f"Y={y + fs_small + 2}", f"W={plot_w}", f"H={bar_h}",
                "BarOrientation=Horizontal", "BarColor=149,165,166,200", "SolidColor=255,255,255,20",
            ]
        )
        y += fs_small + bar_h + 5

    return lines, y
```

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
    get_rainmeter_skins_dir, find_rainmeter_exe, refresh_rainmeter_cli
)
from core.rainmeter_fonts import collect_font_bytes, ensure_skin_fonts
from core.rainmeter_templates import (
    build_header_block, build_speed_hist_block, build_bars_24h_block,
    build_gauges_block, build_tuner_block, build_topn_block
)

DEFAULT_BLOCK_ORDER = ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n']

DEFAULT_RM_CONFIG = {
    'layout': 'radar',
    'columns': 1,
    'skin_width': 350,
    'speed_unit': 'mib',       # mib | mbs | mbps
    'speed_precision': 2,      # 0 | 1 | 2
    'scale_24h': 'lin',        # lin | log10
    'scale_top': 'lin',        # lin | log10
    'top_n': 5,                # 3..10
    'show_other': True,
    'show_speed': True,
    'show_graph': True,
    'show_24h_bars': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_top5': True,
    'top_group_by': 'torrents', # torrents | trackers | tags
    'block_order': DEFAULT_BLOCK_ORDER,
    'graph_mode': 'up_dl',
    'graph_height': 56,
    'graph_24h_height': 40,
    'bar_thickness': 5,
    'top_bar_thickness': 3,
    'graph_up_color': '#2ECC71',
    'graph_dl_color': '#3498DB',
    'graph_24h_color': '#9B59B6',
    'channel_bar_color': '#2ECC71',
    'disk_bar_color': '#E67E22',
    'top_bar_color': '#F39C12',
    'graph_opacity': 75,
    'graph_grid': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',
    'bg_color': '#1A1A20',
    'bg_gradient': False,
    'bg_color2': '#0D0D12',
    'bg_angle': 180,
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'border_color': '#FFFFFF',
    'border_opacity': 18,
    'border_width': 1,
    'bg_opacity': 88,
    'frosted_glass': True,
    'border_radius': 12,
    'padding': 12,
    'font_name': 'Segoe UI',
    'font_title_size': 12,
    'font_val_size': 11,
    'font_small_size': 9,
    'poll_sec': 2,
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
    cur['columns'] = 2 if cur.get('columns') == 2 else 1
    cur['skin_width'] = max(240, min(650, int(cur.get('skin_width', 350) or 350)))
    cur['top_n'] = max(3, min(10, int(cur.get('top_n', 5) or 5)))
    cur['speed_precision'] = max(0, min(2, int(cur.get('speed_precision', 2) or 2)))
    cur['bg_opacity'] = max(0, min(100, int(cur.get('bg_opacity', 88) or 0)))
    cur['border_opacity'] = max(0, min(100, int(cur.get('border_opacity', 18) or 0)))
    cur['border_width'] = max(0, min(4, int(cur.get('border_width', 1) or 0)))
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_title_size'] = max(9, min(22, int(cur.get('font_title_size', 12) or 12)))
    cur['font_val_size'] = max(9, min(20, int(cur.get('font_val_size', 11) or 11)))
    cur['font_small_size'] = max(7, min(16, int(cur.get('font_small_size', 9) or 9)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    if not isinstance(cur.get('block_order'), list) or not cur['block_order']:
        cur['block_order'] = list(DEFAULT_BLOCK_ORDER)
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


def _normalize_rm_server_url(raw_url):
    u = str(raw_url or '').strip().rstrip('/')
    u = u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')
    return u or 'http://127.0.0.1:5000'


def generate_rainmeter_ini(rm_cfg, server_url, api_token):
    c = dict(DEFAULT_RM_CONFIG)
    c.update(rm_cfg or {})
    layout = c.get('layout', 'standard')
    w = int(c.get('skin_width', 350))
    pad = int(c.get('padding', 12))
    rad = int(c.get('border_radius', 12))
    cols = 2 if c.get('columns') == 2 else 1

    fs_title = int(c.get('font_title_size', 12))
    fs_val = int(c.get('font_val_size', 11))
    fs_small = int(c.get('font_small_size', 9))

    sp_unit = c.get('speed_unit', 'mib')
    unit_lbl = {'mbps': 'Mbit/s', 'mbs': 'MB/s'}.get(sp_unit, 'MiB/s')
    sp_key = {'mbps': 'mbps', 'mbs': 'mbs'}.get(sp_unit, 'mib')

    bg_alpha = int(round((int(c.get('bg_opacity', 88)) / 100.0) * 255))
    gr_alpha = int(round((int(c.get('graph_opacity', 75)) / 100.0) * 255))
    bdr_alpha = int(round((int(c.get('border_opacity', 18)) / 100.0) * 255))
    bdr_w = int(c.get('border_width', 1))

    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_def = float(cap_mbps) if sp_unit == 'mbps' else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    bg_rgb = _rgb_str(_hex_to_rgb_tuple(c['bg_color'], (26, 26, 32)))
    bg2_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('bg_color2'), (13, 13, 18)))
    txt_rgb = _rgb_str(_hex_to_rgb_tuple(c['text_color'], (255, 255, 255)))
    acc_rgb = _rgb_str(_hex_to_rgb_tuple(c['accent_color'], (46, 204, 113)))
    bdr_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('border_color'), (255, 255, 255)))
    up_t = _hex_to_rgb_tuple(c['graph_up_color'], (46, 204, 113))
    dl_t = _hex_to_rgb_tuple(c['graph_dl_color'], (52, 152, 219))
    both_t = ((up_t[0] + dl_t[0]) // 2, (up_t[1] + dl_t[1]) // 2, (up_t[2] + dl_t[2]) // 2)
    h24_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('graph_24h_color'), (155, 89, 182)))
    chan_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('channel_bar_color'), (46, 204, 113)))
    disk_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('disk_bar_color'), (230, 126, 34)))
    top_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('top_bar_color'), (243, 156, 18)))

    body = [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs_val}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c.get('graph_height', 56))}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"ChanBarCol={chan_rgb},240", f"DiskBarCol={disk_rgb},240", f"TopBarCol={top_rgb},220",
        f"BorderCol={bdr_rgb},{bdr_alpha}", f"PollSec={int(c.get('poll_sec', 2))}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        "FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]",
        'OnConnectErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Нет связи с tbr"][!UpdateMeter *][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Ошибка HTTP tbr"][!UpdateMeter *][!Redraw]',
        "", "[StyleText]", "FontFace=#FontName#", f"FontSize={fs_val}", "FontColor=#TxtCol#", "AntiAlias=1",
    ]

    block_order = [b for b in c.get('block_order', DEFAULT_BLOCK_ORDER) if b in DEFAULT_BLOCK_ORDER]
    for b in DEFAULT_BLOCK_ORDER:
        if b not in block_order:
            block_order.append(b)

    meters = []
    ver = get_app_version()

    if cols == 1:
        y = pad
        for b_id in block_order:
            if b_id == 'header':
                blk, y = build_header_block(c, layout, w, pad, y, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y = build_speed_hist_block(c, w, pad, y, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y = build_bars_24h_block(c, w, pad, y, fs_small)
            elif b_id == 'gauges':
                blk, y = build_gauges_block(c, w, pad, y, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y = build_tuner_block(c, w, pad, y, fs_small)
            elif b_id == 'top_n':
                blk, y = build_topn_block(c, w, pad, y, fs_small)
            else:
                blk = []
            meters += blk
        skin_h = max(60, y + pad - 4)
    else:
        col_w = (w - pad * 3) // 2
        half = (len(block_order) + 1) // 2
        left_blocks, right_blocks = block_order[:half], block_order[half:]
        y_l, y_r = pad, pad

        for b_id in left_blocks:
            if b_id == 'header':
                blk, y_l = build_header_block(c, layout, pad + col_w, pad, y_l, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y_l = build_speed_hist_block(c, pad + col_w, pad, y_l, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y_l = build_bars_24h_block(c, pad + col_w, pad, y_l, fs_small)
            elif b_id == 'gauges':
                blk, y_l = build_gauges_block(c, pad + col_w, pad, y_l, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y_l = build_tuner_block(c, pad + col_w, pad, y_l, fs_small)
            elif b_id == 'top_n':
                blk, y_l = build_topn_block(c, pad + col_w, pad, y_l, fs_small)
            else:
                blk = []
            meters += blk

        r_pad = pad * 2 + col_w
        for b_id in right_blocks:
            if b_id == 'header':
                blk, y_r = build_header_block(c, layout, w, r_pad, y_r, fs_title, fs_small, ver)
            elif b_id == 'speed_hist':
                blk, y_r = build_speed_hist_block(c, w, r_pad, y_r, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
            elif b_id == 'bars_24h':
                blk, y_r = build_bars_24h_block(c, w, r_pad, y_r, fs_small)
            elif b_id == 'gauges':
                blk, y_r = build_gauges_block(c, w, r_pad, y_r, fs_small, fs_title, cap_mbps)
            elif b_id == 'tuner':
                blk, y_r = build_tuner_block(c, w, r_pad, y_r, fs_small)
            elif b_id == 'top_n':
                blk, y_r = build_topn_block(c, w, r_pad, y_r, fs_small)
            else:
                blk = []
            meters += blk
        skin_h = max(60, max(y_l, y_r) + pad - 4)

    header = ["[Rainmeter]", "Update=1000", "AccurateText=1", f"SkinWidth={w}", f"SkinHeight={skin_h}"]
    if c.get('frosted_glass'):
        header += ["Blur=1", f"BlurRegion=2,0,0,{w},{skin_h},{rad}"]

    is_bg_grad = bool(c.get('bg_gradient'))
    fill_spec = "Fill LinearGradient MyBgGrad" if is_bg_grad else "Fill Color #BgCol#"
    stroke_spec = f"StrokeWidth {bdr_w} | Stroke Color #BorderCol#" if bdr_w > 0 else "StrokeWidth 0"

    bg_block = [
        "", "[MeterBg]", "Meter=Shape", "X=0", "Y=0",
        f"Shape=Rectangle 1,1,{w - 2},{skin_h - 2},{rad} | {fill_spec} | {stroke_spec}",
    ]
    if is_bg_grad:
        bg_angle = int(c.get('bg_angle', 180) or 180)
        bg_block.append(f"MyBgGrad={bg_angle} | {bg_rgb},{bg_alpha} ; 0.0 | {bg2_rgb},{bg_alpha} ; 1.0")

    return "\r\n".join(header + body + bg_block + meters) + "\r\n"


def install_rainmeter_local(rm_cfg, server_url, api_token):
    if os.name != 'nt':
        return False, 'Локальная установка доступна только на Windows'
    skins_dir = get_rainmeter_skins_dir()
    if not skins_dir:
        return False, 'Папка скинов Rainmeter не найдена'

    skin_dir = os.path.join(skins_dir, 'tbrPRO')
    os.makedirs(os.path.join(skin_dir, '@Resources'), exist_ok=True)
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

#### `web/routes/rainmeter_bp.py`
```python
# web/routes/rainmeter_bp.py
import os
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from utils.config import cfg
from core.desktop_snapshot import get_desktop_snapshot, format_desktop_kv
from core.profiles_db import profiles_db
from core.rainmeter_fonts import list_available_fonts
from core.rainmeter_presets import list_rm_presets, save_rm_preset, delete_rm_preset, get_rm_preset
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
    profs = profiles_db.list_profiles()
    viewer = next((p for p in profs if p.get('role') == 'viewer' and p.get('api_token')), None)
    if viewer:
        return viewer['api_token'], viewer.get('name', 'Viewer')
    pid, _, api_tok, _ = profiles_db.create_profile('Rainmeter Viewer', 'viewer', login='rainmeter_viewer')
    if pid and api_tok:
        return api_tok, 'Rainmeter Viewer'
    return '', ''


def _resolve_server_url(cfg_obj, prefer_local=False):
    u = str(cfg_obj.get('server_url') or '').strip().rstrip('/')
    if not u.startswith(('http://', 'https://')):
        if prefer_local:
            port = cfg.getint('Web_Port', 5000)
            return f"http://127.0.0.1:{port}"
        u = request.host_url.rstrip('/')
    return u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    snap = get_desktop_snapshot()
    fmt = request.args.get('format', 'json').lower()
    if fmt in ('ini', 'kv', 'txt', 'text'):
        return Response(
            format_desktop_kv(snap),
            mimetype='text/plain; charset=utf-8',
            headers={'Cache-Control': 'no-store'}
        )
    return jsonify(snap)


@rainmeter_bp.route('/api/rainmeter/status')
def api_rainmeter_status():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    _, viewer_name = _get_safe_viewer_token()
    return jsonify({
        'env': check_rainmeter_env(),
        'config': get_saved_rm_config(),
        'viewer_profile_name': viewer_name,
        'fonts': list_available_fonts(),
        'presets': list_rm_presets()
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
    ok, msg = install_rainmeter_local(rm_cfg, _resolve_server_url(rm_cfg, prefer_local=True), token)
    if ok:
        app_state_db.add_audit_event('system', 'Установка Rainmeter скина', msg, actor='admin')
    return jsonify({'success': ok, 'message': msg, 'env': check_rainmeter_env()}), (200 if ok else 400)


@rainmeter_bp.route('/api/rainmeter/download_rmskin')
def api_rainmeter_download_rmskin():
    if _not_admin():
        return "Только для Admin", 403
    rm_cfg = get_saved_rm_config()
    token, _ = _get_safe_viewer_token()
    raw_bytes, fname = build_rmskin_bytes(rm_cfg, _resolve_server_url(rm_cfg, prefer_local=False), token)
    return Response(
        raw_bytes,
        mimetype='application/octet-stream',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}"}
    )


@rainmeter_bp.route('/api/rainmeter/presets', methods=['GET', 'POST'])
def api_rainmeter_presets():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    if request.method == 'GET':
        return jsonify({'presets': list_rm_presets()})
    d = request.get_json(silent=True) or {}
    name = d.get('name', 'Пресет виджета')
    cfg_data = d.get('config') or get_saved_rm_config()
    pid = save_rm_preset(name, cfg_data)
    return jsonify({'success': bool(pid), 'id': pid, 'presets': list_rm_presets()})


@rainmeter_bp.route('/api/rainmeter/presets/load', methods=['POST'])
def api_rainmeter_presets_load():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    p = get_rm_preset(d.get('id', 0))
    if not p:
        return jsonify({'success': False, 'error': 'Пресет не найден'}), 404
    saved = save_rm_config(p['config'])
    return jsonify({'success': True, 'config': saved})


@rainmeter_bp.route('/api/rainmeter/presets/delete', methods=['POST'])
def api_rainmeter_presets_delete():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    ok = delete_rm_preset(d.get('id', 0))
    return jsonify({'success': ok, 'presets': list_rm_presets()})
```

#### `web/templates/partials/tab_rainmeter.html`
```html
<!-- Конструктор десктопного виджета Rainmeter (кастомизация уровня Аналитики) -->
<div class="card admin-only" id="rainmeter-card" style="grid-column: 1 / -1;">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🖥️ ВИДЖЕТ ДЛЯ РАБОЧЕГО СТОЛА (RAINMETER)</div>
            <span id="rm-env-badge" class="badge badge-pause">Проверка...</span>
            <span id="rm-viewer-badge" class="badge badge-dl" title="В скин вшивается только read-only токен Viewer">🔒 Токен: Viewer</span>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <button class="btn btn-secondary btn-xs" onclick="prepareRainmeterParts()">🔎 Проверить шрифты и окружение</button>
            <button id="rm-btn-launch-inst" class="btn btn-xs hidden" onclick="launchRainmeterExe()">🚀 Запустить установщик</button>
            <button id="rm-btn-install" class="btn btn-xs" onclick="installRainmeterLocal()">⚡ Установить в Rainmeter</button>
            <button class="btn btn-secondary btn-xs" onclick="downloadRmskinPkg()">📦 Скачать .rmskin</button>
        </div>
    </div>

    <div id="rm-env-status-box" class="card mb-10" style="background:var(--bg-input); padding:8px 12px; font-size:12px;">
        Проверка окружения Rainmeter...
    </div>

    <!-- Панель быстрых пресетов темы и сохранённых пресетов -->
    <div class="row-between mb-10" style="background:var(--bg-input); padding:8px 10px; border-radius:6px; border:1px solid var(--border);">
        <div class="row-gap" style="flex-wrap:wrap;">
            <span class="lbl-xs">🎨 Темы:</span>
            <button class="btn btn-secondary btn-xs" onclick="applyRmThemePreset('dark')">Dark</button>
            <button class="btn btn-secondary btn-xs" onclick="applyRmThemePreset('light')">Light</button>
            <button class="btn btn-secondary btn-xs" onclick="applyRmThemePreset('oled')">OLED</button>
            <button class="btn btn-secondary btn-xs" onclick="syncRmThemeMode()">Взять тему дашборда</button>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <select id="rm-presets-select" class="form-control" style="width:145px; padding:2px 6px; font-size:11px;" onchange="loadChosenRmPreset(this.value)"><option value="">-- Пресеты виджета --</option></select>
            <button class="btn btn-secondary btn-xs" onclick="saveNewRmPreset()">💾 Сохранить пресет</button>
            <button class="btn btn-danger btn-xs" onclick="deleteChosenRmPreset()">🗑️</button>
        </div>
    </div>

    <div class="tuner-columns-grid">
        <!-- Левая колонка: Настройки макета, типографики, математики и графиков -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">📐 МАКЕТ И ТИПОГРАФИКА</span>
                <button class="btn btn-xs" onclick="saveRainmeterCfg()">💾 Сохранить</button>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Ширина: <b id="rm-width-lbl">350 px</b></span><input id="rm-width" type="range" min="240" max="650" value="350" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Сетка</span><select id="rm-columns" class="form-control" onchange="onRmCfgChange()"><option value="1">1 колонка</option><option value="2">2 колонки (широкий)</option></select></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Шрифт (18 вариантов)</span><select id="rm-font" class="form-control" onchange="onRmCfgChange()"></select></div>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Заголовок: <b id="rm-fs-title-lbl">12 px</b></span><input id="rm-fs-title" type="range" min="9" max="20" value="12" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Цифры: <b id="rm-fs-val-lbl">11 px</b></span><input id="rm-fs-val" type="range" min="9" max="18" value="11" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Подписи: <b id="rm-fs-small-lbl">9 px</b></span><input id="rm-fs-small" type="range" min="7" max="15" value="9" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-section-title">ЦВЕТА И ДВУХЦВЕТНЫЕ ГРАДИЕНТЫ</div>
            <div class="tuner-box mb-8" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6">
                    <label class="lbl-xs pointer"><input id="rm-bg-grad-en" type="checkbox" onchange="onRmCfgChange()"> <b>Градиент фона</b></label>
                    <div class="row-gap"><span class="lbl-micro">Угол: <b id="rm-bg-angle-lbl">180°</b></span><input id="rm-bg-angle" type="range" min="0" max="360" value="180" style="width:70px;" oninput="onRmCfgChange()"></div>
                </div>
                <div class="tuner-fields-row mb-6">
                    <div class="tuner-field"><span class="lbl-micro">Цвет 1</span><input id="rm-bg-color" type="color" class="form-control" style="height:28px; padding:2px;" value="#1A1A20" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет 2</span><input id="rm-bg-color2" type="color" class="form-control" style="height:28px; padding:2px;" value="#0D0D12" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Текст</span><input id="rm-txt-color" type="color" class="form-control" style="height:28px; padding:2px;" value="#FFFFFF" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Акцент</span><input id="rm-acc-color" type="color" class="form-control" style="height:28px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
                </div>
                <div class="tuner-fields-row align-end">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Прозрачность: <b id="rm-opacity-lbl">88%</b></span><input id="rm-opacity" type="range" min="0" max="100" value="88" oninput="onRmCfgChange()"></div>
                    <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:5px;"><input id="rm-frosted" type="checkbox" checked onchange="onRmCfgChange()"> Матовое стекло</label>
                </div>
            </div>

            <div class="tuner-section-title">АНАЛИТИЧЕСКАЯ МАТЕМАТИКА И 4 ГРАФИКА</div>
            <!-- Блок График 1 -->
            <div class="tuner-box mb-6" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6">
                    <label class="lbl-xs pointer"><input id="rm-show-graph" type="checkbox" checked onchange="onRmCfgChange()"> <b>1. Живая скорость (Up + DL)</b></label>
                    <label class="lbl-xs pointer"><input id="rm-graph-grid" type="checkbox" checked onchange="onRmCfgChange()"> Сетка</label>
                </div>
                <div class="tuner-fields-row mb-6">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Единицы</span><select id="rm-speed-unit" class="form-control" onchange="onRmCfgChange()"><option value="mib">MiB/s (1024)</option><option value="mbs">MB/s (1000)</option><option value="mbps">Mbit/s (Сеть)</option></select></div>
                    <div class="tuner-field"><span class="lbl-micro">Знаков</span><select id="rm-speed-prec" class="form-control" onchange="onRmCfgChange()"><option value="0">0</option><option value="1">1</option><option value="2" selected>2</option></select></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Высота: <b id="rm-graph-h-lbl">56 px</b></span><input id="rm-graph-h" type="range" min="30" max="120" value="56" oninput="onRmCfgChange()"></div>
                </div>
                <div class="tuner-fields-row">
                    <div class="tuner-field"><span class="lbl-micro">Цвет Up</span><input id="rm-graph-up-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет DL</span><input id="rm-graph-dl-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#3498DB" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Заливка: <b id="rm-graph-op-lbl">75%</b></span><input id="rm-graph-op" type="range" min="10" max="100" value="75" oninput="onRmCfgChange()"></div>
                </div>
            </div>

            <!-- Блок График 2 -->
            <div class="tuner-box mb-6" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6">
                    <label class="lbl-xs pointer"><input id="rm-show-24h" type="checkbox" checked onchange="onRmCfgChange()"> <b>2. Динамика 24ч (столбики)</b></label>
                    <div class="row-gap"><span class="lbl-micro">Шкала:</span><select id="rm-scale-24h" class="form-control" style="width:75px; padding:2px 4px; font-size:11px;" onchange="onRmCfgChange()"><option value="lin">Линейн.</option><option value="log10">Log10</option></select></div>
                </div>
                <div class="tuner-fields-row">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Высота: <b id="rm-24h-h-lbl">40 px</b></span><input id="rm-24h-h" type="range" min="20" max="90" value="40" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет 24ч</span><input id="rm-24h-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#9B59B6" oninput="onRmCfgChange()"></div>
                </div>
            </div>

            <!-- Блок График 3 -->
            <div class="tuner-box mb-6" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-wrap mb-6" style="gap:10px;">
                    <label class="lbl-xs pointer"><input id="rm-show-chan" type="checkbox" checked onchange="onRmCfgChange()"> <b>3a. Канал %</b></label>
                    <label class="lbl-xs pointer"><input id="rm-show-disk" type="checkbox" checked onchange="onRmCfgChange()"> <b>3b. Диск</b></label>
                    <div class="row-gap" style="margin-left:auto;"><span class="lbl-micro">Толщина баров: <b id="rm-bar-th-lbl">5 px</b></span><input id="rm-bar-th" type="range" min="3" max="14" value="5" style="width:60px;" oninput="onRmCfgChange()"></div>
                </div>
                <div class="tuner-fields-row">
                    <div class="tuner-field"><span class="lbl-micro">Цвет канала</span><input id="rm-chan-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет диска</span><input id="rm-disk-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#E67E22" oninput="onRmCfgChange()"></div>
                </div>
            </div>

            <!-- Блок График 4 -->
            <div class="tuner-box mb-6" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6">
                    <label class="lbl-xs pointer"><input id="rm-show-top5" type="checkbox" checked onchange="onRmCfgChange()"> <b>4. Топ-N + Остальные</b></label>
                    <div class="row-gap"><span class="lbl-micro">Шкала:</span><select id="rm-scale-top" class="form-control" style="width:75px; padding:2px 4px; font-size:11px;" onchange="onRmCfgChange()"><option value="lin">Линейн.</option><option value="log10">Log10</option></select></div>
                </div>
                <div class="tuner-fields-row mb-6">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Количество раздач (N): <b id="rm-top-n-lbl">5</b></span><input id="rm-top-n" type="range" min="3" max="10" value="5" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Группировка</span><select id="rm-top-group" class="form-control" onchange="onRmCfgChange()"><option value="torrents">По раздачам</option><option value="trackers">По трекерам</option><option value="tags">По тегам</option></select></div>
                </div>
                <div class="tuner-fields-row align-end">
                    <div class="tuner-field"><span class="lbl-micro">Цвет баров</span><input id="rm-top-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#F39C12" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Толщина баров: <b id="rm-top-th-lbl">3 px</b></span><input id="rm-top-th" type="range" min="2" max="10" value="3" oninput="onRmCfgChange()"></div>
                    <label class="row-gap pointer lbl-xs no-wrap grow-1" style="padding-bottom:5px;"><input id="rm-show-other" type="checkbox" checked onchange="onRmCfgChange()"> Строка "Остальные"</label>
                </div>
            </div>

            <!-- Конструктор порядка блоков -->
            <div class="tuner-section-title">ДИРИЖЁР ПОРЯДКА БЛОКОВ (↑ / ↓)</div>
            <div id="rm-blocks-order-list" class="col-gap mb-8" style="gap:4px;"></div>

            <!-- Геометрия рамки и отступы -->
            <div class="tuner-section-title">РАМКА И ОТСТУПЫ</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Скругл.(px)</span><input id="rm-radius" type="number" min="0" max="30" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Отступы(px)</span><input id="rm-padding" type="number" min="4" max="32" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Цвет рамки</span><input id="rm-bdr-color" type="color" class="form-control" style="height:28px; padding:2px;" value="#FFFFFF" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Рамка px</span><input id="rm-bdr-width" type="number" min="0" max="4" value="1" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Опрос (с)</span><input id="rm-poll-sec" type="number" min="1" max="10" value="2" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
            </div>
            <div class="form-group mb-4"><span class="lbl-micro">URL сервера (пусто = авто http://127.0.0.1:5000)</span><input id="rm-server-url" class="form-control" placeholder="http://127.0.0.1:5000"></div>
        </div>

        <!-- Правая колонка: Интерактивное Live Preview -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">🖼️ ЖИВОЕ ПРЕВЬЮ НА РАБОЧЕМ СТОЛЕ</span>
                <span class="lbl-xs muted-text">Мгновенный рендер</span>
            </div>
            <div id="rm-preview-wallpaper" style="flex:1; min-height:480px; border-radius:8px; padding:18px; display:flex; align-items:center; justify-content:center; background: radial-gradient(circle at 20% 20%, #1e3a5f 0%, #0f172a 45%, #311042 100%); border:1px solid var(--border); overflow:auto;">
                <div id="rm-preview-box" style="border:1px solid rgba(255,255,255,0.18); transition:all 0.12s ease;"></div>
            </div>
        </div>
    </div>
</div>
```

#### `web/static/rainmeter_ui.js`
```javascript
// web/static/rainmeter_ui.js
let _rmLastInstallerPath = '';
let _rmLiveSnap = null;
let _rmFontsCatalog = [];
let _rmPresetsList = [];

const RM_BLOCK_META = {
    header: '👑 Заголовок и статус qB',
    speed_hist: '⚡ 1. Скорость и живой график',
    bars_24h: '📅 2. Столбики 24ч',
    gauges: '📊 3. Канал и диск',
    tuner: '🎛️ Тюнер слотов',
    top_n: '🏆 4. Топ-N + Остальные'
};

async function loadRainmeterTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const [stRes, snapRes] = await Promise.all([api('/api/rainmeter/status'), api('/api/widget/desktop')]);
        if (snapRes.ok) _rmLiveSnap = await snapRes.json();
        if (!stRes.ok) return;
        const d = await stRes.json();
        _rmFontsCatalog = d.fonts || [];
        _rmPresetsList = d.presets || [];
        _populateRmFontsSelect();
        _renderRmPresetsDropdown();
        _applyRmEnvStatus(d.env || {});
        _applyRmCfgToForm(d.config || {});
        if (d.viewer_profile_name) {
            const vb = document.getElementById('rm-viewer-badge');
            if (vb) vb.textContent = `🔒 Токен: ${d.viewer_profile_name} (Viewer)`;
        }
        renderRainmeterPreview();
    } catch (e) {}
}

function _populateRmFontsSelect() {
    const sel = document.getElementById('rm-font');
    if (!sel || !_rmFontsCatalog.length) return;
    const cur = sel.value;
    sel.innerHTML = _rmFontsCatalog.map(f => `<option value="${escapeHtml(f.name)}">${escapeHtml(f.label)}</option>`).join('');
    if (cur) sel.value = cur;
}

function _renderRmPresetsDropdown() {
    const sel = document.getElementById('rm-presets-select');
    if (!sel) return;
    sel.innerHTML = '<option value="">-- Пресеты виджета --</option>' +
        _rmPresetsList.map(p => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join('');
}

function _applyRmEnvStatus(env) {
    const badge = document.getElementById('rm-env-badge'), box = document.getElementById('rm-env-status-box'), instBtn = document.getElementById('rm-btn-install');
    if (!badge || !box) return;
    if (!env.local_supported) {
        badge.className = 'badge badge-stall'; badge.textContent = 'Linux / Docker';
        if (instBtn) instBtn.disabled = true;
        box.innerHTML = `ℹ️ ${escapeHtml(env.message)} <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">rainmeter.net</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
        return;
    }
    if (instBtn) instBtn.disabled = false;
    if (env.rainmeter_installed) {
        badge.className = 'badge badge-up'; badge.textContent = env.rainmeter_running ? '🟢 Rainmeter запущен' : '🟡 Rainmeter установлен';
        box.innerHTML = `✅ <b>Rainmeter:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br><span class="lbl-xs muted-text">SkinPath: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>`;
    } else {
        badge.className = 'badge badge-err'; badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `⚠️ <b>Rainmeter не установлен на ПК.</b> Нажмите <b>«Проверить шрифты и окружение»</b> или скачайте инсталлятор.`;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };

    sv('rm-width', c.skin_width ?? 350);
    sv('rm-columns', c.columns ?? 1);
    sv('rm-font', c.font_name || 'Segoe UI');
    sv('rm-fs-title', c.font_title_size ?? 12);
    sv('rm-fs-val', c.font_val_size ?? 11);
    sv('rm-fs-small', c.font_small_size ?? 9);

    sc('rm-bg-grad-en', c.bg_gradient);
    sv('rm-bg-angle', c.bg_angle ?? 180);
    sv('rm-bg-color', c.bg_color || '#1A1A20');
    sv('rm-bg-color2', c.bg_color2 || '#0D0D12');
    sv('rm-txt-color', c.text_color || '#FFFFFF');
    sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88);
    sc('rm-frosted', c.frosted_glass !== false);

    sv('rm-speed-unit', c.speed_unit || 'mib');
    sv('rm-speed-prec', c.speed_precision ?? 2);
    sv('rm-graph-h', c.graph_height ?? 56);
    sv('rm-graph-up-col', c.graph_up_color || '#2ECC71');
    sv('rm-graph-dl-col', c.graph_dl_color || '#3498DB');
    sv('rm-graph-op', c.graph_opacity ?? 75);
    sc('rm-graph-grid', c.graph_grid !== false);

    sc('rm-show-graph', c.show_graph !== false);
    sc('rm-show-24h', c.show_24h_bars !== false);
    sv('rm-scale-24h', c.scale_24h || 'lin');
    sv('rm-24h-h', c.graph_24h_height ?? 40);
    sv('rm-24h-col', c.graph_24h_color || '#9B59B6');

    sc('rm-show-chan', c.show_channel_bar !== false);
    sc('rm-show-disk', c.show_disk !== false);
    sv('rm-bar-th', c.bar_thickness ?? 5);
    sv('rm-chan-col', c.channel_bar_color || '#2ECC71');
    sv('rm-disk-col', c.disk_bar_color || '#E67E22');

    sc('rm-show-top5', c.show_top5 !== false);
    sv('rm-scale-top', c.scale_top || 'lin');
    sv('rm-top-n', c.top_n ?? 5);
    sv('rm-top-group', c.top_group_by || 'torrents');
    sv('rm-top-col', c.top_bar_color || '#F39C12');
    sv('rm-top-th', c.top_bar_thickness ?? 3);
    sc('rm-show-other', c.show_other !== false);

    sv('rm-radius', c.border_radius ?? 12);
    sv('rm-padding', c.padding ?? 12);
    sv('rm-bdr-color', c.border_color || '#FFFFFF');
    sv('rm-bdr-width', c.border_width ?? 1);
    sv('rm-poll-sec', c.poll_sec ?? 2);
    sv('rm-server-url', c.server_url || '');

    _renderBlockOrderUi(c.block_order || ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n']);
    onRmCfgChange();
}

function _renderBlockOrderUi(order) {
    const box = document.getElementById('rm-blocks-order-list');
    if (!box) return;
    box.innerHTML = order.map((bId, idx) => `
        <div class="row-between" style="background:var(--bg-panel); padding:4px 8px; border-radius:5px; border:1px solid var(--border);" data-block="${bId}">
            <span class="lbl-xs">${idx + 1}. ${escapeHtml(RM_BLOCK_META[bId] || bId)}</span>
            <div class="row-gap" style="gap:2px;">
                <button type="button" class="btn btn-secondary btn-xs" ${idx === 0 ? 'disabled' : ''} onclick="moveRmBlock('${bId}', -1)">↑</button>
                <button type="button" class="btn btn-secondary btn-xs" ${idx === order.length - 1 ? 'disabled' : ''} onclick="moveRmBlock('${bId}', 1)">↓</button>
            </div>
        </div>
    `).join('');
}

function moveRmBlock(bId, delta) {
    const cur = _collectRmCfg().block_order || [];
    const idx = cur.indexOf(bId);
    if (idx < 0) return;
    const nextIdx = idx + delta;
    if (nextIdx < 0 || nextIdx >= cur.length) return;
    cur.splice(idx, 1);
    cur.splice(nextIdx, 0, bId);
    _renderBlockOrderUi(cur);
    onRmCfgChange();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value, gc = id => Boolean(document.getElementById(id)?.checked);
    const order = [...document.querySelectorAll('#rm-blocks-order-list [data-block]')].map(el => el.dataset.block);
    return {
        columns: parseInt(gv('rm-columns')) || 1,
        skin_width: parseInt(gv('rm-width')) || 350,
        font_name: gv('rm-font') || 'Segoe UI',
        font_title_size: parseInt(gv('rm-fs-title')) || 12,
        font_val_size: parseInt(gv('rm-fs-val')) || 11,
        font_small_size: parseInt(gv('rm-fs-small')) || 9,
        bg_gradient: gc('rm-bg-grad-en'),
        bg_angle: parseInt(gv('rm-bg-angle')) || 180,
        bg_color: gv('rm-bg-color') || '#1A1A20',
        bg_color2: gv('rm-bg-color2') || '#0D0D12',
        text_color: gv('rm-txt-color') || '#FFFFFF',
        accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: parseInt(gv('rm-opacity')) || 88,
        frosted_glass: gc('rm-frosted'),
        speed_unit: gv('rm-speed-unit') || 'mib',
        speed_precision: parseInt(gv('rm-speed-prec')) ?? 2,
        graph_height: parseInt(gv('rm-graph-h')) || 56,
        graph_up_color: gv('rm-graph-up-col') || '#2ECC71',
        graph_dl_color: gv('rm-graph-dl-col') || '#3498DB',
        graph_opacity: parseInt(gv('rm-graph-op')) || 75,
        graph_grid: gc('rm-graph-grid'),
        show_speed: true,
        show_graph: gc('rm-show-graph'),
        show_24h_bars: gc('rm-show-24h'),
        scale_24h: gv('rm-scale-24h') || 'lin',
        graph_24h_height: parseInt(gv('rm-24h-h')) || 40,
        graph_24h_color: gv('rm-24h-col') || '#9B59B6',
        show_channel_bar: gc('rm-show-chan'),
        show_disk: gc('rm-show-disk'),
        bar_thickness: parseInt(gv('rm-bar-th')) || 5,
        channel_bar_color: gv('rm-chan-col') || '#2ECC71',
        disk_bar_color: gv('rm-disk-col') || '#E67E22',
        show_qb_status: true,
        show_tuner: true,
        show_top5: gc('rm-show-top5'),
        scale_top: gv('rm-scale-top') || 'lin',
        top_n: parseInt(gv('rm-top-n')) || 5,
        top_group_by: gv('rm-top-group') || 'torrents',
        top_bar_color: gv('rm-top-col') || '#F39C12',
        top_bar_thickness: parseInt(gv('rm-top-th')) || 3,
        show_other: gc('rm-show-other'),
        block_order: order.length ? order : ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n'],
        border_radius: parseInt(gv('rm-radius')) || 12,
        padding: parseInt(gv('rm-padding')) || 12,
        border_color: gv('rm-bdr-color') || '#FFFFFF',
        border_width: parseInt(gv('rm-bdr-width')) || 1,
        border_opacity: 18,
        poll_sec: parseInt(gv('rm-poll-sec')) || 2,
        server_url: (gv('rm-server-url') || '').trim()
    };
}

function onRmCfgChange() {
    const setLbl = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setLbl('rm-width-lbl', `${document.getElementById('rm-width')?.value ?? 350} px`);
    setLbl('rm-fs-title-lbl', `${document.getElementById('rm-fs-title')?.value ?? 12} px`);
    setLbl('rm-fs-val-lbl', `${document.getElementById('rm-fs-val')?.value ?? 11} px`);
    setLbl('rm-fs-small-lbl', `${document.getElementById('rm-fs-small')?.value ?? 9} px`);
    setLbl('rm-bg-angle-lbl', `${document.getElementById('rm-bg-angle')?.value ?? 180}°`);
    setLbl('rm-opacity-lbl', `${document.getElementById('rm-opacity')?.value ?? 88}%`);
    setLbl('rm-graph-h-lbl', `${document.getElementById('rm-graph-h')?.value ?? 56} px`);
    setLbl('rm-graph-op-lbl', `${document.getElementById('rm-graph-op')?.value ?? 75}%`);
    setLbl('rm-24h-h-lbl', `${document.getElementById('rm-24h-h')?.value ?? 40} px`);
    setLbl('rm-bar-th-lbl', `${document.getElementById('rm-bar-th')?.value ?? 5} px`);
    setLbl('rm-top-n-lbl', `${document.getElementById('rm-top-n')?.value ?? 5}`);
    setLbl('rm-top-th-lbl', `${document.getElementById('rm-top-th')?.value ?? 3} px`);
    renderRainmeterPreview();
}

function applyRmThemePreset(name) {
    const sc = {
        dark: { bg: '#1A1A20', bg2: '#0D0D12', txt: '#FFFFFF', acc: '#2ECC71' },
        light: { bg: '#F0F2F5', bg2: '#E4E6EB', txt: '#111827', acc: '#10B981' },
        oled: { bg: '#000000', bg2: '#08080A', txt: '#F5F5F5', acc: '#2ECC71' }
    }[name] || { bg: '#1A1A20', bg2: '#0D0D12', txt: '#FFFFFF', acc: '#2ECC71' };

    document.getElementById('rm-bg-color').value = sc.bg;
    document.getElementById('rm-bg-color2').value = sc.bg2;
    document.getElementById('rm-txt-color').value = sc.txt;
    document.getElementById('rm-acc-color').value = sc.acc;
    onRmCfgChange();
}

function syncRmThemeMode() {
    const cs = getComputedStyle(document.documentElement);
    const normHex = v => (/^#[0-9a-f]{6}$/i.test(v.trim()) ? v.trim() : null);
    const bg = normHex(cs.getPropertyValue('--bg-panel')), tx = normHex(cs.getPropertyValue('--text')), ac = normHex(cs.getPropertyValue('--accent'));
    if (bg) document.getElementById('rm-bg-color').value = bg;
    if (tx) document.getElementById('rm-txt-color').value = tx;
    if (ac) document.getElementById('rm-acc-color').value = ac;
    onRmCfgChange();
}

function _fmtSpeedVal(s, unit, prec) {
    const raw = (unit === 'mbps') ? s.up_mbps : ((unit === 'mbs') ? s.up_mbs : s.up_mib);
    return Number(raw || 0).toFixed(prec);
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || {
        qb_status: 'online', up_mib: 42.54, dl_mib: 3.12, up_mbs: 44.6, dl_mbs: 3.27, up_mbps: 356.5, dl_mbps: 26.0,
        channel_cap_mbps: 1000, channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64,
        tuner_mode_name: 'Производительность', tuner_slots: 48, alert_text: 'OK', h_max_gb: 14.2, top_total_gb: 420.5,
        other_gb: 112.0, other_pct: 26.6, other_norm: 45.0
    };
    for (let i = 1; i <= 10; i++) {
        if (!s[`top${i}_name`]) {
            s[`top${i}_name`] = `Torrent #${i}`;
            s[`top${i}_gb`] = (120 / i).toFixed(1);
            s[`top${i}_pct`] = (28 / i).toFixed(1);
            s[`top${i}_norm`] = (100 / i).toFixed(1);
        }
    }

    const unitLbl = { mbps: 'Mbit/s', mbs: 'MB/s' }[c.speed_unit] || 'MiB/s';
    const upVal = _fmtSpeedVal({ up_mbps: s.up_mbps, up_mbs: s.up_mbs, up_mib: s.up_mib }, c.speed_unit, c.speed_precision);
    const dlVal = _fmtSpeedVal({ up_mbps: s.dl_mbps, up_mbs: s.dl_mbs, up_mib: s.dl_mib }, c.speed_unit, c.speed_precision);

    box.style.width = `${c.skin_width}px`;
    box.style.padding = `${c.padding}px`;
    box.style.borderRadius = `${c.border_radius}px`;
    box.style.color = c.text_color;
    box.style.fontFamily = `'${c.font_name}', sans-serif`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';
    box.style.border = `${c.border_width}px solid rgba(255,255,255,${(c.border_opacity/100).toFixed(2)})`;

    const op = (c.bg_opacity / 100).toFixed(2);
    if (c.bg_gradient) {
        box.style.background = `linear-gradient(${c.bg_angle}deg, ${c.bg_color} ${op * 100}%, ${c.bg_color2} ${op * 100}%)`;
    } else {
        const rgb = typeof hexToRgb === 'function' ? hexToRgb(c.bg_color) : { r: 26, g: 26, b: 32 };
        box.style.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${op})`;
    }

    const blocks = {
        header: `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.accent_color}; font-size:${c.font_title_size}px;">⚡ tbr PRO</b><span style="font-size:${c.font_small_size}px; opacity:0.75;">🟢 OK</span></div>`,
        speed_hist: `<div style="margin-bottom:6px;"><div class="row-between" style="margin-bottom:4px;"><b style="color:${c.graph_up_color}; font-size:${c.font_val_size}px;">UP: ${upVal} ${unitLbl}</b><span style="color:${c.graph_dl_color}; font-size:${c.font_val_size}px;">DL: ${dlVal} ${unitLbl}</span></div>` +
            (c.show_graph ? `<svg viewBox="0 0 260 ${c.graph_height}" preserveAspectRatio="none" style="width:100%; height:${c.graph_height}px; background:rgba(0,0,0,0.3); border-radius:4px;"><polygon points="0,${c.graph_height} 35,38 70,25 105,32 140,12 175,20 210,10 260,16 260,${c.graph_height}" fill="${c.graph_up_color}" fill-opacity="${(c.graph_opacity/100).toFixed(2)}"/><polyline fill="none" stroke="${c.graph_up_color}" stroke-width="2" points="0,${c.graph_height*0.7} 35,38 70,25 105,32 140,12 175,20 210,10 260,16"/></svg>` : '') + `</div>`,
        bars_24h: c.show_24h_bars ? `<div style="margin-bottom:6px;"><div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:3px;">Отдача за 24ч (${c.scale_24h})</div><div style="display:flex; gap:2px; height:${c.graph_24h_height}px;">${Array.from({length:24}, (_, i) => `<div style="flex:1; height:100%; display:flex; align-items:flex-end; background:rgba(255,255,255,0.06);"><div style="width:100%; height:${20 + (i*17)%75}%; background:${c.graph_24h_color};"></div></div>`).join('')}</div></div>` : '',
        gauges: `<div style="margin-bottom:6px;">` +
            (c.show_channel_bar ? `<div style="font-size:${c.font_small_size}px; opacity:0.75;">Канал: ${s.channel_pct}%</div><div style="height:${c.bar_thickness}px; background:rgba(255,255,255,0.15); border-radius:2px; margin:2px 0 5px;"><div style="height:100%; width:${s.channel_pct}%; background:${c.channel_bar_color};"></div></div>` : '') +
            (c.show_disk ? `<div style="font-size:${c.font_small_size}px; color:${c.disk_bar_color};">Диск ${escapeHtml(s.disk_path)} ${s.disk_free_gb} GiB (${s.disk_used_pct}%)</div><div style="height:${c.bar_thickness}px; background:rgba(255,255,255,0.15); border-radius:2px; margin:2px 0 5px;"><div style="height:100%; width:${s.disk_used_pct}%; background:${c.disk_bar_color};"></div></div>` : '') + `</div>`,
        tuner: `<div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:6px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`,
        top_n: c.show_top5 ? `<div style="margin-bottom:4px;"><div style="font-size:${c.font_small_size}px; color:${c.accent_color}; font-weight:700; margin-bottom:3px;">Топ-${c.top_n} (${c.top_group_by}, ${c.scale_top})</div>` +
            Array.from({length: c.top_n}, (_, i) => {
                const idx = i + 1, nm = s[`top${idx}_name`] || '-', gb = s[`top${idx}_gb`] || 0, pct = s[`top${idx}_pct`] || 0, norm = s[`top${idx}_norm`] || pct;
                return `<div style="font-size:${c.font_small_size}px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${idx}. ${escapeHtml(nm)} — ${gb}G (${pct}%)</div><div style="height:${c.top_bar_thickness}px; background:rgba(255,255,255,0.12); margin:2px 0 4px;"><div style="height:100%; width:${norm}%; background:${c.top_bar_color};"></div></div>`;
            }).join('') +
            (c.show_other ? `<div style="font-size:${c.font_small_size}px; opacity:0.75;">Остальные — ${s.other_gb}G (${s.other_pct}%)</div><div style="height:${c.top_bar_thickness}px; background:rgba(255,255,255,0.12); margin-top:2px;"><div style="height:100%; width:${s.other_norm || 30}%; background:#95a5a6;"></div></div>` : '') + `</div>` : ''
    };

    if (c.columns === 1) {
        box.innerHTML = (c.block_order || []).map(k => blocks[k] || '').join('');
    } else {
        const half = Math.ceil((c.block_order || []).length / 2);
        const lHtml = (c.block_order || []).slice(0, half).map(k => blocks[k] || '').join('');
        const rHtml = (c.block_order || []).slice(half).map(k => blocks[k] || '').join('');
        box.innerHTML = `<div style="display:grid; grid-template-columns:1fr 1fr; gap:${c.padding}px;"><div>${lHtml}</div><div>${rHtml}</div></div>`;
    }
}

async function saveRainmeterCfg() {
    const res = await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    if (res.ok) { alert('✅ Настройки сохранены'); loadRainmeterTab(); }
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box');
    if (box) box.innerHTML = '⏳ Проверка Rainmeter, скачивание шрифтов...';
    const res = await api('/api/rainmeter/prepare', 'POST');
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    if (d.downloaded?.path) {
        _rmLastInstallerPath = d.downloaded.path;
        document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden');
    }
    alert(d.success ? '✅ Все шрифты и окружение готовы!' : (d.error || 'Ошибка'));
}

async function launchRainmeterExe() {
    if (!_rmLastInstallerPath) return;
    const res = await api('/api/rainmeter/launch_installer', 'POST', { path: _rmLastInstallerPath });
    alert((await res.json()).message || 'Готово');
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

async function saveNewRmPreset() {
    const name = prompt('Название нового пресета виджета:');
    if (!name || !name.trim()) return;
    const res = await api('/api/rainmeter/presets', 'POST', { name: name.trim(), config: _collectRmCfg() });
    const d = await res.json();
    if (d.success) {
        _rmPresetsList = d.presets || [];
        _renderRmPresetsDropdown();
        alert('✅ Пресет сохранён в БД!');
    }
}

async function loadChosenRmPreset(pId) {
    if (!pId) return;
    const res = await api('/api/rainmeter/presets/load', 'POST', { id: parseInt(pId) });
    const d = await res.json();
    if (d.success && d.config) {
        _applyRmCfgToForm(d.config);
        alert('✅ Пресет загружен в конструктор');
    }
}

async function deleteChosenRmPreset() {
    const sel = document.getElementById('rm-presets-select');
    const pId = sel?.value;
    if (!pId || !confirm('Удалить выбранный пресет?')) return;
    const res = await api('/api/rainmeter/presets/delete', 'POST', { id: parseInt(pId) });
    const d = await res.json();
    if (d.success) {
        _rmPresetsList = d.presets || [];
        _renderRmPresetsDropdown();
    }
}
```

#### `v`
```python
# VREIFY_PROJECT.PY
import os
import sys

REQUIRED_FILES = [
    "VERSION",
    "core/version.py", "core/ui_defaults.py", "core/app_state_db.py", "core/updater.py",
    "core/keep_awake.py", "core/reliability.py", "core/disaster_recovery.py",
    "core/torrent_diff.py", "core/orphan_scanner.py", "core/private_vault.py",
    "core/smart_timers.py", "core/dnd_digest.py", "core/smart_tagging.py",
    "core/torrent_targets.py", "core/tracker_inspector.py", "core/health_score.py",
    "core/analytics_insights.py", "core/records_service.py", "core/achievements.py",
    "core/disk_monitor.py", "core/sessions.py", "core/soft_trash.py",
    "core/config_vault.py", "core/env_doctor.py", "core/profiles_auth.py",
    "core/qb_actions.py", "core/automation_eval.py", "core/history_queries.py",
    "core/tuner_presets.py", "core/tuner_db.py", "core/tuner_telemetry.py",
    "core/tuner_switcher.py", "core/tuner_engine.py",
    "core/desktop_snapshot.py", "core/rainmeter_env.py", "core/rainmeter_fonts.py",
    "core/rainmeter_presets.py", "core/rainmeter_templates.py", "core/rainmeter_gen.py",
    "core/hygiene_trackers.py", "core/hygiene_disk.py", "core/torrent_archiver.py",
    "core/tracker_replacer.py", "core/batch_relocate.py", "core/path_remapper.py",
    "core/network_tools.py", "core/webhooks_bundler.py", "core/undo_presets.py",
    "core/preflight_inbox.py", "core/autopilot_extras.py", "core/saved_views.py",
    "core/deep_analytics.py", "core/swarm_analytics.py", "core/wrapped_service.py",
    "core/lineage_notes_events.py", "core/file_fts_index.py",
    "core/hdd_smart_queue.py", "core/rss_dedup.py", "core/mediainfo_lite.py",
    "web/errors.py",
    "web/routes/system_bp.py", "web/routes/tools_bp.py", "web/routes/timers_bp.py",
    "web/routes/insights_bp.py", "web/routes/social_bp.py", "web/routes/safety_bp.py",
    "web/routes/hygiene_bp.py", "web/routes/batch_bp.py", "web/routes/net_ops_bp.py",
    "web/routes/inbox_ops_bp.py", "web/routes/deep_analytics_bp.py",
    "web/routes/ux_bp.py", "web/routes/hardcore_bp.py", "web/routes/merger_bp.py",
    "web/routes/tuner_bp.py", "web/routes/rainmeter_bp.py",
    "web/templates/error.html", "web/templates/kiosk.html",
    "web/templates/partials/tab_tools.html", "web/templates/partials/tab_hygiene_cards.html",
    "web/templates/partials/tab_net_ops.html", "web/templates/partials/tab_auto_extras.html",
    "web/templates/partials/tab_analytics_deep.html", "web/templates/partials/modal_system.html",
    "web/templates/partials/tab_tuner.html", "web/templates/partials/tab_rainmeter.html",
    "web/static/system_tools.js", "web/static/merger_tools.js", "web/static/timers_ui.js",
    "web/static/palette_targets.js", "web/static/analytics_insights.js", "web/static/social_ui.js",
    "web/static/smart_calc.js", "web/static/safety_ui.js", "web/static/hygiene_ui.js",
    "web/static/phase3_ui.js", "web/static/phase4_ui.js", "web/static/hardcore_ui.js",
    "web/static/torrents_merger.js", "web/static/analytics_charts_render.js",
    "web/static/tuner_ui.js", "web/static/tuner_rules_ui.js", "web/static/rainmeter_ui.js",
]

missing = [f for f in REQUIRED_FILES if not os.path.isfile(f)]
if missing:
    print("❌ НЕ ХВАТАЕТ ФАЙЛОВ:")
    for f in missing:
        print("  -", f)
    sys.exit(1)

print(f"✅ Все {len(REQUIRED_FILES)} файлов на месте!")
try:
    import web.app  # noqa: F401
    import main     # noqa: F401
    print("✅ Тестовый импорт web.app и main прошёл успешно! Можно собирать .exe через build.bat.")
except Exception as e:
    print(f"❌ Ошибка импорта: {e}")
    sys.exit(1)
```

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py` и `python v`, перезапускай `tbr` и заходи во вкладку **«Инструменты → Виджет для рабочего стола (Rainmeter)»**!  
Теперь конструктор виджета по гибкости встал в один ряд с вкладкой «Аналитика»: выбирай любые шрифты, строй градиенты под обои, крути логарифмическую шкалу `log10` и порядок блоков, сохраняй пресеты и жми **«⚡ Установить в Rainmeter»**! 🚀