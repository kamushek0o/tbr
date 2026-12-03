Красота — по выводу сразу видны все три детали:
1. В тех 7 файлах `SEARCH/REPLACE` не совпал (видимо, часть их уже менялась раньше). Отдаём их **целиком**, чтобы вообще не зависеть от состояния диска.
2. Три файла (`desktop_snapshot.py`, `rainmeter_gen.py`, `tuner_engine.py`) чуть вылезли за 300 строк — распиливаем их на хелперы (`desktop_metrics.py`, `tuner_math.py` + `rainmeter_presets.py`), чтобы **каждый файл был строго < 300 строк**.
3. В `tests_smoke.py` упал assert на URL, потому что в `.ini` адрес подставляется через переменные Rainmeter (`ServerURL=http://127.0.0.1:5000`, `ApiToken=...`, `URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#`) — правим тест!

### План
1. **Декомпозиция < 300 строк:** выносим расчёт метрик в `core/desktop_metrics.py`, математику тюнера в `core/tuner_math.py`, а конфиг Rainmeter в `core/rainmeter_presets.py` (с реэкспортом, чтобы импорты не сломались).
2. **Полная выкладка 7 файлов:** `core/tuner_presets.py`, `web/app.py`, `tab_tuner.html`, `tuner_ui.js`, `tab_automation.html`, `automation.js`, `common.js` — целиком с ТЗ #59 и `console.error` в консоли браузера.
3. **Тесты и верификатор:** фикс `tests_smoke.py` и регистрация новых хелперов в `v`.

---

#### `core/desktop_metrics.py`
```python
# core/desktop_metrics.py
import json
import math
import time
import datetime
import urllib.parse
from utils.config import cfg
from core.private_vault import get_hidden_hashes, get_vault_settings
from core.scheduler import MIN_DELTA_SEC

_HOURLY_CACHE_TS = 0.0
_HOURLY_CACHE_KEY = ''
_HOURLY_BUCKETS = [0.0] * 24
_HOURLY_MAX_GB = 0.0
_TOP10_CACHE_TS = 0.0
_TOP10_CACHE_KEY = ''
_TOP10_CACHE_DATA = None


def invalidate_metrics_cache():
    global _HOURLY_CACHE_TS, _HOURLY_CACHE_KEY, _TOP10_CACHE_TS, _TOP10_CACHE_KEY, _TOP10_CACHE_DATA
    _HOURLY_CACHE_TS = 0.0
    _HOURLY_CACHE_KEY = ''
    _TOP10_CACHE_TS = 0.0
    _TOP10_CACHE_KEY = ''
    _TOP10_CACHE_DATA = None


def refresh_24h_buckets_if_due(scale_24h=None):
    global _HOURLY_CACHE_TS, _HOURLY_CACHE_KEY, _HOURLY_BUCKETS, _HOURLY_MAX_GB
    now = time.time()
    if scale_24h is None:
        try:
            scale_24h = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('scale_24h', 'lin')
        except Exception:
            scale_24h = 'lin'
    sc = 'log10' if scale_24h == 'log10' else 'lin'
    if _HOURLY_CACHE_KEY == sc and (now - _HOURLY_CACHE_TS) < 30.0:
        return _HOURLY_BUCKETS, _HOURLY_MAX_GB
    _HOURLY_CACHE_TS = now
    _HOURLY_CACHE_KEY = sc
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
        is_log = (sc == 'log10')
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


def compute_top10_cached(live, group_by, period, scale_top=None):
    global _TOP10_CACHE_TS, _TOP10_CACHE_KEY, _TOP10_CACHE_DATA
    now = time.time()
    if scale_top is None:
        try:
            scale_top = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('scale_top', 'lin')
        except Exception:
            scale_top = 'lin'
    sc_top = 'log10' if scale_top == 'log10' else 'lin'
    cache_key = f"{group_by}_{period}_{sc_top}"
    if _TOP10_CACHE_DATA is not None and _TOP10_CACHE_KEY == cache_key and (now - _TOP10_CACHE_TS) < 30.0:
        return _TOP10_CACHE_DATA

    hidden = get_hidden_hashes(live) if live else set()
    vault_tags = set(get_vault_settings().get('tags') or [])

    deltas_map = None
    if period in ('1d', '7d', '30d'):
        try:
            from core.summary_tracker import summary_tracker
            days = {'1d': 1, '7d': 7, '30d': 30}.get(period, 1)
            deltas_map = summary_tracker.db.get_torrents_positive_deltas(now - (days * 86400))
        except Exception:
            deltas_map = None

    buckets = {}
    for raw_h, v in (live or {}).items():
        hl = raw_h.lower()
        if hl in hidden:
            continue
        up = int(deltas_map.get(hl, 0) or 0) if deltas_map is not None else int(v.get('uploaded') or 0)
        if up <= 0:
            continue

        if group_by == 'trackers':
            tr = str(v.get('tracker') or '').strip()
            key = urllib.parse.urlparse(tr).netloc.lower().split(':')[0] if tr else 'DHT / Без трекера'
        elif group_by == 'tags':
            t_list = [tg.strip() for tg in str(v.get('tags') or '').split(',') if tg.strip() and tg.strip().lower() not in vault_tags]
            key = t_list[0] if t_list else 'Без тега'
        else:
            key = str(v.get('name') or hl)
        buckets[key] = buckets.get(key, 0) + up

    total_b = sum(buckets.values())
    sorted_b = sorted(buckets.items(), key=lambda x: x[1], reverse=True)
    top10 = sorted_b[:10]
    rest_b = sum(x[1] for x in sorted_b[10:])
    max_val = top10[0][1] if top10 else 1.0
    is_log = (sc_top == 'log10')
    max_log = math.log10(1.0 + max_val) if max_val > 0 else 1.0

    res = {'top_total_gb': round(total_b / (1024 ** 3), 1), 'top_period': period}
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
    _TOP10_CACHE_KEY = cache_key
    _TOP10_CACHE_DATA = res
    return res
```

#### `core/desktop_snapshot.py`
```python
# core/desktop_snapshot.py
import json
import time
import threading
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.desktop_metrics import (
    invalidate_metrics_cache,
    refresh_24h_buckets_if_due,
    compute_top10_cached as _compute_top10_cached,
)

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_cap_mbs_init = round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2)

_SNAPSHOT = {
    'qb_status': 'waiting', 'qb_port': 0,
    'up_mib': 0.0, 'dl_mib': 0.0, 'up_mbs': 0.0, 'dl_mbs': 0.0,
    'up_mbps': 0.0, 'dl_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init, 'channel_cap_mbs': _cap_mbs_init,
    'channel_pct': 0.0,
    'disk_path': '-', 'disk_free_gb': 0.0, 'disk_total_gb': 0.0, 'disk_free_pct': 0.0, 'disk_used_pct': 0.0,
    'tuner_mode': 'off', 'tuner_mode_name': 'Выключен', 'tuner_slots': 0,
    'alert_level': 'ok', 'alert_text': 'Ожидание...',
    'h_max_gb': 0.0, 'top_group_by': 'torrents', 'top_period': 'all', 'top_total_gb': 0.0,
    'other_gb': 0.0, 'other_pct': 0.0, 'other_norm': 0.0, 'updated_ts': 0,
}
for _i in range(24):
    _SNAPSHOT[f'h{_i}'] = 0.0
for _i in range(1, 11):
    _SNAPSHOT[f'top{_i}_name'] = '-'
    _SNAPSHOT[f'top{_i}_gb'] = 0.0
    _SNAPSHOT[f'top{_i}_pct'] = 0.0
    _SNAPSHOT[f'top{_i}_norm'] = 0.0


def invalidate_desktop_cache():
    invalidate_metrics_cache()


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port, top_group_by=None, top_period=None):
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

    try:
        rm_saved = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
    except Exception:
        rm_saved = {}

    grp = top_group_by or rm_saved.get('top_group_by') or _SNAPSHOT.get('top_group_by', 'torrents')
    if grp not in ('torrents', 'trackers', 'tags'):
        grp = 'torrents'
    per = top_period or rm_saved.get('top_period') or _SNAPSHOT.get('top_period', 'all')
    if per not in ('1d', '7d', '30d', 'all'):
        per = 'all'

    h_buckets, h_max_gb = refresh_24h_buckets_if_due()
    top_data = _compute_top10_cached(live, grp, per)

    snap = {
        'qb_status': qb_st, 'qb_port': int(port or 0),
        'up_mib': round(up_bps / (1024 * 1024), 2), 'dl_mib': round(dl_bps / (1024 * 1024), 2),
        'up_mbs': round(up_bps / 1_000_000.0, 2), 'dl_mbs': round(dl_bps / 1_000_000.0, 2),
        'up_mbps': round((up_bps * 8) / 1_000_000.0, 1), 'dl_mbps': round((dl_bps * 8) / 1_000_000.0, 1),
        'channel_cap_mbps': cap_mbps, 'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '-').replace('=', '-'),
        'disk_free_gb': free_gb, 'disk_total_gb': tot_gb, 'disk_free_pct': free_pct, 'disk_used_pct': used_pct,
        'tuner_mode': t_mode, 'tuner_mode_name': t_name.replace('=', '-'), 'tuner_slots': t_slots,
        'alert_level': al_lvl, 'alert_text': al_txt.replace('=', '-'),
        'h_max_gb': h_max_gb, 'top_group_by': grp, 'top_period': per,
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


def get_preview_snapshot(top_group_by=None, top_period=None, scale_24h=None, scale_top=None):
    snap = get_desktop_snapshot()
    try:
        from core.qb_api import detect_qbittorrent_port, get_live_torrent_info
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
    except Exception:
        live = {}

    grp = top_group_by if top_group_by in ('torrents', 'trackers', 'tags') else snap.get('top_group_by', 'torrents')
    per = top_period if top_period in ('all', '1d', '7d', '30d') else snap.get('top_period', 'all')
    h_buckets, h_max_gb = refresh_24h_buckets_if_due(scale_24h=scale_24h)
    top_data = _compute_top10_cached(live, grp, per, scale_top=scale_top)

    snap['h_max_gb'] = h_max_gb
    snap['top_group_by'] = grp
    snap['top_period'] = per
    for i in range(24):
        snap[f'h{i}'] = h_buckets[i]
    snap.update(top_data)

    with _LOCK:
        _SNAPSHOT.update(snap)
    return snap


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

#### `core/rainmeter_presets.py`
```python
# core/rainmeter_presets.py
import json
import time
from copy import deepcopy
from utils.config import cfg
from core.app_state_db import app_state_db
from utils.helpers import write_error_log

DEFAULT_BLOCK_ORDER = ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n']

DEFAULT_RM_CONFIG = {
    'layout': 'radar', 'columns': 1, 'skin_width': 350,
    'speed_unit': 'mib', 'speed_precision': 2,
    'scale_24h': 'lin', 'scale_top': 'lin',
    'top_n': 5, 'show_other': True,
    'show_speed': True, 'show_graph': True, 'show_24h_bars': True,
    'show_channel_bar': True, 'show_disk': True, 'show_qb_status': True,
    'show_tuner': True, 'show_top5': True,
    'top_group_by': 'torrents', 'top_period': 'all',
    'block_order': DEFAULT_BLOCK_ORDER,
    'graph_mode': 'up_dl', 'graph_height': 56, 'graph_24h_height': 40,
    'bar_thickness': 5, 'top_bar_thickness': 3,
    'graph_up_color': '#2ECC71', 'graph_dl_color': '#3498DB', 'graph_24h_color': '#9B59B6',
    'channel_bar_color': '#2ECC71', 'disk_bar_color': '#E67E22', 'top_bar_color': '#F39C12',
    'graph_opacity': 75, 'graph_grid': True, 'disk_warn_gb': 20, 'theme_mode': 'custom',
    'bg_color': '#1A1A20', 'bg_gradient': False, 'bg_color2': '#0D0D12', 'bg_angle': 180,
    'text_color': '#FFFFFF', 'accent_color': '#2ECC71',
    'border_color': '#FFFFFF', 'border_opacity': 18, 'border_width': 1,
    'bg_opacity': 88, 'frosted_glass': True, 'border_radius': 12, 'padding': 12,
    'font_name': 'Segoe UI', 'font_title_size': 12, 'font_val_size': 11, 'font_small_size': 9,
    'poll_sec': 2, 'server_url': ''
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
    if cur.get('top_period') not in ('all', '1d', '7d', '30d'):
        cur['top_period'] = 'all'
    if cur.get('top_group_by') not in ('torrents', 'trackers', 'tags'):
        cur['top_group_by'] = 'torrents'
    if not isinstance(cur.get('block_order'), list) or not cur['block_order']:
        cur['block_order'] = list(DEFAULT_BLOCK_ORDER)
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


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
                    out.append({'id': r['id'], 'name': r['name'], 'config': cfg_d, 'created_at': r['created_at']})
                return out
        except Exception:
            return []


def save_rm_preset(name, config_dict):
    clean_name = str(name or 'Пресет').strip()[:48] or 'Пресет'
    cfg_json = json.dumps(config_dict or {}, ensure_ascii=False)
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO rainmeter_presets (name, config_json, created_at) VALUES (?, ?, ?)",
                    (clean_name, cfg_json, time.time())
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

#### `core/rainmeter_gen.py`
```python
# core/rainmeter_gen.py
import os
import io
import struct
import zipfile
from utils.config import cfg
from core.version import get_app_version
from core.rainmeter_env import (
    get_rainmeter_skins_dir, find_rainmeter_exe, refresh_rainmeter_cli
)
from core.rainmeter_fonts import collect_font_bytes, ensure_skin_fonts
from core.rainmeter_presets import (  # noqa: F401
    DEFAULT_BLOCK_ORDER, DEFAULT_RM_CONFIG, get_saved_rm_config, save_rm_config
)
from core.rainmeter_templates import (
    build_header_block, build_speed_hist_block, build_bars_24h_block,
    build_gauges_block, build_tuner_block, build_topn_block
)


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
    w, pad, rad = int(c.get('skin_width', 350)), int(c.get('padding', 12)), int(c.get('border_radius', 12))
    cols = 2 if c.get('columns') == 2 else 1

    fs_title, fs_val, fs_small = int(c.get('font_title_size', 12)), int(c.get('font_val_size', 11)), int(c.get('font_small_size', 9))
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

    has_qb_st = bool(c.get('show_qb_status', True) and layout != 'compact')
    finish_act = (
        'FinishAction=[!SetOption MeterQbStatus Text "%1 (%2)"][!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
        if has_qb_st else
        'FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
    )
    err_acts = [
        'OnConnectErrorAction=[!SetOption MeterQbStatus Text "offline (Нет связи с tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeterQbStatus Text "offline (Ошибка HTTP tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
    ] if has_qb_st else []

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
        finish_act, *err_acts,
        "", "[StyleText]", "FontFace=#FontName#", f"FontSize={fs_val}", "FontColor=#TxtCol#", "AntiAlias=1",
    ]

    block_order = [b for b in c.get('block_order', DEFAULT_BLOCK_ORDER) if b in DEFAULT_BLOCK_ORDER]
    for b in DEFAULT_BLOCK_ORDER:
        if b not in block_order:
            block_order.append(b)

    meters, ver = [], get_app_version()

    def _emit_block(b_id, bw, bx_pad, cur_y):
        if b_id == 'header':
            return build_header_block(c, layout, bw, bx_pad, cur_y, fs_title, fs_small, ver)
        if b_id == 'speed_hist':
            return build_speed_hist_block(c, bw, bx_pad, cur_y, fs_val, fs_small, cap_def, sp_key, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t))
        if b_id == 'bars_24h':
            return build_bars_24h_block(c, bw, bx_pad, cur_y, fs_small)
        if b_id == 'gauges':
            return build_gauges_block(c, bw, bx_pad, cur_y, fs_small, fs_title, cap_mbps)
        if b_id == 'tuner':
            return build_tuner_block(c, bw, bx_pad, cur_y, fs_small)
        if b_id == 'top_n':
            return build_topn_block(c, bw, bx_pad, cur_y, fs_small)
        return [], cur_y

    if cols == 1:
        y = pad
        for b_id in block_order:
            blk, y = _emit_block(b_id, w, pad, y)
            meters += blk
        skin_h = max(60, y + pad - 4)
    else:
        col_w = (w - pad * 3) // 2
        half = (len(block_order) + 1) // 2
        y_l, y_r = pad, pad
        for b_id in block_order[:half]:
            blk, y_l = _emit_block(b_id, pad + col_w, pad, y_l)
            meters += blk
        r_pad = pad * 2 + col_w
        for b_id in block_order[half:]:
            blk, y_r = _emit_block(b_id, w, r_pad, y_r)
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

#### `core/tuner_math.py`
```python
# core/tuner_math.py


def pct_to_bps(pct, max_chan_bps):
    p = max(0, int(pct or 0))
    if p <= 0 or p >= 100:
        return 0
    return max(1024, int(max_chan_bps * (p / 100.0)))


def compute_derived_limits(max_up, prof, max_chan_bps, squeezed=False, act_up_val=None, baseline=None):
    mu = max(int(prof.get('max_uploads_min', 4)), min(int(prof.get('max_uploads_max', 150)), int(max_up)))
    if prof.get('per_torrent_up_auto', True):
        pt_up = max(int(prof.get('per_torrent_up_min', 2)), min(int(prof.get('per_torrent_up_max', 40)), int(round(mu * 0.28))))
    else:
        pt_up = int(prof.get('per_torrent_up_max', 15))

    if prof.get('max_connec_auto', True):
        mc = max(int(prof.get('max_connec_min', 16)), min(int(prof.get('max_connec_max', 600)), mu * 4))
    else:
        mc = int(prof.get('max_connec_max', 200))

    pt_con = max(int(prof.get('per_torrent_connec_min', 8)), min(int(prof.get('per_torrent_connec_max', 150)), int(round(mc * 0.22))))

    if squeezed and prof.get('squeeze_enabled'):
        up_lim = pct_to_bps(prof.get('squeeze_up_pct', 40), max_chan_bps)
        dl_lim = pct_to_bps(prof.get('squeeze_dl_pct', 40), max_chan_bps)
    else:
        up_lim = pct_to_bps(prof.get('up_limit_pct', 0), max_chan_bps)
        dl_lim = pct_to_bps(prof.get('dl_limit_pct', 0), max_chan_bps)

    res = {
        'max_uploads': mu, 'max_uploads_per_torrent': pt_up,
        'max_connec': mc, 'max_connec_per_torrent': pt_con,
        'up_limit': up_lim, 'dl_limit': dl_lim,
    }
    act_mode = prof.get('active_uploads_mode', 'keep')
    if act_mode == 'fixed':
        res['max_active_uploads'] = int(prof.get('active_uploads_min', 10))
    elif act_mode == 'range':
        if act_up_val is not None:
            res['max_active_uploads'] = max(int(prof.get('active_uploads_min', 3)), min(int(prof.get('active_uploads_max', 20)), int(act_up_val)))
        else:
            res['max_active_uploads'] = int(prof.get('active_uploads_max', 15))
    elif baseline and 'max_active_uploads' in baseline:
        res['max_active_uploads'] = int(baseline['max_active_uploads'])
    return res


def evaluate_guards(prof, tel):
    g = prof.get('guards') or {}
    warn, crit, green = [], False, True

    d = g.get('disk') or {}
    if d.get('enabled'):
        if tel['disk_busy'] >= float(d.get('warn', 80)):
            warn.append(f"Диск {tel['disk_busy']}%")
        if tel['disk_busy'] >= float(d.get('crit', 95)):
            crit = True
        if tel['disk_busy'] > float(d.get('recover', 50)):
            green = False

    c = g.get('cpu') or {}
    if c.get('enabled'):
        if tel['cpu_ext'] >= float(c.get('warn', 70)):
            warn.append(f"Проц {tel['cpu_ext']}%")
        if tel['cpu_ext'] >= 95.0:
            crit = True
        if tel['cpu_ext'] > float(c.get('recover', 45)):
            green = False

    r = g.get('ram') or {}
    if r.get('enabled'):
        if tel['ram_free'] < float(r.get('min_free', 15)):
            warn.append(f"RAM своб. {tel['ram_free']}%")
        if tel['ram_free'] < max(5.0, float(r.get('min_free', 15)) * 0.5):
            crit = True
        if tel['ram_free'] < float(r.get('recover_free', 25)):
            green = False

    n = g.get('net') or {}
    if n.get('enabled'):
        if tel['net_ext_pct'] >= float(n.get('warn_pct', 30)):
            warn.append(f"Сеть {tel['net_ext_pct']}%")
        if tel['net_ext_pct'] > float(n.get('recover_pct', 15)):
            green = False

    return warn, crit, green
```

#### `core/tuner_engine.py`
```python
# core/tuner_engine.py
import json
import time
import threading
from utils.config import cfg
from utils.helpers import write_log, write_error_log
from core.qb_api import (
    detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info,
    get_transfer_info, get_qb_preferences, set_qb_preferences
)
from core.tuner_db import (
    ALLOWED_PREFS_KEYS, get_tuner_state, update_tuner_state,
    get_tuner_profiles_map, list_switch_rules, add_tuner_history
)
from core.tuner_math import compute_derived_limits, evaluate_guards
from core.tuner_telemetry import telemetry_collector
from core.tuner_switcher import auto_switch_engine
from core.desktop_snapshot import update_desktop_snapshot
from core.win_cache_ctrl import win_cache_ctrl


class AdaptiveTunerEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._warn_streak = 0
        self._last_step_down_ts = 0.0
        self._last_step_up_ts = 0.0
        self._last_telemetry = {}
        self._last_switch_reason = ''

    def get_live_snapshot(self):
        return {'state': get_tuner_state(), 'telemetry': dict(self._last_telemetry), 'switch_reason': self._last_switch_reason}

    def _capture_baseline_if_needed(self, ip, port, st):
        if st.get('dirty_flag') and st.get('baseline'):
            return st['baseline']
        prefs = get_qb_preferences(ip, port)
        if not prefs:
            return None
        base = {k: int(prefs[k]) for k in ALLOWED_PREFS_KEYS if k in prefs and prefs[k] is not None}
        update_tuner_state(baseline_json=json.dumps(base), dirty_flag=1)
        return base

    def restore_baseline(self, reason='Возврат исходных настроек qB'):
        st = get_tuner_state()
        base = st.get('baseline') or {}
        if not st.get('dirty_flag') or not base:
            update_tuner_state(mode='off', dirty_flag=0, active_rule_id=0, last_reason=reason, current_limits_json='{}')
            return True, 'Исходные настройки qB не требовали отката'

        ip, port = detect_qbittorrent_port(cfg.config)
        if port and check_qb_api_alive(ip, port):
            if set_qb_preferences(ip, port, base):
                update_tuner_state(mode='off', dirty_flag=0, active_rule_id=0, last_reason=reason, current_limits_json=json.dumps(base))
                add_tuner_history('off', 'restore', reason, self._last_telemetry, (st.get('current_limits') or {}).get('max_uploads', 0), base.get('max_uploads', 0))
                write_log('automation', f"Авто-тюнер: {reason}")
                return True, 'Исходные настройки qB восстановлены'
        return False, 'qBittorrent недоступен для восстановления настроек'

    def set_mode(self, new_mode, auto_switch=None, is_manual=True, override_policy=None, clear_override=False):
        with self._lock:
            st = get_tuner_state()
            profiles = get_tuner_profiles_map()
            upd = {}
            if auto_switch is not None:
                upd['auto_switch_enabled'] = 1 if auto_switch else 0
            if clear_override:
                upd['manual_override_until'] = 0
                upd['manual_override_mode'] = ''

            if new_mode == 'off':
                upd.update({'mode': 'off', 'manual_override_until': 0, 'manual_override_mode': '', 'active_rule_id': 0})
                update_tuner_state(**upd)
                return self.restore_baseline('Выключен пользователем')

            if new_mode not in profiles:
                return False, 'Профиль не найден'

            if is_manual and (upd.get('auto_switch_enabled', st.get('auto_switch_enabled'))):
                pol = override_policy or st.get('manual_override_policy') or '2h'
                upd['manual_override_policy'] = pol
                upd['manual_override_mode'] = new_mode
                upd['manual_override_until'] = (time.time() + 7200) if pol == '2h' else 0
                auto_switch_engine.mark_manual_override(st.get('active_rule_id', 0))

            p_obj = profiles[new_mode]
            prev_mode = st.get('mode')
            upd['mode'] = new_mode
            upd['current_limits_json'] = '{}'
            upd['last_reason'] = f"Профиль «{p_obj['icon']} {p_obj['name']}»"
            update_tuner_state(**upd)
            self._warn_streak = 0
            if new_mode != prev_mode and (p_obj.get('config') or {}).get('clear_win_cache_on_enter'):
                win_cache_ctrl.on_profile_enter(p_obj['name'])
            return True, f"Активный профиль: {p_obj['name']}"

    def _apply_if_changed(self, ip, port, cur_limits, new_limits, mode, ev_type, reason):
        if not any(cur_limits.get(k) != v for k, v in new_limits.items()):
            return False
        if set_qb_preferences(ip, port, new_limits):
            old_slots = cur_limits.get('max_uploads', 0)
            new_slots = new_limits.get('max_uploads', 0)
            update_tuner_state(current_limits_json=json.dumps(new_limits), last_action_ts=time.time(), last_reason=reason)
            add_tuner_history(mode, ev_type, reason, self._last_telemetry, old_slots, new_slots)
            write_log('automation', f"Авто-тюнер [{mode}] {ev_type}: {reason} (слоты {old_slots}->{new_slots})")
            return True
        return False

    def _tick(self):
        ip, port = detect_qbittorrent_port(cfg.config)
        qb_up = check_qb_api_alive(ip, port) if port else False
        live = get_live_torrent_info(ip, port) if qb_up else {}
        tr = get_transfer_info(ip, port) if qb_up else {}
        st = get_tuner_state()
        profiles = get_tuner_profiles_map()
        mode = st.get('mode')
        if mode != 'off' and mode not in profiles:
            mode = st.get('default_profile_id') or next(iter(profiles.keys()), 'off')

        prof_obj = profiles.get(mode) or profiles.get(st.get('default_profile_id', 'performance')) or {}
        prof = prof_obj.get('config', {})
        target_disk = prof.get('guards', {}).get('disk', {}).get('target_disk', '')
        cur_slots = int((st.get('current_limits') or {}).get('max_uploads') or (st.get('baseline') or {}).get('max_uploads') or 20)

        tel = telemetry_collector.collect(live, tr, cur_slots, target_disk=target_disk)
        self._last_telemetry = tel
        try:
            rm_c = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
        except Exception:
            rm_c = {}
        update_desktop_snapshot(
            live, tr, tel, st, profiles, qb_up, port,
            top_group_by=rm_c.get('top_group_by', 'torrents'),
            top_period=rm_c.get('top_period', 'all')
        )
        win_cache_ctrl.tick_auto_clean()

        if not qb_up:
            return
        if st.get('mode') == 'off':
            if st.get('dirty_flag'):
                self.restore_baseline('Восстановление исходных настроек qB')
            return
        if time.time() < cfg.getint('Panic_Active_Until', 0):
            update_tuner_state(last_reason='Пауза: активен Panic Killswitch')
            return

        base = self._capture_baseline_if_needed(ip, port, st)
        if base is None:
            return

        if st.get('auto_switch_enabled'):
            rules = list_switch_rules()
            sw_pid, sw_reason, _, win_rid = auto_switch_engine.evaluate(st, rules, profiles, tel)
            self._last_switch_reason = sw_reason
            if sw_pid in profiles and sw_pid != mode:
                mode = sw_pid
                prof = profiles[mode]['config']
                update_tuner_state(mode=mode, active_rule_id=win_rid, current_limits_json='{}', last_reason=sw_reason)
                add_tuner_history(profiles[mode]['name'], 'auto_switch', sw_reason, tel, cur_slots, cur_slots)
                self._warn_streak = 0
                st['current_limits'] = {}
                if prof.get('clear_win_cache_on_enter'):
                    win_cache_ctrl.on_profile_enter(profiles[mode]['name'])
            elif win_rid != st.get('active_rule_id'):
                update_tuner_state(active_rule_id=win_rid)
        else:
            self._last_switch_reason = ''

        if prof.get('yield_to_turtle', True) and tr.get('use_alt_speed_limits'):
            update_tuner_state(last_reason='Не мешает ручному лимиту скорости в qB')
            return

        cur_limits = st.get('current_limits') or {}
        p_label = profiles.get(mode, {}).get('name', mode)
        if not cur_limits:
            init_lim = compute_derived_limits(prof.get('max_uploads_start', 25), prof, tel['max_channel_bps'], baseline=base)
            self._apply_if_changed(ip, port, {}, init_lim, p_label, 'start', f"Включён профиль «{p_label}»")
            if prof.get('clear_win_cache_on_enter'):
                win_cache_ctrl.on_profile_enter(p_label)
            return

        now = time.time()
        poll_sec = max(2, min(30, int(st.get('poll_interval_sec') or 3)))
        req_streak = 3 if poll_sec <= 4 else 2
        warn_list, is_crit, all_green = evaluate_guards(prof, tel)
        self._warn_streak = (self._warn_streak + 1) if warn_list else 0

        if self._warn_streak >= req_streak and (now - self._last_step_down_ts) >= 18.0:
            self._last_step_down_ts = now
            old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
            new_mu = max(int(prof.get('max_uploads_min', 4)), old_mu - max(5, int(round(old_mu * 0.2))))
            act_up = cur_limits.get('max_active_uploads')
            if is_crit and prof.get('active_uploads_mode') == 'range' and act_up is not None:
                act_up = max(int(prof.get('active_uploads_min', 3)), int(act_up) - 2)
            new_lim = compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=True, act_up_val=act_up, baseline=base)
            update_tuner_state(cooldown_until=now + max(20, int(prof.get('cooldown_sec', 150))))
            self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_down', f"Защита: {', '.join(warn_list)}")
            return

        if (now - self._last_step_up_ts) >= 90.0 and now >= float(st.get('cooldown_until') or 0):
            if all_green and tel['channel_pct'] < float(prof.get('channel_target_min', 80)) and tel['slots_fill_pct'] >= 75.0:
                self._last_step_up_ts = now
                old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
                new_mu = min(int(prof.get('max_uploads_max', 150)), old_mu + max(1, int(prof.get('step_up_size', 4))))
                act_up = cur_limits.get('max_active_uploads')
                if prof.get('active_uploads_mode') == 'range' and act_up is not None:
                    act_up = min(int(prof.get('active_uploads_max', 15)), int(act_up) + 1)
                new_lim = compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=False, act_up_val=act_up, baseline=base)
                self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_up', f"Разгон (канал {tel['channel_pct']}%, пиры {tel['slots_fill_pct']}%)")

    def start(self):
        if self._running:
            return
        self._running = True

        def loop():
            time.sleep(0.5)
            st = get_tuner_state()
            if st.get('dirty_flag') and st.get('mode') == 'off':
                self.restore_baseline('Восстановление исходных настроек при старте tbr')
            while self._running:
                try:
                    self._tick()
                except Exception as e:
                    write_error_log("AdaptiveTunerEngine tick", e)
                poll_sec = max(2, min(30, int(get_tuner_state().get('poll_interval_sec') or 3)))
                for _ in range(poll_sec):
                    if not self._running:
                        return
                    time.sleep(1)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop_and_restore(self):
        self._running = False
        st = get_tuner_state()
        if st.get('dirty_flag'):
            self.restore_baseline('Штатный откат при выходе tbr')


tuner_engine = AdaptiveTunerEngine()
```

---

#### `core/tuner_presets.py`
```python
# core/tuner_presets.py
from copy import deepcopy

BASE_PROFILE_TEMPLATE = {
    'max_uploads_min': 10, 'max_uploads_max': 60, 'max_uploads_start': 25,
    'per_torrent_up_min': 3, 'per_torrent_up_max': 20, 'per_torrent_up_auto': True,
    'max_connec_min': 40, 'max_connec_max': 250, 'max_connec_auto': True,
    'per_torrent_connec_min': 10, 'per_torrent_connec_max': 60,
    'active_uploads_mode': 'keep', 'active_uploads_min': 6, 'active_uploads_max': 20,
    'channel_target_min': 80, 'channel_target_max': 100,
    'up_limit_pct': 0, 'dl_limit_pct': 0,
    'squeeze_enabled': False, 'squeeze_up_pct': 60, 'squeeze_dl_pct': 60,
    'cooldown_sec': 150, 'step_up_size': 4,
    'yield_to_turtle': True,
    'clear_win_cache_on_enter': False,
    'guards': {
        'disk': {'enabled': False, 'target_disk': '', 'warn': 80, 'crit': 95, 'recover': 60},
        'cpu':  {'enabled': False, 'warn': 80, 'recover': 60},
        'ram':  {'enabled': True,  'min_free': 10, 'recover_free': 18},
        'net':  {'enabled': False, 'warn_pct': 30, 'recover_pct': 15},
    }
}

BUILTIN_PRESETS = [
    {
        'id': 'turbo_night', 'name': 'Турбо / Ночь', 'icon': '🚀',
        'config': {
            'max_uploads_min': 20, 'max_uploads_max': 150, 'max_uploads_start': 60,
            'per_torrent_up_min': 5, 'per_torrent_up_max': 45, 'per_torrent_up_auto': True,
            'max_connec_min': 80, 'max_connec_max': 600, 'max_connec_auto': True,
            'per_torrent_connec_min': 20, 'per_torrent_connec_max': 150,
            'active_uploads_mode': 'keep', 'active_uploads_min': 15, 'active_uploads_max': 50,
            'channel_target_min': 90, 'channel_target_max': 100,
            'up_limit_pct': 0, 'dl_limit_pct': 0, 'squeeze_enabled': False,
            'cooldown_sec': 120, 'step_up_size': 6, 'yield_to_turtle': True,
            'guards': {
                'disk': {'enabled': False, 'target_disk': '', 'warn': 90, 'crit': 98, 'recover': 75},
                'cpu':  {'enabled': False, 'warn': 90, 'recover': 70},
                'ram':  {'enabled': True,  'min_free': 8,  'recover_free': 15},
                'net':  {'enabled': False, 'warn_pct': 50, 'recover_pct': 30},
            }
        }
    },
    {
        'id': 'performance', 'name': 'Производительность', 'icon': '⚡',
        'config': {
            'max_uploads_min': 30, 'max_uploads_max': 80, 'max_uploads_start': 40,
            'per_torrent_up_min': 4, 'per_torrent_up_max': 25, 'per_torrent_up_auto': True,
            'max_connec_min': 120, 'max_connec_max': 320, 'max_connec_auto': True,
            'per_torrent_connec_min': 15, 'per_torrent_connec_max': 80,
            'active_uploads_mode': 'keep', 'active_uploads_min': 10, 'active_uploads_max': 30,
            'channel_target_min': 85, 'channel_target_max': 100,
            'up_limit_pct': 0, 'dl_limit_pct': 0, 'squeeze_enabled': False,
            'cooldown_sec': 150, 'step_up_size': 5, 'yield_to_turtle': True,
            'guards': {
                'disk': {'enabled': True,  'target_disk': '', 'warn': 80, 'crit': 92, 'recover': 60},
                'cpu':  {'enabled': True,  'warn': 85, 'recover': 65},
                'ram':  {'enabled': True,  'min_free': 10, 'recover_free': 18},
                'net':  {'enabled': False, 'warn_pct': 45, 'recover_pct': 25},
            }
        }
    },
    {
        'id': 'balance', 'name': 'Баланс / Дневной', 'icon': '⚖️',
        'config': {
            'max_uploads_min': 15, 'max_uploads_max': 45, 'max_uploads_start': 25,
            'per_torrent_up_min': 3, 'per_torrent_up_max': 15, 'per_torrent_up_auto': True,
            'max_connec_min': 60, 'max_connec_max': 200, 'max_connec_auto': True,
            'per_torrent_connec_min': 12, 'per_torrent_connec_max': 50,
            'active_uploads_mode': 'range', 'active_uploads_min': 6, 'active_uploads_max': 16,
            'channel_target_min': 75, 'channel_target_max': 90,
            'up_limit_pct': 90, 'dl_limit_pct': 90, 'squeeze_enabled': True, 'squeeze_up_pct': 55, 'squeeze_dl_pct': 55,
            'cooldown_sec': 180, 'step_up_size': 3, 'yield_to_turtle': True,
            'guards': {
                'disk': {'enabled': True, 'target_disk': '', 'warn': 70, 'crit': 88, 'recover': 50},
                'cpu':  {'enabled': True, 'warn': 70, 'recover': 45},
                'ram':  {'enabled': True, 'min_free': 15, 'recover_free': 25},
                'net':  {'enabled': True, 'warn_pct': 30, 'recover_pct': 15},
            }
        }
    },
    {
        'id': 'gaming', 'name': 'Игровой (CS2)', 'icon': '🎮',
        'config': {
            'max_uploads_min': 4, 'max_uploads_max': 12, 'max_uploads_start': 8,
            'per_torrent_up_min': 2, 'per_torrent_up_max': 5, 'per_torrent_up_auto': True,
            'max_connec_min': 16, 'max_connec_max': 48, 'max_connec_auto': True,
            'per_torrent_connec_min': 8, 'per_torrent_connec_max': 20,
            'active_uploads_mode': 'range', 'active_uploads_min': 3, 'active_uploads_max': 6,
            'channel_target_min': 60, 'channel_target_max': 80,
            'up_limit_pct': 80, 'dl_limit_pct': 80, 'squeeze_enabled': True, 'squeeze_up_pct': 35, 'squeeze_dl_pct': 35,
            'cooldown_sec': 180, 'step_up_size': 2, 'yield_to_turtle': True, 'clear_win_cache_on_enter': True,
            'guards': {
                'disk': {'enabled': True, 'target_disk': '', 'warn': 55, 'crit': 80, 'recover': 35},
                'cpu':  {'enabled': True, 'warn': 50, 'recover': 35},
                'ram':  {'enabled': True, 'min_free': 20, 'recover_free': 28},
                'net':  {'enabled': True, 'warn_pct': 15, 'recover_pct': 8},
            }
        }
    },
    {
        'id': 'quiet_min', 'name': 'Тихий минимум', 'icon': '🤫',
        'config': {
            'max_uploads_min': 3, 'max_uploads_max': 6, 'max_uploads_start': 4,
            'per_torrent_up_min': 1, 'per_torrent_up_max': 3, 'per_torrent_up_auto': False,
            'max_connec_min': 12, 'max_connec_max': 24, 'max_connec_auto': True,
            'per_torrent_connec_min': 6, 'per_torrent_connec_max': 12,
            'active_uploads_mode': 'fixed', 'active_uploads_min': 2, 'active_uploads_max': 3,
            'channel_target_min': 20, 'channel_target_max': 30,
            'up_limit_pct': 25, 'dl_limit_pct': 25, 'squeeze_enabled': True, 'squeeze_up_pct': 15, 'squeeze_dl_pct': 15,
            'cooldown_sec': 240, 'step_up_size': 1, 'yield_to_turtle': True,
            'guards': {
                'disk': {'enabled': True, 'target_disk': '', 'warn': 40, 'crit': 65, 'recover': 25},
                'cpu':  {'enabled': True, 'warn': 35, 'recover': 20},
                'ram':  {'enabled': True, 'min_free': 25, 'recover_free': 35},
                'net':  {'enabled': True, 'warn_pct': 10, 'recover_pct': 5},
            }
        }
    }
]

POPULAR_APPS_CATALOG = [
    {'category': 'Игры', 'icon': '🎮', 'apps': [
        {'exe': 'cs2.exe', 'name': 'Counter-Strike 2', 'icon': '🔫'}, {'exe': 'dota2.exe', 'name': 'Dota 2', 'icon': '⚔️'},
        {'exe': 'GTA5.exe', 'name': 'GTA V', 'icon': '🚗'}, {'exe': 'VALORANT-Win64-Shipping.exe', 'name': 'Valorant', 'icon': '🎯'},
        {'exe': 'TslGame.exe', 'name': 'PUBG: Battlegrounds', 'icon': '🪖'}, {'exe': 'r5apex.exe', 'name': 'Apex Legends', 'icon': '🦊'},
        {'exe': 'RustClient.exe', 'name': 'Rust', 'icon': '🪨'}, {'exe': 'WorldOfTanks.exe', 'name': 'World of Tanks', 'icon': '🛡️'},
        {'exe': 'javaw.exe', 'name': 'Minecraft (Java)', 'icon': '⛏️'}, {'exe': 'EscapeFromTarkov.exe', 'name': 'Escape from Tarkov', 'icon': '🎒'},
        {'exe': 'FortniteClient-Win64-Shipping.exe', 'name': 'Fortnite', 'icon': '🏗️'}, {'exe': 'Cyberpunk2077.exe', 'name': 'Cyberpunk 2077', 'icon': '🦾'},
    ]},
    {'category': 'Стрим и звонки', 'icon': '🎙️', 'apps': [
        {'exe': 'obs64.exe', 'name': 'OBS Studio', 'icon': '🎥'}, {'exe': 'Discord.exe', 'name': 'Discord', 'icon': '🎧'},
        {'exe': 'Zoom.exe', 'name': 'Zoom', 'icon': '📹'}, {'exe': 'Telegram.exe', 'name': 'Telegram Desktop', 'icon': '✈️'},
        {'exe': 'ms-teams.exe', 'name': 'Microsoft Teams', 'icon': '💼'},
    ]},
    {'category': 'Тяжёлый софт и лаунчеры', 'icon': '🛠️', 'apps': [
        {'exe': 'Adobe Premiere Pro.exe', 'name': 'Premiere Pro', 'icon': '🎬'}, {'exe': 'Resolve.exe', 'name': 'DaVinci Resolve', 'icon': '🎞️'},
        {'exe': 'Photoshop.exe', 'name': 'Adobe Photoshop', 'icon': '🎨'}, {'exe': 'blender.exe', 'name': 'Blender 3D', 'icon': '🧊'},
        {'exe': 'steam.exe', 'name': 'Steam', 'icon': '🚂'}, {'exe': 'EpicGamesLauncher.exe', 'name': 'Epic Games', 'icon': '🏪'},
    ]}
]

APP_FRIENDLY_NAMES = {}
for grp in POPULAR_APPS_CATALOG:
    for app in grp['apps']:
        APP_FRIENDLY_NAMES[app['exe'].lower()] = {'name': app['name'], 'icon': app['icon'], 'exe': app['exe']}


def merge_profile_config(base, patch):
    res = deepcopy(base)
    if not isinstance(patch, dict):
        return res
    for k, v in patch.items():
        if k in res and isinstance(res[k], dict) and isinstance(v, dict):
            res[k] = merge_profile_config(res[k], v)
        else:
            res[k] = v
    return res
```

#### `web/app.py`
```python
# web/app.py
import os
import sys
import time
import threading
from flask import Flask

try:
    import waitress
    from waitress import create_server
    HAS_WAITRESS = True
except ImportError:
    waitress = None
    create_server = None
    HAS_WAITRESS = False

from utils.config import cfg
from utils.helpers import APP_DATA_DIR, write_error_log
from core.torrent_parser import get_live_merged_summaries
from core.summary_tracker import summary_tracker
from core.automation import automation_engine
from core.tuner_engine import tuner_engine
from core.batch_relocate import resume_pending_relocate_if_any
from web.security import register_security
from web.errors import register_error_handlers
from web.routes.torrents_bp import torrents_bp
from web.routes.merger_bp import merger_bp
from web.routes.analytics_bp import analytics_bp
from web.routes.automation_bp import automation_bp
from web.routes.settings_bp import settings_bp
from web.routes.profiles_bp import profiles_bp
from web.routes.widget_bp import widget_bp
from web.routes.system_bp import system_bp
from web.routes.tools_bp import tools_bp
from web.routes.timers_bp import timers_bp
from web.routes.insights_bp import insights_bp
from web.routes.social_bp import social_bp
from web.routes.safety_bp import safety_bp
from web.routes.hygiene_bp import hygiene_bp
from web.routes.batch_bp import batch_bp
from web.routes.net_ops_bp import net_ops_bp
from web.routes.inbox_ops_bp import inbox_ops_bp
from web.routes.deep_analytics_bp import deep_analytics_bp
from web.routes.ux_bp import ux_bp
from web.routes.hardcore_bp import hardcore_bp
from web.routes.tuner_bp import tuner_bp
from web.routes.rainmeter_bp import rainmeter_bp
from web.routes.win_cache_bp import win_cache_bp


def get_resource_path(relative_path):
    base_path = getattr(sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_path, relative_path)


def _get_or_create_secret_key():
    key_file = os.path.join(APP_DATA_DIR, '.flask_secret')
    try:
        if os.path.isfile(key_file):
            with open(key_file, 'rb') as f:
                data = f.read()
            if len(data) >= 24:
                return data
        new_key = os.urandom(32)
        with open(key_file, 'wb') as f:
            f.write(new_key)
        return new_key
    except Exception:
        return os.urandom(24)


app = Flask(
    __name__,
    template_folder=get_resource_path(os.path.join('web', 'templates')),
    static_folder=get_resource_path(os.path.join('web', 'static'))
)
app.secret_key = _get_or_create_secret_key()
app.config['BUILD_VER'] = str(int(time.time()))
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

register_error_handlers(app)
register_security(app)
for bp in (
    torrents_bp, merger_bp, analytics_bp, automation_bp, settings_bp, profiles_bp,
    widget_bp, system_bp, tools_bp, timers_bp, insights_bp, social_bp,
    safety_bp, hygiene_bp, batch_bp, net_ops_bp, inbox_ops_bp,
    deep_analytics_bp, ux_bp, hardcore_bp, tuner_bp, rainmeter_bp, win_cache_bp
):
    app.register_blueprint(bp)


class WebServerController:
    def __init__(self):
        self.server_instance = None
        self._lock = threading.Lock()
        self.current_host = '127.0.0.1'
        self.current_port = 5000

    def start(self, host=None, port=None):
        with self._lock:
            self._start_locked(host, port)

    def _start_locked(self, host=None, port=None):
        h = (host or cfg.get('Web_Host', '127.0.0.1')).strip() or '127.0.0.1'
        p = port or cfg.getint('Web_Port', 5000)

        is_exposed = h not in ('127.0.0.1', 'localhost')
        if is_exposed and not cfg.get('Web_Password', '').strip():
            print("⚠️ Внимание: выбран внешний хост, но пароль не задан! Безопасный откат на 127.0.0.1.")
            h = '127.0.0.1'
            is_exposed = False

        app.config['IS_EXPOSED'] = is_exposed
        self.current_host = h
        self.current_port = p

        summary_tracker.start_auto_export(get_live_merged_summaries)
        automation_engine.start()
        tuner_engine.start()
        resume_pending_relocate_if_any()

        try:
            if HAS_WAITRESS and create_server:
                self.server_instance = create_server(app, host=h, port=p, threads=8)
                engine_name = "Waitress"
            else:
                from werkzeug.serving import make_server
                self.server_instance = make_server(h, p, app, threaded=True)
                engine_name = "Werkzeug (fallback)"

            print(f"🚀 Сервер {engine_name} запущен на http://{h}:{p} (Авторизация: {'ВКЛ' if is_exposed else 'ВЫКЛ'})")

            def serve():
                try:
                    if self.server_instance:
                        if hasattr(self.server_instance, 'run'):
                            self.server_instance.run()
                        else:
                            self.server_instance.serve_forever()
                except Exception as e:
                    write_error_log("WebServer serve error", e)

            threading.Thread(target=serve, daemon=True).start()
        except Exception as e:
            write_error_log("WebServerController Start Error", e)
            print(f"❌ Ошибка запуска веб-сервера на {h}:{p}: {e}")

    def stop(self):
        with self._lock:
            if self.server_instance:
                try:
                    if hasattr(self.server_instance, 'close'):
                        self.server_instance.close()
                    elif hasattr(self.server_instance, 'shutdown'):
                        self.server_instance.shutdown()
                except Exception:
                    pass
                self.server_instance = None

    def restart(self, new_host, new_port):
        def do_restart():
            time.sleep(0.5)
            self.stop()
            with self._lock:
                self._start_locked(new_host, new_port)

        threading.Thread(target=do_restart, daemon=True).start()


web_server = WebServerController()
app.config['WEB_SERVER'] = web_server
```

#### `web/templates/partials/tab_tuner.html`
```html
<!-- Адаптивный авто-тюнер qBittorrent (ТЗ #58 Апгрейд) -->
<div class="card admin-only" id="tuner-main-card">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0; white-space:nowrap;">🎛️ АВТО-ТЮНЕР qB</div>
            <span id="tuner-reason-badge" class="badge badge-pause">Выключен</span>
            <button id="tuner-btn-clear-ov" class="btn btn-secondary btn-xs hidden" onclick="clearTunerOverride()">🔄 Вернуть авто</button>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <div id="tuner-mode-pills" class="row-gap" style="flex-wrap:wrap; gap:4px;"></div>
            <label class="row-gap pointer lbl-xs no-wrap" style="margin-left:4px;"><input type="checkbox" id="tuner-auto-chk" onchange="toggleTunerAutoSwitch()"> <b>Авто</b></label>
            <button class="btn btn-secondary btn-xs" onclick="restoreTunerBaseline()">♻️ Вернуть исходные настройки qB</button>
        </div>
    </div>

    <div class="tuner-telemetry-grid mb-10">
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap" id="tel-disk-title">Загрузка диска</div><div id="tel-disk" class="val-sm">—</div></div>
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Проц (другие прог.)</div><div id="tel-cpu" class="val-sm">—</div></div>
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Запас памяти (RAM)</div><div id="tel-ram" class="val-sm">—</div></div>
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Канал qB</div><div id="tel-chan" class="val-sm accent-txt">—</div></div>
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Сеть (другие прог.)</div><div id="tel-net" class="val-sm">—</div></div>
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Пиров / Заполн.</div><div id="tel-slots" class="val-sm blue-txt">—</div></div>
    </div>

    <div class="scroll-box mb-12" style="max-height:135px; border:1px solid var(--border); border-radius:6px;">
        <table>
            <thead><tr><th>Время</th><th>Профиль</th><th>Событие</th><th>Причина</th><th>Пиры</th></tr></thead>
            <tbody id="tuner-history-tbody"><tr><td colspan="5" class="center-msg">Нет событий</td></tr></tbody>
        </table>
    </div>

    <div class="tuner-columns-grid">
        <div class="tuner-box">
            <div class="row-between mb-8" style="gap:6px;">
                <select id="tp-profile-select" class="form-control grow-1" style="font-weight:700;" onchange="selectTunerProfile(this.value)"></select>
                <div class="row-gap" style="gap:4px; flex-wrap:wrap;">
                    <button class="btn btn-secondary btn-xs" onclick="createNewTunerProfile()">+ Новый</button>
                    <button class="btn btn-secondary btn-xs" onclick="cloneTunerProfile()">📋 Клон</button>
                    <button class="btn btn-secondary btn-xs" onclick="renameTunerProfile()">✏️</button>
                    <button class="btn btn-danger btn-xs" onclick="deleteTunerProfile()">🗑️</button>
                </div>
            </div>
            <div class="row-between mb-8">
                <button class="btn btn-secondary btn-xs" onclick="resetBuiltinTunerPresets()">🔄 Сбросить стандартные</button>
                <button class="btn btn-xs" onclick="saveTunerProfile()">💾 Сохранить профиль</button>
            </div>

            <div class="tuner-section-title">ПИРЫ ОТДАЧИ (СЛОТЫ)</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Мин. пиров</span><input id="tp-mu-min" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field"><span class="lbl-micro">Макс. пиров</span><input id="tp-mu-max" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field"><span class="lbl-micro">Стартовых</span><input id="tp-mu-start" type="number" class="form-control tuner-num-input"></div>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Макс. активных раздач</span>
                    <select id="tp-act-mode" class="form-control" onchange="syncTunerDisabledStates()">
                        <option value="keep">Не менять (эталон)</option>
                        <option value="range">Диапазон Min..Max</option>
                        <option value="fixed">Фиксированное число</option>
                    </select>
                </div>
                <div class="tuner-field" id="wrap-tp-act-min"><span class="lbl-micro">Min</span><input id="tp-act-min" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field" id="wrap-tp-act-max"><span class="lbl-micro">Max</span><input id="tp-act-max" type="number" class="form-control tuner-num-input"></div>
            </div>

            <div class="tuner-section-title">ЦЕЛЬ КАНАЛА И СКОРОСТИ</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Цель (От %)</span><input id="tp-ch-min" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field"><span class="lbl-micro">Цель (До %)</span><input id="tp-ch-max" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field"><span class="lbl-micro">Потолок Up (0=∞)</span><input id="tp-up-pct" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field"><span class="lbl-micro">Потолок DL (0=∞)</span><input id="tp-dl-pct" type="number" class="form-control tuner-num-input"></div>
            </div>

            <div class="tuner-fields-row mb-8 align-end">
                <label class="row-gap pointer lbl-xs no-wrap grow-1" style="padding-bottom:5px;">
                    <input id="tp-sq-en" type="checkbox" onchange="syncTunerDisabledStates()"> <b>Ужимать при перегрузе</b>
                </label>
                <div class="tuner-field" id="wrap-tp-sq-up"><span class="lbl-micro">Сжать Up %</span><input id="tp-sq-up" type="number" class="form-control tuner-num-input"></div>
                <div class="tuner-field" id="wrap-tp-sq-dl"><span class="lbl-micro">Сжать DL %</span><input id="tp-sq-dl" type="number" class="form-control tuner-num-input"></div>
            </div>

            <div class="tuner-section-title">ЗАЩИТА ЖЕЛЕЗА И ИНТЕРНЕТА</div>
            <div class="tuner-guards-list mb-8">
                <div class="tuner-guard-row" id="guard-row-disk">
                    <label class="row-gap pointer lbl-xs tuner-guard-label no-wrap"><input id="tp-g-disk-en" type="checkbox" onchange="syncTunerDisabledStates()"> <span>Загрузка диска</span></label>
                    <div class="tuner-field" style="flex:1.5 1 120px; min-width:105px;"><span class="lbl-micro">Какой диск</span><select id="tp-g-disk-target" class="form-control" style="padding:4px 6px; font-size:11px;" onchange="syncTunerDisabledStates()"></select></div>
                    <div class="tuner-field"><span class="lbl-micro">Тревога %</span><input id="tp-g-disk-warn" type="number" class="form-control tuner-num-input"></div>
                    <div class="tuner-field"><span class="lbl-micro">Крит. %</span><input id="tp-g-disk-crit" type="number" class="form-control tuner-num-input"></div>
                    <div class="tuner-field"><span class="lbl-micro">Возврат %</span><input id="tp-g-disk-rec" type="number" class="form-control tuner-num-input"></div>
                </div>
                <div class="tuner-guard-row" id="guard-row-cpu">
                    <label class="row-gap pointer lbl-xs tuner-guard-label no-wrap"><input id="tp-g-cpu-en" type="checkbox" onchange="syncTunerDisabledStates()"> <span>Проц (другие прог.)</span></label>
                    <div class="tuner-field"><span class="lbl-micro">Тревога %</span><input id="tp-g-cpu-warn" type="number" class="form-control tuner-num-input"></div>
                    <div class="tuner-field"><span class="lbl-micro">Возврат %</span><input id="tp-g-cpu-rec" type="number" class="form-control tuner-num-input"></div>
                </div>
                <div class="tuner-guard-row" id="guard-row-ram">
                    <label class="row-gap pointer lbl-xs tuner-guard-label no-wrap"><input id="tp-g-ram-en" type="checkbox" onchange="syncTunerDisabledStates()"> <span>Запас памяти</span></label>
                    <div class="tuner-field"><span class="lbl-micro">Мин. %</span><input id="tp-g-ram-min" type="number" class="form-control tuner-num-input"></div>
                    <div class="tuner-field"><span class="lbl-micro">Возврат %</span><input id="tp-g-ram-rec" type="number" class="form-control tuner-num-input"></div>
                </div>
                <div class="tuner-guard-row" id="guard-row-net">
                    <label class="row-gap pointer lbl-xs tuner-guard-label no-wrap"><input id="tp-g-net-en" type="checkbox" onchange="syncTunerDisabledStates()"> <span>Сеть (другие прог.)</span></label>
                    <div class="tuner-field"><span class="lbl-micro">Тревога %</span><input id="tp-g-net-warn" type="number" class="form-control tuner-num-input"></div>
                    <div class="tuner-field"><span class="lbl-micro">Возврат %</span><input id="tp-g-net-rec" type="number" class="form-control tuner-num-input"></div>
                </div>
            </div>

            <details class="tuner-details">
                <summary>⚙️ Тонкие настройки пиров и задержек</summary>
                <div class="tuner-details-body">
                    <div class="tuner-fields-row mb-8 align-end">
                        <div class="tuner-field"><span class="lbl-micro">Пиров на раздачу (Min)</span><input id="tp-pt-up-min" type="number" class="form-control tuner-num-input"></div>
                        <div class="tuner-field"><span class="lbl-micro">Пиров на раздачу (Max)</span><input id="tp-pt-up-max" type="number" class="form-control tuner-num-input"></div>
                        <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:5px;"><input id="tp-pt-up-auto" type="checkbox" onchange="syncTunerDisabledStates()"> Авто 28%</label>
                    </div>
                    <div class="tuner-fields-row mb-8 align-end">
                        <div class="tuner-field"><span class="lbl-micro">Соединений (Min)</span><input id="tp-mc-min" type="number" class="form-control tuner-num-input"></div>
                        <div class="tuner-field"><span class="lbl-micro">Соединений (Max)</span><input id="tp-mc-max" type="number" class="form-control tuner-num-input"></div>
                        <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:5px;"><input id="tp-mc-auto" type="checkbox" onchange="syncTunerDisabledStates()"> Авто ×4</label>
                    </div>
                    <div class="tuner-fields-row mb-8">
                        <div class="tuner-field"><span class="lbl-micro">Соед. на раздачу (Min)</span><input id="tp-pt-con-min" type="number" class="form-control tuner-num-input"></div>
                        <div class="tuner-field"><span class="lbl-micro">Соед. на раздачу (Max)</span><input id="tp-pt-con-max" type="number" class="form-control tuner-num-input"></div>
                        <div class="tuner-field"><span class="lbl-micro">Пауза разгона (с)</span><input id="tp-cd-sec" type="number" class="form-control tuner-num-input"></div>
                        <div class="tuner-field"><span class="lbl-micro">Шаг разгона</span><input id="tp-step-up" type="number" class="form-control tuner-num-input"></div>
                    </div>
                    <label class="row-gap pointer lbl-xs no-wrap"><input id="tp-yield-turtle" type="checkbox"> Не мешать ручному лимиту скорости в qB</label>
                    <label class="row-gap pointer lbl-xs no-wrap"><input id="tp-clear-cache" type="checkbox"> 🧹 Разово очищать кэш Windows при входе в профиль</label>
                </div>
            </details>
        </div>

        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">🧠 АВТОПЕРЕКЛЮЧЕНИЕ ПРОФИЛЕЙ</span>
                <button class="btn btn-xs" onclick="saveTunerGlobalSettings()">💾 Общие</button>
            </div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1"><span class="lbl-micro">Профиль по умолчанию</span><select id="tr-def-profile" class="form-control"></select></div>
                <div class="tuner-field"><span class="lbl-micro">Опрос ПК (сек)</span><input id="tr-poll-sec" type="number" min="2" max="30" class="form-control tuner-num-input" value="3"></div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Если я переключил вручную:</span>
                    <select id="tr-ov-policy" class="form-control">
                        <option value="2h">Уступать 2 часа</option>
                        <option value="until_window">До конца текущего окна</option>
                        <option value="until_rule">Пока не сработает правило</option>
                    </select>
                </div>
            </div>

            <div class="tuner-block-divider mb-8">
                <div class="row-between mb-6">
                    <span class="lbl-xs"><b>📋 Приоритет правил (сверху вниз):</b></span>
                    <button class="btn btn-xs" onclick="openNewRuleForm()">+ Добавить правило</button>
                </div>
                <div id="tuner-rules-list" class="col-gap scroll-box" style="max-height:190px; gap:6px;"></div>
            </div>

            <div id="tuner-rule-editor" class="tuner-block-divider hidden">
                <div class="row-between mb-6"><b id="tr-edit-title" class="lbl-xs accent-txt">Новое правило</b><button class="btn btn-secondary btn-xs" onclick="cancelTunerRuleEdit()">✕</button></div>
                <div class="tuner-fields-row mb-8">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Название правила</span><input id="tr-f-name" class="form-control" placeholder="Напр: Контра / Ночной турбо"></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Целевой профиль</span><select id="tr-f-target" class="form-control"></select></div>
                </div>
                <div class="tuner-rule-cond mb-6">
                    <div class="row-between mb-6"><label class="row-gap pointer lbl-xs"><input id="tr-f-proc-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> <b>🎮 Отслеживаемые программы</b></label><button type="button" class="btn btn-secondary btn-xs" onclick="openAppsPickerModal()">🔍 Выбрать программы</button></div>
                    <div id="tr-f-proc-chips" class="row-wrap" style="gap:4px;"></div>
                </div>
                <div class="tuner-rule-cond mb-6" id="tr-f-sched-box">
                    <label class="row-gap pointer lbl-xs mb-6"><input id="tr-f-sched-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> <b>⏰ Расписание по времени</b></label>
                    <div class="row-wrap mb-6" style="gap:6px;"><input id="tr-f-sched-start" type="time" class="form-control" style="width:95px;" value="01:00"><span>—</span><input id="tr-f-sched-end" type="time" class="form-control" style="width:95px;" value="08:00"></div>
                    <div class="row-wrap" style="gap:6px;">
                        <label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="0" checked> Пн</label><label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="1" checked> Вт</label>
                        <label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="2" checked> Ср</label><label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="3" checked> Чт</label>
                        <label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="4" checked> Пт</label><label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="5" checked> Сб</label>
                        <label class="lbl-xs"><input type="checkbox" class="tr-f-day" value="6" checked> Вс</label>
                    </div>
                </div>
                <div class="tuner-rule-cond mb-8" id="tr-f-ext-box">
                    <label class="row-gap pointer lbl-xs mb-6"><input id="tr-f-ext-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> <b>⚡ Нагрузка от других программ</b></label>
                    <div class="tuner-guard-row mb-6"><label class="lbl-xs tuner-guard-label no-wrap"><input id="tr-f-cpu-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> Проц %</label><div class="tuner-field"><span class="lbl-micro">Тревога</span><input id="tr-f-cpu-w" type="number" class="form-control tuner-num-input"></div><div class="tuner-field"><span class="lbl-micro">Возврат</span><input id="tr-f-cpu-r" type="number" class="form-control tuner-num-input"></div></div>
                    <div class="tuner-guard-row mb-6"><label class="lbl-xs tuner-guard-label no-wrap"><input id="tr-f-net-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> Сеть %</label><div class="tuner-field"><span class="lbl-micro">Тревога</span><input id="tr-f-net-w" type="number" class="form-control tuner-num-input"></div><div class="tuner-field"><span class="lbl-micro">Возврат</span><input id="tr-f-net-r" type="number" class="form-control tuner-num-input"></div></div>
                    <div class="tuner-guard-row mb-6"><label class="lbl-xs tuner-guard-label no-wrap"><input id="tr-f-ram-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> Память %</label><div class="tuner-field"><span class="lbl-micro">Мин.</span><input id="tr-f-ram-w" type="number" class="form-control tuner-num-input"></div><div class="tuner-field"><span class="lbl-micro">Возврат</span><input id="tr-f-ram-r" type="number" class="form-control tuner-num-input"></div></div>
                    <div class="tuner-guard-row"><label class="lbl-xs tuner-guard-label no-wrap"><input id="tr-f-disk-en" type="checkbox" onchange="syncRuleFormDisabledStates()"> Диск %</label><div class="tuner-field"><span class="lbl-micro">Тревога</span><input id="tr-f-disk-w" type="number" class="form-control tuner-num-input"></div><div class="tuner-field"><span class="lbl-micro">Возврат</span><input id="tr-f-disk-r" type="number" class="form-control tuner-num-input"></div></div>
                </div>
                <div class="tuner-fields-row mb-8">
                    <div class="tuner-field"><span class="lbl-micro">Ждать при запуске (сек)</span><input id="tr-f-enter" type="number" class="form-control tuner-num-input" value="10"></div>
                    <div class="tuner-field"><span class="lbl-micro">Ждать после закрытия (сек)</span><input id="tr-f-exit" type="number" class="form-control tuner-num-input" value="180"></div>
                </div>
                <div class="row-end"><button class="btn btn-secondary btn-xs" onclick="cancelTunerRuleEdit()">Отмена</button><button class="btn btn-xs" onclick="saveTunerRuleForm()">💾 Сохранить правило</button></div>
            </div>
        </div>
    </div>
</div>

<div id="tuner-apps-modal" class="modal-backdrop" onclick="if(event.target===this)closeAppsPickerModal()">
    <div class="modal" style="max-width:640px; max-height:86vh; display:flex; flex-direction:column;">
        <div class="row-between mb-8"><div class="card-title" style="margin:0;">🎮 ВЫБОР ПРОГРАММ ДЛЯ ОТСЛЕЖИВАНИЯ</div><button class="btn btn-secondary btn-xs" onclick="closeAppsPickerModal()">Готово ✕</button></div>
        <div id="apps-modal-selected" class="row-wrap mb-8" style="gap:4px;"></div>
        <div class="row-gap mb-8"><input id="apps-modal-search" class="form-control grow-1" placeholder="🔍 Поиск по названию (Counter-Strike, OBS, Photoshop)..." oninput="filterAppsCatalog()"><input id="apps-modal-manual" class="form-control" style="width:155px;" placeholder="Свой .exe вручную"><button class="btn btn-xs" onclick="addManualAppToRule()">+</button></div>
        <div class="scroll-box" style="flex:1; max-height:52vh; border:1px solid var(--border); border-radius:6px; padding:8px;">
            <div class="lbl-xs accent-txt mb-6"><b>📚 Популярные программы (работает и с телефона):</b></div>
            <div id="apps-modal-catalog" class="col-gap mb-12" style="gap:8px;"></div>
            <div class="row-between mb-6" style="border-top:1px dashed var(--border); padding-top:8px;"><span class="lbl-xs blue-txt"><b>🖥️ Сейчас запущено на ПК:</b></span><div class="row-gap"><label class="lbl-xs pointer"><input id="apps-modal-sys" type="checkbox" onchange="loadRunningAppsForModal()"> Показать системные</label><button class="btn btn-secondary btn-xs" onclick="loadRunningAppsForModal()">🔄</button></div></div>
            <div id="apps-modal-running" class="row-wrap" style="gap:5px;"></div>
        </div>
    </div>
</div>
```

#### `web/static/tuner_ui.js`
```javascript
// web/static/tuner_ui.js
let _tunerProfiles = [];
let _tunerCurProfileId = 'performance';
let _tunerAvailableDisks = [];
let _tunerState = {};

function getProfileLabel(pid) {
    const p = _tunerProfiles.find(x => x.id === pid);
    return p ? `${p.icon} ${p.name}` : pid;
}

function syncTunerDisabledStates() {
    const setGroupState = (chkId, rowId, inputIds) => {
        const en = Boolean(document.getElementById(chkId)?.checked);
        document.getElementById(rowId)?.classList.toggle('tuner-row-disabled', !en);
        inputIds.forEach(id => { const el = document.getElementById(id); if (el) el.disabled = !en; });
    };
    setGroupState('tp-g-disk-en', 'guard-row-disk', ['tp-g-disk-target', 'tp-g-disk-warn', 'tp-g-disk-crit', 'tp-g-disk-rec']);
    setGroupState('tp-g-cpu-en', 'guard-row-cpu', ['tp-g-cpu-warn', 'tp-g-cpu-rec']);
    setGroupState('tp-g-ram-en', 'guard-row-ram', ['tp-g-ram-min', 'tp-g-ram-rec']);
    setGroupState('tp-g-net-en', 'guard-row-net', ['tp-g-net-warn', 'tp-g-net-rec']);

    const sqEn = Boolean(document.getElementById('tp-sq-en')?.checked);
    ['tp-sq-up', 'tp-sq-dl'].forEach(id => {
        const el = document.getElementById(id); if (el) el.disabled = !sqEn;
        document.getElementById(`wrap-${id}`)?.classList.toggle('tuner-row-disabled', !sqEn);
    });

    const actMode = document.getElementById('tp-act-mode')?.value || 'keep';
    const minEl = document.getElementById('tp-act-min'), maxEl = document.getElementById('tp-act-max');
    if (minEl) minEl.disabled = (actMode === 'keep');
    if (maxEl) maxEl.disabled = (actMode !== 'range');
    document.getElementById('wrap-tp-act-min')?.classList.toggle('tuner-row-disabled', actMode === 'keep');
    document.getElementById('wrap-tp-act-max')?.classList.toggle('tuner-row-disabled', actMode !== 'range');

    const ptUpAuto = Boolean(document.getElementById('tp-pt-up-auto')?.checked);
    ['tp-pt-up-min', 'tp-pt-up-max'].forEach(id => { const e = document.getElementById(id); if (e) e.disabled = ptUpAuto; });
    const mcAuto = Boolean(document.getElementById('tp-mc-auto')?.checked);
    ['tp-mc-min', 'tp-mc-max'].forEach(id => { const e = document.getElementById(id); if (e) e.disabled = mcAuto; });
}

function _renderProfileSelectors(activeMode) {
    const pills = document.getElementById('tuner-mode-pills');
    if (pills) {
        pills.innerHTML = `<button class="${activeMode === 'off' ? 'btn btn-xs' : 'btn btn-secondary btn-xs'}" onclick="setTunerMode('off')">Выкл</button>` +
            _tunerProfiles.map(p => `<button class="${activeMode === p.id ? 'btn btn-xs' : 'btn btn-secondary btn-xs'}" onclick="setTunerMode('${escapeHtml(p.id)}')">${escapeHtml(p.icon)} ${escapeHtml(p.name)}</button>`).join('');
    }
    const selEdit = document.getElementById('tp-profile-select');
    if (selEdit) {
        selEdit.innerHTML = _tunerProfiles.map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.icon)} ${escapeHtml(p.name)}</option>`).join('');
        if (_tunerProfiles.some(p => p.id === _tunerCurProfileId)) selEdit.value = _tunerCurProfileId;
        else if (_tunerProfiles.length) _tunerCurProfileId = _tunerProfiles[0].id;
    }
    ['tr-def-profile', 'tr-f-target'].forEach(id => {
        const s = document.getElementById(id); if (!s) return;
        const cur = s.value;
        s.innerHTML = _tunerProfiles.map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.icon)} ${escapeHtml(p.name)}</option>`).join('');
        if (cur && _tunerProfiles.some(p => p.id === cur)) s.value = cur;
    });
}

function _updateDiskSelectorOptions(selectedVal) {
    const sel = document.getElementById('tp-g-disk-target'); if (!sel) return;
    sel.innerHTML = ''; sel.add(new Option('Авто (по раздачам)', '')); sel.add(new Option('Все диски (Max)', 'ALL'));
    _tunerAvailableDisks.forEach(d => sel.add(new Option(`${d.path} (${d.free_fmt} своб.)`, d.path)));
    sel.value = selectedVal || '';
}

async function loadTunerTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    await refreshTunerState(true);
    if (typeof loadTunerRulesAndCatalog === 'function') await loadTunerRulesAndCatalog();
}

async function refreshTunerState(initEditors = false) {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const res = await api('/api/tuner/state');
        if (!res.ok) return;
        const d = await res.json();
        _tunerState = d.state || {};
        const tel = d.telemetry || {}, mode = _tunerState.mode || 'off';
        _tunerAvailableDisks = d.available_disks || [];
        if (Array.isArray(d.profiles)) _tunerProfiles = d.profiles;

        _renderProfileSelectors(mode);
        if (initEditors) {
            selectTunerProfile(_tunerCurProfileId);
            const pSec = document.getElementById('tr-poll-sec'); if (pSec) pSec.value = _tunerState.poll_interval_sec || 3;
            const dSel = document.getElementById('tr-def-profile'); if (dSel) dSel.value = _tunerState.default_profile_id || 'performance';
            const ovSel = document.getElementById('tr-ov-policy'); if (ovSel) ovSel.value = _tunerState.manual_override_policy || '2h';
        }

        const chk = document.getElementById('tuner-auto-chk');
        if (chk) chk.checked = Boolean(_tunerState.auto_switch_enabled);
        const reason = d.switch_reason || _tunerState.last_reason || 'Выключен';
        const badge = document.getElementById('tuner-reason-badge');
        if (badge) { badge.textContent = reason; badge.className = mode === 'off' ? 'badge badge-pause' : 'badge badge-up'; }
        const hb = document.getElementById('tuner-header-badge');
        if (hb) { hb.textContent = mode === 'off' ? '🎛️ Тюнер: Выкл' : `🎛️ ${getProfileLabel(mode)}`; hb.className = mode === 'off' ? 'badge badge-pause pointer admin-only' : 'badge badge-up pointer admin-only'; }
        document.getElementById('tuner-btn-clear-ov')?.classList.toggle('hidden', !_tunerState.manual_override_mode);

        const setTxt = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
        setTxt('tel-disk-title', tel.monitored_disk_label ? `Загрузка диска (${tel.monitored_disk_label})` : 'Загрузка диска');
        setTxt('tel-disk', tel.psutil_available === false ? 'нет psutil' : `${tel.disk_busy ?? 0}%`);
        setTxt('tel-cpu', `${tel.cpu_ext ?? 0}%`);
        setTxt('tel-ram', `${tel.ram_free ?? 0}%`);
        setTxt('tel-chan', `${tel.channel_pct ?? 0}%`);
        setTxt('tel-net', `${tel.net_ext_pct ?? 0}%`);
        const curMu = (_tunerState.current_limits || {}).max_uploads || (_tunerState.baseline || {}).max_uploads || '—';
        setTxt('tel-slots', `${curMu} (${tel.slots_fill_pct ?? 0}%)`);

        const tbody = document.getElementById('tuner-history-tbody');
        if (tbody) {
            const hist = d.history || [];
            tbody.innerHTML = hist.length ? hist.map(h => `
                <tr><td>${escapeHtml(h.time)}</td><td>${escapeHtml(h.mode)}</td><td><span class="badge badge-pause">${escapeHtml(h.event_type)}</span></td><td style="white-space:normal;">${escapeHtml(h.reason)}</td><td>${h.old_slots}→${h.new_slots}</td></tr>
            `).join('') : '<tr><td colspan="5" class="center-msg">Нет событий</td></tr>';
        }
    } catch (e) { console.error('[Tuner] refreshTunerState:', e); }
}

async function setTunerMode(mode) {
    const res = await api('/api/tuner/mode', 'POST', { mode, is_manual: true });
    if (!res.ok) return alert((await res.json()).error || 'Ошибка');
    refreshTunerState();
}

async function toggleTunerAutoSwitch() {
    const auto_switch = document.getElementById('tuner-auto-chk')?.checked || false;
    const mode = auto_switch ? (_tunerState.default_profile_id || 'performance') : 'off';
    await api('/api/tuner/mode', 'POST', { mode, auto_switch, is_manual: false });
    refreshTunerState();
}

async function clearTunerOverride() {
    await api('/api/tuner/mode', 'POST', { mode: _tunerState.default_profile_id || 'performance', clear_override: true, is_manual: false });
    refreshTunerState();
}

async function restoreTunerBaseline() {
    if (!confirm('Выключить тюнер и вернуть исходные настройки qBittorrent?')) return;
    const res = await api('/api/tuner/restore_baseline', 'POST');
    alert((await res.json()).message || 'Готово');
    refreshTunerState();
}

async function saveTunerGlobalSettings() {
    const res = await api('/api/tuner/settings', 'POST', {
        poll_interval_sec: parseInt(document.getElementById('tr-poll-sec')?.value) || 3,
        default_profile_id: document.getElementById('tr-def-profile')?.value || 'performance',
        override_policy: document.getElementById('tr-ov-policy')?.value || '2h'
    });
    if (res.ok) { alert('✅ Общие настройки тюнера сохранены'); refreshTunerState(); }
}

function selectTunerProfile(pid) {
    _tunerCurProfileId = pid;
    const pObj = _tunerProfiles.find(x => x.id === pid);
    if (!pObj) return;
    const p = pObj.config || {}, g = p.guards || {};
    const sv = (id, v) => { const e = document.getElementById(id); if (e) e.value = v ?? ''; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e) e.checked = Boolean(v); };

    sv('tp-mu-min', p.max_uploads_min); sv('tp-mu-max', p.max_uploads_max); sv('tp-mu-start', p.max_uploads_start);
    sv('tp-pt-up-min', p.per_torrent_up_min); sv('tp-pt-up-max', p.per_torrent_up_max); sc('tp-pt-up-auto', p.per_torrent_up_auto);
    sv('tp-mc-min', p.max_connec_min); sv('tp-mc-max', p.max_connec_max); sc('tp-mc-auto', p.max_connec_auto);
    sv('tp-pt-con-min', p.per_torrent_connec_min); sv('tp-pt-con-max', p.per_torrent_connec_max);
    sv('tp-act-mode', p.active_uploads_mode || 'keep'); sv('tp-act-min', p.active_uploads_min); sv('tp-act-max', p.active_uploads_max);
    sv('tp-ch-min', p.channel_target_min); sv('tp-ch-max', p.channel_target_max);
    sv('tp-up-pct', p.up_limit_pct); sv('tp-dl-pct', p.dl_limit_pct);
    sc('tp-sq-en', p.squeeze_enabled); sv('tp-sq-up', p.squeeze_up_pct); sv('tp-sq-dl', p.squeeze_dl_pct);
    sv('tp-cd-sec', p.cooldown_sec); sv('tp-step-up', p.step_up_size); sc('tp-yield-turtle', p.yield_to_turtle);
    sc('tp-clear-cache', p.clear_win_cache_on_enter);

    _updateDiskSelectorOptions(g.disk?.target_disk || '');
    sc('tp-g-disk-en', g.disk?.enabled); sv('tp-g-disk-warn', g.disk?.warn); sv('tp-g-disk-crit', g.disk?.crit); sv('tp-g-disk-rec', g.disk?.recover);
    sc('tp-g-cpu-en', g.cpu?.enabled); sv('tp-g-cpu-warn', g.cpu?.warn); sv('tp-g-cpu-rec', g.cpu?.recover);
    sc('tp-g-ram-en', g.ram?.enabled); sv('tp-g-ram-min', g.ram?.min_free); sv('tp-g-ram-rec', g.ram?.recover_free);
    sc('tp-g-net-en', g.net?.enabled); sv('tp-g-net-warn', g.net?.warn_pct); sv('tp-g-net-rec', g.net?.recover_pct);
    syncTunerDisabledStates();
}

function _collectProfileFormConfig() {
    const iv = id => parseInt(document.getElementById(id)?.value) || 0;
    const cb = id => Boolean(document.getElementById(id)?.checked);
    return {
        max_uploads_min: iv('tp-mu-min'), max_uploads_max: iv('tp-mu-max'), max_uploads_start: iv('tp-mu-start'),
        per_torrent_up_min: iv('tp-pt-up-min'), per_torrent_up_max: iv('tp-pt-up-max'), per_torrent_up_auto: cb('tp-pt-up-auto'),
        max_connec_min: iv('tp-mc-min'), max_connec_max: iv('tp-mc-max'), max_connec_auto: cb('tp-mc-auto'),
        per_torrent_connec_min: iv('tp-pt-con-min'), per_torrent_connec_max: iv('tp-pt-con-max'),
        active_uploads_mode: document.getElementById('tp-act-mode')?.value || 'keep',
        active_uploads_min: iv('tp-act-min'), active_uploads_max: iv('tp-act-max'),
        channel_target_min: iv('tp-ch-min'), channel_target_max: iv('tp-ch-max'),
        up_limit_pct: iv('tp-up-pct'), dl_limit_pct: iv('tp-dl-pct'),
        squeeze_enabled: cb('tp-sq-en'), squeeze_up_pct: iv('tp-sq-up'), squeeze_dl_pct: iv('tp-sq-dl'),
        cooldown_sec: iv('tp-cd-sec'), step_up_size: iv('tp-step-up'), yield_to_turtle: cb('tp-yield-turtle'),
        clear_win_cache_on_enter: cb('tp-clear-cache'),
        guards: {
            disk: { enabled: cb('tp-g-disk-en'), target_disk: document.getElementById('tp-g-disk-target')?.value || '', warn: iv('tp-g-disk-warn'), crit: iv('tp-g-disk-crit'), recover: iv('tp-g-disk-rec') },
            cpu:  { enabled: cb('tp-g-cpu-en'), warn: iv('tp-g-cpu-warn'), recover: iv('tp-g-cpu-rec') },
            ram:  { enabled: cb('tp-g-ram-en'), min_free: iv('tp-g-ram-min'), recover_free: iv('tp-g-ram-rec') },
            net:  { enabled: cb('tp-g-net-en'), warn_pct: iv('tp-g-net-warn'), recover_pct: iv('tp-g-net-rec') }
        }
    };
}

async function saveTunerProfile() {
    const pObj = _tunerProfiles.find(x => x.id === _tunerCurProfileId);
    if (!pObj) return;
    const res = await api('/api/tuner/profiles', 'POST', { id: pObj.id, name: pObj.name, icon: pObj.icon, config: _collectProfileFormConfig() });
    if (res.ok) { _tunerProfiles = (await res.json()).profiles || []; _renderProfileSelectors(_tunerState.mode || 'off'); alert(`✅ Профиль «${pObj.name}» сохранён`); }
}

async function createNewTunerProfile() {
    const name = prompt('Название нового профиля:'); if (!name || !name.trim()) return;
    const icon = prompt('Иконка (эмодзи):', '⚙️') || '⚙️';
    const res = await api('/api/tuner/profiles', 'POST', { is_new: true, name: name.trim(), icon: icon.trim(), config: _collectProfileFormConfig() });
    if (res.ok) { const d = await res.json(); _tunerProfiles = d.profiles; _tunerCurProfileId = d.profile.id; _renderProfileSelectors(_tunerState.mode || 'off'); selectTunerProfile(_tunerCurProfileId); }
}

async function cloneTunerProfile() {
    const pObj = _tunerProfiles.find(x => x.id === _tunerCurProfileId);
    const name = prompt('Название копии профиля:', pObj ? `${pObj.name} (копия)` : 'Копия'); if (!name || !name.trim()) return;
    const res = await api('/api/tuner/profiles', 'POST', { clone_from: _tunerCurProfileId, name: name.trim(), icon: pObj?.icon || '⚙️' });
    if (res.ok) { const d = await res.json(); _tunerProfiles = d.profiles; _tunerCurProfileId = d.profile.id; _renderProfileSelectors(_tunerState.mode || 'off'); selectTunerProfile(_tunerCurProfileId); }
}

async function renameTunerProfile() {
    const pObj = _tunerProfiles.find(x => x.id === _tunerCurProfileId); if (!pObj) return;
    const name = prompt('Новое название профиля:', pObj.name); if (!name || !name.trim()) return;
    const icon = prompt('Иконка (эмодзи):', pObj.icon) || pObj.icon;
    const res = await api('/api/tuner/profiles', 'POST', { id: pObj.id, name: name.trim(), icon: icon.trim(), config: _collectProfileFormConfig() });
    if (res.ok) { _tunerProfiles = (await res.json()).profiles; _renderProfileSelectors(_tunerState.mode || 'off'); selectTunerProfile(pObj.id); }
}

async function deleteTunerProfile() {
    const pObj = _tunerProfiles.find(x => x.id === _tunerCurProfileId);
    if (!pObj || !confirm(`Удалить профиль «${pObj.name}»?\n(Если к нему привязаны правила автопереключения, они будут отключены)`)) return;
    const res = await api('/api/tuner/profiles', 'POST', { delete_id: pObj.id });
    const d = await res.json();
    if (!res.ok || !d.success) return alert(d.message || 'Ошибка удаления');
    _tunerProfiles = d.profiles; _tunerCurProfileId = _tunerProfiles[0]?.id || 'performance';
    _renderProfileSelectors(_tunerState.mode || 'off'); selectTunerProfile(_tunerCurProfileId);
    if (typeof loadTunerRulesAndCatalog === 'function') loadTunerRulesAndCatalog();
}

async function resetBuiltinTunerPresets() {
    if (!confirm('Восстановить 5 стандартных пресетов? Пользовательские профили останутся на месте.')) return;
    const res = await api('/api/tuner/profiles', 'POST', { reset_builtins: true });
    if (res.ok) { _tunerProfiles = (await res.json()).profiles; _renderProfileSelectors(_tunerState.mode || 'off'); selectTunerProfile(_tunerCurProfileId); }
}

setInterval(() => {
    if (!document.hidden && (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin')) refreshTunerState(false);
}, 5000);
```

#### `web/templates/partials/tab_automation.html`
```html
<!-- TAB 5: Автопилот -->
    <div id="tab-automation" class="tab-content col-wide">
        <div class="card">
            <div class="row-between mb-10">
                <div class="card-title" style="margin-bottom:0;" data-i18n="card_automation">🤖 АВТОПИЛОТ И УВЕДОМЛЕНИЯ (TELEGRAM / DISCORD)</div>
                <span id="auto-status-msg" class="lbl-xs accent-txt"></span>
            </div>
            <div class="grid-2 mb-10">
                <div class="autostart-box" style="margin-bottom:0;">
                    <label class="row-gap pointer" style="font-size:13px; font-weight:700;">
                        <input type="checkbox" id="auto-enabled"> <span data-i18n="auto_enable">Включить фоновый автопилот</span>
                    </label>
                    <div class="row-gap">
                        <span class="lbl-xs muted-text" data-i18n="auto_interval">Раз в (мин):</span>
                        <input type="number" id="auto-interval" class="form-control" style="width:70px;" min="1" max="1440" value="5">
                    </div>
                </div>
                <div class="row-gap" style="justify-content: flex-end; flex-wrap:wrap;">
                    <button class="btn btn-secondary" onclick="runAutopilotDryRun()">🧪 Прогнать вхолостую</button>
                    <button class="btn btn-secondary" onclick="testNotifications()" data-i18n="btn_test">🔔 Тест</button>
                    <button class="btn btn-secondary" onclick="runAutomationNow()" data-i18n="btn_run_now">⚡ Проверить сейчас</button>
                    <button class="btn" onclick="saveAutomationSettings()" data-i18n="btn_save">💾 Сохранить</button>
                </div>
            </div>

            <div class="card mb-10" style="background:var(--bg-input); border:1px solid var(--border); padding:8px 12px;">
                <div class="lbl-sm mb-6" style="color:var(--warning); font-weight:700;">🚨 СИСТЕМНЫЕ АЛЕРТЫ И РЕАНИМАЦИЯ (TG / DISCORD)</div>
                <div class="row-wrap" style="gap:14px;">
                    <div class="row-gap">
                        <span class="lbl-xs">Алерт, если на диске меньше:</span>
                        <input type="number" id="auto-alert-disk" class="form-control" style="width:80px;" placeholder="0" min="0" step="5">
                        <span class="lbl-xs muted-text">GiB (0 = выкл, гистерезис +5 GiB)</span>
                    </div>
                    <label class="row-gap pointer lbl-xs"><input type="checkbox" id="auto-alert-qb"> Алерт при отвале WebUI qBittorrent (> 2.5 мин)</label>
                    <label class="row-gap pointer lbl-xs"><input type="checkbox" id="auto-recheck-io"> Авто-перепроверка при ошибках диска (I/O, макс. 1 попытка -> тег io-error)</label>
                </div>
            </div>

            <div class="grid-3 mb-10">
                <div class="form-group">
                    <label class="row-between"><span data-i18n="lbl_tg_token">Telegram Bot Token:</span><button type="button" class="btn btn-secondary btn-xs" onclick="openBotGuide('tg')">?</button></label>
                    <input type="password" id="auto-tg-token" class="form-control" placeholder="123456:ABC-DEF...">
                </div>
                <div class="form-group">
                    <label data-i18n="lbl_tg_chat">Telegram Chat ID:</label>
                    <input type="text" id="auto-tg-chat" class="form-control" placeholder="123456789">
                </div>
                <div class="form-group">
                    <label class="row-between"><span data-i18n="lbl_discord">Discord Webhook URL:</span><button type="button" class="btn btn-secondary btn-xs" onclick="openBotGuide('discord')">?</button></label>
                    <input type="password" id="auto-discord" class="form-control" placeholder="https://discord.com/api/webhooks/...">
                </div>
            </div>

            <div class="card" style="background:var(--bg-input); border:1px solid var(--border); padding:10px 12px;">
                <div class="row-between mb-8">
                    <span class="lbl-sm" style="margin:0; color:var(--info); font-weight:700;">🌙 «ТИХИЙ ЧАС» (DND) И ДАЙДЖЕСТ В БОТОВ</span>
                    <button class="btn btn-secondary btn-xs" onclick="saveDndDigestSchedule()">💾 Сохранить расписание</button>
                </div>
                <div class="grid-2" style="gap:12px;">
                    <div>
                        <label class="row-gap pointer lbl-xs mb-8"><input type="checkbox" id="dnd-enabled"> <b>Включить «Тихий час»</b> (критические тревоги пробивают)</label>
                        <div class="row-gap mb-8" style="gap:6px;"><span class="lbl-xs">С:</span><input type="time" id="dnd-start" class="form-control" style="width:100px;" value="23:00"><span class="lbl-xs">До:</span><input type="time" id="dnd-end" class="form-control" style="width:100px;" value="08:00"></div>
                        <div class="row-wrap" style="gap:6px;">
                            <label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="0" checked> Пн</label><label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="1" checked> Вт</label>
                            <label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="2" checked> Ср</label><label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="3" checked> Чт</label>
                            <label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="4" checked> Пт</label><label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="5" checked> Сб</label>
                            <label class="lbl-xs"><input type="checkbox" class="dnd-day-chk" value="6" checked> Вс</label>
                        </div>
                    </div>
                    <div>
                        <label class="lbl-sm">Авто-дайджест статистики:</label>
                        <div class="row-wrap" style="gap:6px;">
                            <select id="digest-mode" class="form-control" style="width:140px;"><option value="off">Выключен</option><option value="daily">Ежедневно</option><option value="weekly">Еженедельно</option></select>
                            <input type="number" id="digest-hour" class="form-control" style="width:65px;" min="0" max="23" value="21" title="Час отправки">
                            <select id="digest-weekday" class="form-control" style="width:95px;"><option value="0">Пн</option><option value="1">Вт</option><option value="2">Ср</option><option value="3">Чт</option><option value="4">Пт</option><option value="5">Сб</option><option value="6" selected>Вс</option></select>
                        </div>
                        <div class="lbl-xs muted-text mt-10">Если ПК был выключен, бот дошлёт сводку при старте.</div>
                    </div>
                </div>
            </div>
        </div>

        {% include 'partials/tab_tuner.html' %}
        {% include 'partials/tab_win_cache.html' %}
        {% include 'partials/tab_auto_extras.html' %}

        <div id="rule-form-card" class="card">
            <div id="rule-form-title" class="card-title" data-i18n="card_add_rule">➕ ДОБАВИТЬ ПРАВИЛО</div>
            <div class="row-wrap mb-8">
                <div class="grow-1"><label class="lbl-sm" data-i18n="lbl_rule_name">Название:</label><input type="text" id="rule-name" class="form-control" placeholder="Напр: Стоп после 2.0x и 14 дней" data-i18n-ph="rule_name_ph"></div>
                <div style="width:140px;"><label class="lbl-sm">Метрика времени:</label><select id="rule-time-mode" class="form-control"><option value="seeding_time">Время сида</option><option value="time_active">Время актива</option></select></div>
                <div style="width:95px;"><label class="lbl-sm" data-i18n="lbl_rule_ratio">Мин. Ratio:</label><input type="number" step="0.1" min="0" id="rule-ratio" class="form-control" placeholder="2.0"></div>
                <div style="width:95px;"><label class="lbl-sm" data-i18n="lbl_rule_days">Мин. дней:</label><input type="number" step="0.5" min="0" id="rule-days" class="form-control" placeholder="14"></div>
                <div style="width:170px;"><label class="lbl-sm">Мин. отдано:</label><div class="row-gap"><input type="number" step="0.1" min="0" id="rule-up-val" class="form-control" placeholder="500"><select id="rule-up-unit" class="form-control" style="width:76px;"><option value="MiB">MiB</option><option value="GiB" selected>GiB</option><option value="TiB">TiB</option></select></div></div>
            </div>
            <div class="row-wrap mb-10">
                <div style="width:320px;"><label class="lbl-sm">Средняя скорость (окно W мин):</label><div class="row-gap"><select id="rule-speed-op" class="form-control" style="width:75px;"><option value="">выкл</option><option value=">=">&gt;=</option><option value="<">&lt;</option></select><input type="number" step="0.1" min="0" id="rule-speed-val" class="form-control" placeholder="100"><select id="rule-speed-unit" class="form-control" style="width:82px;"><option value="KiB">KiB/s</option><option value="MiB">MiB/s</option></select><input type="number" min="1" max="10080" id="rule-speed-win" class="form-control" style="width:70px;" value="60" title="Окно W в минутах"></div></div>
                <div style="width:130px;"><label class="lbl-sm" data-i18n="lbl_rule_tag">Повесить тег:</label><input type="text" id="rule-tag" class="form-control" placeholder="done (опц.)" data-i18n-ph="rule_tag_ph"></div>
                <div style="width:130px;"><label class="lbl-sm">Снять тег:</label><input type="text" id="rule-remove-tag" class="form-control" placeholder="active (опц.)"></div>
                <div class="row-gap" style="align-self:flex-end; padding-bottom: 4px;"><label class="row-gap pointer lbl-xs"><input type="checkbox" id="rule-pause"> <span data-i18n="chk_pause">⏸️ Пауза</span></label><label class="row-gap pointer lbl-xs"><input type="checkbox" id="rule-notify" checked> <span data-i18n="chk_notify">📣 Уведомить</span></label></div>
            </div>
            <div class="card mb-10" style="background:var(--bg-input); border:1px solid var(--border); padding:8px 12px;">
                <div class="row-wrap mb-8" style="gap:14px;">
                    <label class="row-gap pointer lbl-xs"><input type="checkbox" id="rule-auto-reset" checked><span><b>Авто-сброс при возврате в норму</b> (можно отключить, если правило сбрасывает напарник)</span></label>
                    <div class="row-gap"><span class="lbl-xs">Мин. пауза между повторами (сек):</span><input type="number" id="rule-min-cooldown" class="form-control tuner-num-input" style="width:85px;" min="0" max="86400" value="300"></div>
                </div>
                <div class="lbl-xs muted-text mb-6"><b>При срабатывании сбросить замок уведомлений для:</b> (связка «Авария ↔ Восстановление»)</div>
                <div id="rule-reset-targets-box" class="row-wrap" style="gap:8px;"></div>
                <div id="rule-pingpong-warn" class="lbl-xs orange-txt hidden mt-10">⚠️ Риск пинг-понга: выбранное правило также сбрасывает текущее (от спама защищает мин. пауза).</div>
            </div>
            <div class="row-end mb-10"><button id="btn-rule-cancel" class="btn btn-secondary hidden" onclick="cancelEditRule()" data-i18n="btn_cancel">Отмена</button><button id="btn-rule-submit" class="btn" onclick="submitAutomationRule()" data-i18n="btn_add">➕ Добавить</button></div>
            <div class="scroll-box" style="max-height: 260px;"><table><thead><tr><th data-i18n="th_rule_name">Название</th><th data-i18n="th_rule_cond">Условие</th><th data-i18n="th_rule_act">Действия</th><th data-i18n="th_rule_status">Статус</th><th data-i18n="th_rule_ctrl">Управление</th></tr></thead><tbody id="rules-tbody"><tr><td colspan="5" class="center-msg" data-i18n="no_rules">Нет правил</td></tr></tbody></table></div>
        </div>

        <div class="card" id="tagging-rules-card">
            <div class="card-title">🏷️ ПРАВИЛА АВТО-ТЕГИРОВАНИЯ (ПО ТРЕКЕРУ ИЛИ ПУТИ)</div>
            <div class="row-wrap mb-10" style="gap:8px;">
                <input type="text" id="tag-rule-name" class="form-control" style="width:160px;" placeholder="Название (опц.)">
                <select id="tag-rule-field" class="form-control" style="width:155px;"><option value="tracker">URL трекера содержит</option><option value="save_path">Путь содержит</option></select>
                <input type="text" id="tag-rule-pattern" class="form-control grow-1" placeholder="Напр: rutracker или D:\Games">
                <input type="text" id="tag-rule-target" class="form-control" style="width:130px;" placeholder="Целевой тег">
                <button class="btn" onclick="addTaggingRule()">➕ Добавить</button>
            </div>
            <div class="scroll-box" style="max-height: 200px;"><table><thead><tr><th>Название</th><th>Условие</th><th>Тег</th><th>Статус</th><th>Управление</th></tr></thead><tbody id="tagging-rules-tbody"><tr><td colspan="5" class="center-msg">Загрузка...</td></tr></tbody></table></div>
        </div>
    </div>
```

#### `web/static/automation.js`
```javascript
// web/static/automation.js
let currentRules = [];
let editingRuleId = null;

function openBotGuide(type) {
    const modal = document.getElementById('bot-guide-modal');
    const title = document.getElementById('bot-guide-title');
    const body = document.getElementById('bot-guide-body');
    const isEn = (typeof currentLang !== 'undefined' && currentLang === 'en');

    if (type === 'tg') {
        title.textContent = isEn ? '📱 How to set up Telegram Bot' : '📱 Как подключить Telegram-бота';
        body.innerHTML = isEn ? `
            <ol style="padding-left:18px; line-height:1.6;">
                <li>Open <b>@BotFather</b> in Telegram, send <code>/newbot</code>, choose a name and copy the <b>Bot Token</b>.</li>
                <li>Open your new bot and press <b>Start</b> (or send any message).</li>
                <li>Open <b>@userinfobot</b> (or <b>@getmyid_bot</b>) to get your numeric <b>Chat ID</b>.</li>
                <li>Paste Token &amp; Chat ID here, click <b>Save</b> and press <b>Test</b>.</li>
            </ol>
        ` : `
            <ol style="padding-left:18px; line-height:1.6;">
                <li>Найди в Telegram <b>@BotFather</b>, отправь <code>/newbot</code>, задай имя и скопируй <b>Bot Token</b>.</li>
                <li>Зайди в своего нового бота и нажми <b>Запустить (Start)</b>.</li>
                <li>Напиши боту <b>@userinfobot</b> (или <b>@getmyid_bot</b>), чтобы узнать свой цифровой <b>Chat ID</b>.</li>
                <li>Вставь Token и Chat ID сюда, нажми <b>Сохранить</b> и проверь кнопкой <b>Тест</b>.</li>
            </ol>
        `;
    } else {
        title.textContent = isEn ? '💬 How to create a Discord Webhook' : '💬 Как создать Discord Webhook';
        body.innerHTML = isEn ? `
            <ol style="padding-left:18px; line-height:1.6;">
                <li>Open your Discord server → <b>Channel Settings</b> (gear icon on any text channel).</li>
                <li>Go to <b>Integrations</b> → <b>Webhooks</b> → <b>New Webhook</b>.</li>
                <li>Click <b>Copy Webhook URL</b>.</li>
                <li>Paste the URL here, click <b>Save</b> and press <b>Test</b>.</li>
            </ol>
        ` : `
            <ol style="padding-left:18px; line-height:1.6;">
                <li>Открой свой сервер Discord → <b>Настройки канала</b> (шестерёнка рядом с нужным каналом).</li>
                <li>Перейди в <b>Интеграции</b> → <b>Вебхуки</b> → <b>Новый вебхук</b>.</li>
                <li>Нажми <b>Копировать URL вебхука</b>.</li>
                <li>Вставь ссылку сюда, нажми <b>Сохранить</b> и проверь кнопкой <b>Тест</b>.</li>
            </ol>
        `;
    }
    modal.style.display = 'flex';
}

function closeBotGuide() { document.getElementById('bot-guide-modal').style.display = 'none'; }

async function loadAutomation() {
    try {
        const res = await api('/api/automation');
        const d = await res.json();
        const s = d.settings || {};

        document.getElementById('auto-enabled').checked = Boolean(s.enabled);
        document.getElementById('auto-interval').value = s.interval || 5;
        document.getElementById('auto-tg-token').value = '';
        document.getElementById('auto-tg-token').placeholder = s.has_tg_token ? t('token_set_ph') : '123456:ABC-DEF...';
        document.getElementById('auto-tg-chat').value = s.tg_chat_id || '';
        document.getElementById('auto-discord').value = '';
        document.getElementById('auto-discord').placeholder = s.has_discord ? t('webhook_set_ph') : 'https://discord.com/api/webhooks/...';

        const diskInp = document.getElementById('auto-alert-disk'); if (diskInp) diskInp.value = s.alert_disk_gib || '';
        const qbChk = document.getElementById('auto-alert-qb'); if (qbChk) qbChk.checked = Boolean(s.alert_qb_down);
        const recheckChk = document.getElementById('auto-recheck-io'); if (recheckChk) recheckChk.checked = Boolean(s.auto_recheck_enabled);

        currentRules = d.rules || [];
        renderRules(currentRules);
        renderResetTargetsSelector(editingRuleId ? (currentRules.find(x => x.id === editingRuleId)?.reset_notified_rule_ids || []) : [], editingRuleId);
        if (typeof loadDndDigestAndTagging === 'function') loadDndDigestAndTagging();
        if (typeof loadTunerTab === 'function') loadTunerTab();
        if (typeof loadWinCacheStatus === 'function') loadWinCacheStatus();
    } catch (e) { console.error('[Automation] loadAutomation:', e); }
}

function renderResetTargetsSelector(selectedIds = [], selfId = null) {
    const box = document.getElementById('rule-reset-targets-box');
    if (!box) return;
    const candidates = currentRules.filter(r => selfId === null || r.id !== selfId);
    if (!candidates.length) {
        box.innerHTML = '<span class="lbl-xs muted-text">Нет других правил для связки</span>';
        checkPingPongWarning();
        return;
    }
    const selSet = new Set((selectedIds || []).map(x => parseInt(x)));
    box.innerHTML = candidates.map(r => `
        <label class="row-gap pointer lbl-xs" style="background:var(--bg-panel); padding:4px 8px; border-radius:6px; border:1px solid var(--border);">
            <input type="checkbox" class="rule-reset-chk" value="${r.id}" ${selSet.has(r.id) ? 'checked' : ''} onchange="checkPingPongWarning()">
            <span>${escapeHtml(r.name)}</span>
        </label>
    `).join('');
    checkPingPongWarning();
}

function checkPingPongWarning() {
    const warn = document.getElementById('rule-pingpong-warn');
    if (!warn) return;
    if (editingRuleId === null) { warn.classList.add('hidden'); return; }
    const checkedIds = [...document.querySelectorAll('.rule-reset-chk:checked')].map(c => parseInt(c.value));
    const hasCycle = checkedIds.some(tid => {
        const targetRule = currentRules.find(r => r.id === tid);
        return targetRule && Array.isArray(targetRule.reset_notified_rule_ids) && targetRule.reset_notified_rule_ids.includes(editingRuleId);
    });
    warn.classList.toggle('hidden', !hasCycle);
}

function _fmtBytesBinary(b) {
    if (!b || b <= 0) return '';
    if (b >= 1024 ** 4) return `${(b / (1024 ** 4)).toFixed(2).replace(/\.00$/, '')} TiB`;
    if (b >= 1024 ** 3) return `${(b / (1024 ** 3)).toFixed(2).replace(/\.00$/, '')} GiB`;
    return `${(b / (1024 ** 2)).toFixed(2).replace(/\.00$/, '')} MiB`;
}

function _fmtSpeedBinary(bps) {
    if (!bps || bps <= 0) return '';
    if (bps >= 1024 ** 2) return `${(bps / (1024 ** 2)).toFixed(2).replace(/\.00$/, '')} MiB/s`;
    return `${(bps / 1024).toFixed(1).replace(/\.0$/, '')} KiB/s`;
}

function renderRules(rules) {
    const tbody = document.getElementById('rules-tbody');
    tbody.innerHTML = '';
    if (!rules.length) { tbody.innerHTML = `<tr><td colspan="5" class="center-msg">${t('no_rules')}</td></tr>`; return; }
    const isEn = (typeof currentLang !== 'undefined' && currentLang === 'en');
    const namesById = new Map(rules.map(x => [x.id, x.name]));
    const frag = document.createDocumentFragment();
    rules.forEach(r => {
        const conds = [];
        if (r.min_ratio > 0) conds.push(`Ratio >= ${r.min_ratio}x`);
        if (r.min_seed_days > 0) conds.push(`${r.time_mode === 'time_active' ? (isEn ? 'Active' : 'Актив') : (isEn ? 'Seed' : 'Сид')} >= ${r.min_seed_days} ${t('rule_days_unit')}`);
        if (r.min_uploaded_bytes > 0) conds.push(`${isEn ? 'Up' : 'Отдано'} >= ${_fmtBytesBinary(r.min_uploaded_bytes)}`);
        if (r.speed_op && r.speed_bytes > 0) conds.push(`${isEn ? 'AvgSpd' : 'СрСкор'} ${r.speed_op} ${_fmtSpeedBinary(r.speed_bytes)} (${r.speed_window_min || 60}m)`);

        const acts = [];
        if (r.action_pause) acts.push(t('chk_pause'));
        if (r.action_tag) acts.push(`🏷️ +${r.action_tag}`);
        if (r.action_remove_tag) acts.push(`✂️ -${r.action_remove_tag}`);
        if (r.notify) acts.push(t('rule_bot'));
        if (Array.isArray(r.reset_notified_rule_ids) && r.reset_notified_rule_ids.length) {
            acts.push(`🔄 Сброс: ${r.reset_notified_rule_ids.map(id => namesById.get(id) || `#${id}`).join(', ')}`);
        }

        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${escapeHtml(r.name)}</strong><div class="lbl-micro">${r.auto_reset_on_exit !== false ? 'Авто-сброс' : 'Без авто-сброса'} • пауза ${r.min_notify_cooldown_sec ?? 300}с</div></td>
            <td style="white-space:normal;">${escapeHtml(conds.join(t('rule_and')))}</td>
            <td style="white-space:normal;">${escapeHtml(acts.join(', ') || '—')}</td>
            <td><span class="badge ${r.enabled ? 'badge-up' : 'badge-pause'}">${r.enabled ? t('rule_on') : t('rule_off')}</span></td>
            <td class="row-gap">
                <button class="btn btn-secondary btn-xs" onclick="editRule(${r.id})">✏️</button>
                <button class="btn btn-secondary btn-xs" onclick="toggleRule(${r.id})">${r.enabled ? t('rule_off') : t('rule_on')}</button>
                <button class="btn btn-danger btn-xs" onclick="deleteRule(${r.id})">🗑️</button>
            </td>
        `;
        frag.appendChild(tr);
    });
    tbody.appendChild(frag);
}

function editRule(id) {
    const r = currentRules.find(x => x.id === id);
    if (!r) return;
    editingRuleId = id;
    document.getElementById('rule-name').value = r.name || '';
    document.getElementById('rule-time-mode').value = r.time_mode || 'seeding_time';
    document.getElementById('rule-ratio').value = r.min_ratio > 0 ? r.min_ratio : '';
    document.getElementById('rule-days').value = r.min_seed_days > 0 ? r.min_seed_days : '';

    const upBytes = r.min_uploaded_bytes || 0;
    if (upBytes >= 1024 ** 4) { document.getElementById('rule-up-val').value = +(upBytes / (1024 ** 4)).toFixed(3); document.getElementById('rule-up-unit').value = 'TiB'; }
    else if (upBytes >= 1024 ** 3) { document.getElementById('rule-up-val').value = +(upBytes / (1024 ** 3)).toFixed(3); document.getElementById('rule-up-unit').value = 'GiB'; }
    else if (upBytes > 0) { document.getElementById('rule-up-val').value = +(upBytes / (1024 ** 2)).toFixed(2); document.getElementById('rule-up-unit').value = 'MiB'; }
    else { document.getElementById('rule-up-val').value = ''; document.getElementById('rule-up-unit').value = 'GiB'; }

    document.getElementById('rule-speed-op').value = r.speed_op || '';
    const spBytes = r.speed_bytes || 0;
    if (spBytes >= 1024 ** 2) { document.getElementById('rule-speed-val').value = +(spBytes / (1024 ** 2)).toFixed(3); document.getElementById('rule-speed-unit').value = 'MiB'; }
    else if (spBytes > 0) { document.getElementById('rule-speed-val').value = +(spBytes / 1024).toFixed(2); document.getElementById('rule-speed-unit').value = 'KiB'; }
    else { document.getElementById('rule-speed-val').value = ''; document.getElementById('rule-speed-unit').value = 'KiB'; }
    document.getElementById('rule-speed-win').value = r.speed_window_min || 60;

    document.getElementById('rule-tag').value = r.action_tag || '';
    document.getElementById('rule-remove-tag').value = r.action_remove_tag || '';
    document.getElementById('rule-pause').checked = Boolean(r.action_pause);
    document.getElementById('rule-notify').checked = Boolean(r.notify);
    document.getElementById('rule-auto-reset').checked = (r.auto_reset_on_exit !== false);
    document.getElementById('rule-min-cooldown').value = r.min_notify_cooldown_sec ?? 300;
    renderResetTargetsSelector(r.reset_notified_rule_ids || [], id);

    document.getElementById('rule-form-title').textContent = t('card_edit_rule', { id });
    document.getElementById('btn-rule-submit').textContent = t('btn_save');
    document.getElementById('btn-rule-cancel').classList.remove('hidden');
    document.getElementById('rule-form-card').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function cancelEditRule() {
    editingRuleId = null;
    ['rule-name', 'rule-ratio', 'rule-days', 'rule-up-val', 'rule-speed-op', 'rule-speed-val', 'rule-tag', 'rule-remove-tag'].forEach(id => { document.getElementById(id).value = ''; });
    document.getElementById('rule-time-mode').value = 'seeding_time';
    document.getElementById('rule-up-unit').value = 'GiB';
    document.getElementById('rule-speed-unit').value = 'KiB';
    document.getElementById('rule-speed-win').value = 60;
    document.getElementById('rule-pause').checked = false;
    document.getElementById('rule-notify').checked = true;
    document.getElementById('rule-auto-reset').checked = true;
    document.getElementById('rule-min-cooldown').value = 300;
    renderResetTargetsSelector([], null);
    document.getElementById('rule-form-title').textContent = t('card_add_rule');
    document.getElementById('btn-rule-submit').textContent = t('btn_add');
    document.getElementById('btn-rule-cancel').classList.add('hidden');
}

async function saveAutomationSettings() {
    const payload = {
        enabled: document.getElementById('auto-enabled').checked,
        interval: parseInt(document.getElementById('auto-interval').value) || 5,
        alert_disk_gib: parseInt(document.getElementById('auto-alert-disk')?.value || 0) || 0,
        alert_qb_down: document.getElementById('auto-alert-qb')?.checked || false,
        auto_recheck_enabled: document.getElementById('auto-recheck-io')?.checked || false,
        tg_token: document.getElementById('auto-tg-token').value.trim(),
        tg_chat_id: document.getElementById('auto-tg-chat').value.trim(),
        discord_webhook: document.getElementById('auto-discord').value.trim()
    };
    const res = await api('/api/automation/settings', 'POST', payload);
    const d = await res.json();
    if (!res.ok) return alert(d.error || t('save_err'));
    document.getElementById('auto-status-msg').textContent = d.message;
    loadAutomation();
}

async function testNotifications() {
    const msgEl = document.getElementById('auto-status-msg');
    msgEl.textContent = t('auto_testing');
    const res = await api('/api/automation/test', 'POST');
    const d = await res.json();
    msgEl.textContent = d.message;
    if (!d.success) alert(d.message);
}

async function runAutomationNow() {
    const msgEl = document.getElementById('auto-status-msg');
    msgEl.textContent = t('auto_checking');
    const res = await api('/api/automation/run_now', 'POST');
    const d = await res.json();
    msgEl.textContent = d.message;
}

async function submitAutomationRule() {
    const upVal = parseFloat(document.getElementById('rule-up-val').value) || 0, upUnit = document.getElementById('rule-up-unit').value;
    const upMult = upUnit === 'TiB' ? (1024 ** 4) : (upUnit === 'GiB' ? (1024 ** 3) : (1024 ** 2));
    const spVal = parseFloat(document.getElementById('rule-speed-val').value) || 0, spUnit = document.getElementById('rule-speed-unit').value;
    const spMult = spUnit === 'MiB' ? (1024 ** 2) : 1024;
    const resetTargets = [...document.querySelectorAll('.rule-reset-chk:checked')].map(c => parseInt(c.value));

    const payload = {
        name: document.getElementById('rule-name').value.trim(), time_mode: document.getElementById('rule-time-mode').value,
        min_ratio: parseFloat(document.getElementById('rule-ratio').value) || 0, min_seed_days: parseFloat(document.getElementById('rule-days').value) || 0,
        min_uploaded_bytes: upVal > 0 ? Math.round(upVal * upMult) : 0, speed_op: document.getElementById('rule-speed-op').value,
        speed_bytes: spVal > 0 ? (spVal * spMult) : 0, speed_window_min: parseInt(document.getElementById('rule-speed-win').value) || 60,
        action_tag: document.getElementById('rule-tag').value.trim(), action_remove_tag: document.getElementById('rule-remove-tag').value.trim(),
        action_pause: document.getElementById('rule-pause').checked, notify: document.getElementById('rule-notify').checked,
        auto_reset_on_exit: document.getElementById('rule-auto-reset').checked,
        min_notify_cooldown_sec: parseInt(document.getElementById('rule-min-cooldown').value) || 0,
        reset_notified_rule_ids: resetTargets
    };
    const url = editingRuleId !== null ? '/api/automation/rules/update' : '/api/automation/rules';
    if (editingRuleId !== null) payload.id = editingRuleId;
    try {
        const res = await api(url, 'POST', payload);
        const d = await res.json();
        if (!res.ok || d.success === false) return alert(d.error || `HTTP ${res.status}`);
        cancelEditRule(); loadAutomation();
    } catch (e) { console.error('[Automation] submitRule:', e); alert(e.message); }
}

function addAutomationRule() { return submitAutomationRule(); }
async function toggleRule(id) { await api('/api/automation/rules/toggle', 'POST', { id }); loadAutomation(); }
async function deleteRule(id) {
    if (!confirm(t('rule_del_confirm'))) return;
    if (editingRuleId === id) cancelEditRule();
    await api('/api/automation/rules/delete', 'POST', { id });
    loadAutomation();
}
```

#### `web/static/common.js`
```javascript
// web/static/common.js
const VALID_TABS = ['torrents', 'merger', 'summary', 'analytics', 'automation', 'tools'];
const CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content || '';

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

async function api(url, method = 'GET', body = null) {
    const opts = { method, headers: {} };
    if (method === 'POST') {
        opts.headers['X-CSRF-Token'] = CSRF_TOKEN;
        if (body !== null) {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(body);
        }
    }
    try {
        const res = await fetch(url, opts);
        if (res.status === 401) {
            console.error(`[tbr API] 401 Unauthorized: ${method} ${url}`);
            window.location.href = '/login';
            throw new Error('Auth required');
        }
        if (!res.ok) {
            let detail = '';
            try { detail = await res.clone().text(); } catch (_) {}
            console.error(`[tbr API] HTTP ${res.status} (${method} ${url}):`, detail.slice(0, 300));
        }
        return res;
    } catch (err) {
        console.error(`[tbr API] Network error (${method} ${url}):`, err);
        throw err;
    }
}

function formatBytesJS(bytes) {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
    let val = parseFloat(bytes);
    let u = 0;
    while (val >= 1024 && u < units.length - 1) { val /= 1024; u++; }
    return `${val.toFixed(2)} ${units[u]}`;
}

function parseDateToTs(str) {
    if (!str || typeof str !== 'string' || str.includes('неизвестна')) return 0;
    const parts = str.trim().split(' ');
    if (parts.length < 2) return 0;
    const dmy = parts[0].split('.');
    const hm = parts[1].split(':');
    if (dmy.length !== 3 || hm.length !== 2) return 0;
    return new Date(parseInt(dmy[2]), parseInt(dmy[1]) - 1, parseInt(dmy[0]), parseInt(hm[0]), parseInt(hm[1])).getTime();
}

function switchTab(name, updateHash = true) {
    if (!VALID_TABS.includes(name)) name = 'torrents';
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.toggle('active', c.id === 'tab-' + name));
    if (updateHash && window.location.hash !== '#' + name) window.location.hash = name;

    if (name === 'torrents') loadTorrents();
    if (name === 'merger') loadMergerLists();
    if (name === 'summary') loadSummary();
    if (name === 'analytics') {
        loadAnalyticsTab();
        if (typeof loadDeepAnalyticsWidgets === 'function') loadDeepAnalyticsWidgets();
    }
    if (name === 'automation') {
        loadAutomation();
        if (typeof loadAutoExtrasTab === 'function') loadAutoExtrasTab();
    }
    if (name === 'tools') {
        if (typeof loadRainmeterTab === 'function') loadRainmeterTab();
        if (typeof loadToolsTab === 'function') loadToolsTab();
        if (typeof loadSafetyToolsTab === 'function') loadSafetyToolsTab();
        if (typeof loadNetOpsTab === 'function') loadNetOpsTab();
    }
}

function refreshActiveTab() {
    const active = document.querySelector('.tab-btn.active')?.dataset.tab || 'torrents';
    if (active === 'torrents') loadTorrents(true);
    else if (active === 'summary') loadSummary(true);
    else if (active === 'analytics') {
        loadAnalyticsTab();
        if (typeof loadDeepAnalyticsWidgets === 'function') loadDeepAnalyticsWidgets();
    } else if (active === 'automation') {
        loadAutomation();
        if (typeof loadAutoExtrasTab === 'function') loadAutoExtrasTab();
    } else if (active === 'tools') {
        if (typeof loadRainmeterTab === 'function') loadRainmeterTab();
        if (typeof loadToolsTab === 'function') loadToolsTab();
        if (typeof loadSafetyToolsTab === 'function') loadSafetyToolsTab();
        if (typeof loadNetOpsTab === 'function') loadNetOpsTab();
    } else if (active === 'merger') loadTorrents(true);
    checkQbStatus();
}

function syncTabWithHash() {
    const rawHash = (window.location.hash || '').replace('#', '').trim();
    switchTab(VALID_TABS.includes(rawHash) ? rawHash : 'torrents', false);
}
window.addEventListener('hashchange', syncTabWithHash);

document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (typeof openCommandPalette === 'function') openCommandPalette();
    }
});

document.addEventListener('DOMContentLoaded', async () => {
    applyI18n();
    await loadMeAndApplyRole();
    syncTabWithHash();
    if (typeof initSystemStatusAndUpdates === 'function') initSystemStatusAndUpdates();
    if (typeof initTimersUi === 'function') initTimersUi();
    setInterval(checkQbStatus, 5000);
});
```

---

#### `tests_smoke.py`
```python
#!/usr/bin/env python3
"""Быстрый набор смоук-тестов для tbr PRO (патчер, Rainmeter, WinCache, Flask API)."""


def test_patcher():
    import apply_patch
    assert apply_patch.run_self_test() == 0


def test_desktop_snapshot_and_kv():
    from core.desktop_snapshot import format_desktop_kv, get_desktop_snapshot, _compute_top10_cached
    kv = format_desktop_kv({'a': None, 'b': 'null', 'c': '', 'd': 12.5, 'e': 'line1\nline2'})
    assert 'a=-' in kv and 'b=-' in kv and 'c=-' in kv and 'd=12.5' in kv and 'e=line1 line2' in kv

    snap = get_desktop_snapshot()
    for i in range(1, 11):
        assert f'top{i}_name' in snap and f'top{i}_norm' in snap
    for h in range(24):
        assert f'h{h}' in snap

    fake_live = {
        'a' * 40: {'name': 'Huge 2TB', 'uploaded': 2 * 1024 ** 4, 'tracker': 'http://tr1.org', 'tags': ''},
        'b' * 40: {'name': 'Small 50GB', 'uploaded': 50 * 1024 ** 3, 'tracker': 'http://tr2.org', 'tags': ''},
    }
    res_log = _compute_top10_cached(fake_live, 'torrents', 'all', scale_top='log10')
    assert res_log['top1_norm'] == 100.0 and res_log['top2_norm'] > 80.0, f"log10 failed: {res_log}"
    assert res_log['top2_gb'] == 50.0


def test_rainmeter_ini_generation():
    from core.rainmeter_gen import generate_rainmeter_ini, DEFAULT_RM_CONFIG
    cfg_1 = dict(DEFAULT_RM_CONFIG, top_n=7, top_period='7d', scale_top='log10', bg_gradient=True, columns=1)
    ini_1 = generate_rainmeter_ini(cfg_1, 'http://0.0.0.0:5000', 'tbr_api_test')
    assert 'ServerURL=http://127.0.0.1:5000' in ini_1
    assert 'ApiToken=tbr_api_test' in ini_1
    assert 'URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#' in ini_1
    assert '0.0.0.0' not in ini_1 and 'ParseKV.lua' not in ini_1 and 'CURRENTCONFIGHEIGHT' not in ini_1
    assert 'Skin ":Нет"' not in ini_1 and 'Fill LinearGradient MyBgGrad' in ini_1
    assert '[MeasureTop7Name]' in ini_1 and '[MeasureTop8Name]' not in ini_1

    cfg_2 = dict(DEFAULT_RM_CONFIG, columns=2, skin_width=560)
    ini_2 = generate_rainmeter_ini(cfg_2, 'http://127.0.0.1:5000', 'tok')
    assert 'SkinWidth=560' in ini_2


def test_win_cache_safety():
    from core.win_cache_api import get_memory_breakdown, purge_windows_cache, IS_WINDOWS
    mem = get_memory_breakdown()
    assert isinstance(mem, dict) and 'free_mb' in mem and 'standby_mb' in mem
    if not IS_WINDOWS:
        ok, _, _ = purge_windows_cache()
        assert ok is False


def test_flask_endpoints():
    from web.app import app
    from core.profiles_db import profiles_db
    prev_exposed = app.config.get('IS_EXPOSED', False)
    app.config['IS_EXPOSED'] = True
    try:
        cl = app.test_client()
        r_bad = cl.get('/api/widget/desktop?format=ini&token=invalid_token_123')
        assert r_bad.status_code == 401, f"Expected 401 on bad token, got {r_bad.status_code}"

        viewer = next((p for p in profiles_db.list_profiles() if p.get('role') == 'viewer' and p.get('api_token')), None)
        if viewer:
            tok = viewer['api_token']
            r_ok = cl.get(f'/api/widget/desktop?format=ini&token={tok}')
            assert r_ok.status_code == 200 and 'qb_status=' in r_ok.get_data(as_text=True)
            assert cl.get('/api/win_cache/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
            assert cl.get('/api/rainmeter/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
    finally:
        app.config['IS_EXPOSED'] = prev_exposed


def main():
    tests = [
        ("apply_patch --self-test", test_patcher),
        ("desktop_snapshot + log10 + format=ini", test_desktop_snapshot_and_kv),
        ("rainmeter_gen (1-col & 2-col INI)", test_rainmeter_ini_generation),
        ("win_cache cross-platform safety", test_win_cache_safety),
        ("Flask API & RBAC (401/403/200)", test_flask_endpoints),
    ]
    for name, fn in tests:
        fn()
        print(f"✅ [PASS] {name}")
    print("\n🎉 Все смоук-тесты пройдены без ошибок!")


if __name__ == '__main__':
    main()
```

#### `v`
```python
# VREIFY_PROJECT.PY
import os
import sys

REQUIRED_FILES = [
    "VERSION", "tests_smoke.py",
    "core/version.py", "core/ui_defaults.py", "core/app_state_db.py", "core/updater.py",
    "core/keep_awake.py", "core/reliability.py", "core/disaster_recovery.py",
    "core/torrent_diff.py", "core/orphan_scanner.py", "core/private_vault.py",
    "core/smart_timers.py", "core/dnd_digest.py", "core/smart_tagging.py",
    "core/torrent_targets.py", "core/tracker_inspector.py", "core/health_score.py",
    "core/analytics_insights.py", "core/records_service.py", "core/achievements.py",
    "core/disk_monitor.py", "core/sessions.py", "core/soft_trash.py",
    "core/config_vault.py", "core/env_doctor.py", "core/profiles_auth.py",
    "core/qb_actions.py", "core/automation_eval.py", "core/history_queries.py",
    "core/tuner_presets.py", "core/tuner_db.py", "core/tuner_math.py",
    "core/tuner_telemetry.py", "core/tuner_switcher.py", "core/tuner_engine.py",
    "core/win_cache_api.py", "core/win_cache_ctrl.py",
    "core/desktop_metrics.py", "core/desktop_snapshot.py",
    "core/rainmeter_env.py", "core/rainmeter_fonts.py",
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
    "web/routes/tuner_bp.py", "web/routes/rainmeter_bp.py", "web/routes/win_cache_bp.py",
    "web/templates/error.html", "web/templates/kiosk.html",
    "web/templates/partials/tab_tools.html", "web/templates/partials/tab_hygiene_cards.html",
    "web/templates/partials/tab_net_ops.html", "web/templates/partials/tab_auto_extras.html",
    "web/templates/partials/tab_analytics_deep.html", "web/templates/partials/modal_system.html",
    "web/templates/partials/tab_tuner.html", "web/templates/partials/tab_rainmeter.html",
    "web/templates/partials/tab_win_cache.html",
    "web/static/system_tools.js", "web/static/merger_tools.js", "web/static/timers_ui.js",
    "web/static/palette_targets.js", "web/static/analytics_insights.js", "web/static/social_ui.js",
    "web/static/smart_calc.js", "web/static/safety_ui.js", "web/static/hygiene_ui.js",
    "web/static/phase3_ui.js", "web/static/phase4_ui.js", "web/static/hardcore_ui.js",
    "web/static/torrents_merger.js", "web/static/analytics_charts_render.js",
    "web/static/tuner_ui.js", "web/static/tuner_rules_ui.js",
    "web/static/rainmeter_ui.js", "web/static/win_cache_ui.js",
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
    print("✅ Тестовый импорт web.app и main прошёл успешно!")
except Exception as e:
    print(f"❌ Ошибка импорта: {e}")
    sys.exit(1)
```

---

Закидывай в **`patch.md`** и прогоняй:
```powershell
python apply_patch.py
python v
python tests_smoke.py
```
Должно быть **0 ошибок** везде, все файлы строго `< 300` строк, а в браузере после перезапуска `tbr` + `Ctrl+F5` заработают и **очистка кэша Windows**, и **смена окна отсчёта в Rainmeter**, и **логи в F12**! 🚀