# core/rainmeter/rainmeter_presets.py
import json
import time
from copy import deepcopy
from utils.config import cfg
from core.ops.app_state_db import app_state_db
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


def _clamp_int(val, default, lo, hi, strict=False):
    if val is None or val == '':
        return default
    try:
        n = int(val)
    except (ValueError, TypeError):
        if strict:
            raise ValueError(f'Некорректное целое: {val}')
        return default
    return max(lo, min(hi, n))


def save_rm_config(patch, strict=False):
    cur = get_saved_rm_config()
    if isinstance(patch, dict):
        for k in DEFAULT_RM_CONFIG:
            if k in patch:
                cur[k] = patch[k]
    cur['columns'] = 2 if _clamp_int(cur.get('columns'), 1, 1, 2, strict) == 2 else 1
    cur['skin_width'] = _clamp_int(cur.get('skin_width'), 350, 240, 650, strict)
    cur['top_n'] = _clamp_int(cur.get('top_n'), 5, 3, 10, strict)
    cur['speed_precision'] = _clamp_int(cur.get('speed_precision'), 2, 0, 2, strict)
    cur['bg_opacity'] = _clamp_int(cur.get('bg_opacity'), 88, 0, 100, strict)
    cur['border_opacity'] = _clamp_int(cur.get('border_opacity'), 18, 0, 100, strict)
    cur['border_width'] = _clamp_int(cur.get('border_width'), 1, 0, 4, strict)
    cur['border_radius'] = _clamp_int(cur.get('border_radius'), 12, 0, 30, strict)
    cur['padding'] = _clamp_int(cur.get('padding'), 12, 4, 32, strict)
    cur['font_title_size'] = _clamp_int(cur.get('font_title_size'), 12, 9, 22, strict)
    cur['font_val_size'] = _clamp_int(cur.get('font_val_size'), 11, 9, 20, strict)
    cur['font_small_size'] = _clamp_int(cur.get('font_small_size'), 9, 7, 16, strict)
    cur['poll_sec'] = _clamp_int(cur.get('poll_sec'), 2, 1, 10, strict)
    cur['graph_height'] = _clamp_int(cur.get('graph_height'), 56, 20, 160, strict)
    cur['graph_24h_height'] = _clamp_int(cur.get('graph_24h_height'), 40, 16, 120, strict)
    cur['bar_thickness'] = _clamp_int(cur.get('bar_thickness'), 5, 2, 16, strict)
    cur['top_bar_thickness'] = _clamp_int(cur.get('top_bar_thickness'), 3, 2, 12, strict)
    cur['graph_opacity'] = _clamp_int(cur.get('graph_opacity'), 75, 10, 100, strict)
    cur['bg_angle'] = _clamp_int(cur.get('bg_angle'), 180, 0, 360, strict)
    if cur.get('top_period') not in ('all', '1d', '7d', '30d'):
        cur['top_period'] = 'all'
    if cur.get('top_group_by') not in ('torrents', 'trackers', 'tags'):
        cur['top_group_by'] = 'torrents'
    if cur.get('scale_24h') not in ('lin', 'log10'):
        cur['scale_24h'] = 'lin'
    if cur.get('scale_top') not in ('lin', 'log10'):
        cur['scale_top'] = 'lin'
    if cur.get('speed_unit') not in ('mib', 'mbs', 'mbps'):
        cur['speed_unit'] = 'mib'
    if cur.get('graph_mode') not in ('up_dl', 'up'):
        cur['graph_mode'] = 'up_dl'
    raw_order = cur.get('block_order') if isinstance(cur.get('block_order'), list) else []
    clean_order = [b for b in raw_order if b in DEFAULT_BLOCK_ORDER]
    for b in DEFAULT_BLOCK_ORDER:
        if b not in clean_order:
            clean_order.append(b)
    cur['block_order'] = clean_order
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
