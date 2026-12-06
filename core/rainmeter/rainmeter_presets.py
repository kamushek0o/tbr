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
