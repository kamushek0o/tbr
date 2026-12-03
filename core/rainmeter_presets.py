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
