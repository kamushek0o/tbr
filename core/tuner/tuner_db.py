# core/tuner/tuner_db.py
import re
import json
import time
from core.ops.app_state_db import app_state_db
from core.tuner.tuner_presets import BASE_PROFILE_TEMPLATE, BUILTIN_PRESETS, merge_profile_config
from core.tuner.tuner_migrations import DEFAULT_RULE_TEMPLATE, ensure_tuner_tables  # noqa: F401
from utils.helpers import write_error_log

ALLOWED_PREFS_KEYS = (
    'max_uploads', 'max_uploads_per_torrent',
    'max_connec', 'max_connec_per_torrent',
    'max_active_uploads', 'up_limit', 'dl_limit'
)

ensure_tuner_tables()


def _slugify(name):
    s = re.sub(r'[^a-z0-9_]+', '_', str(name or '').lower()).strip('_')
    return s[:28] or f"prof_{int(time.time())}"


def get_tuner_state():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                row = conn.execute("SELECT * FROM tuner_state WHERE id = 1").fetchone()
                if row:
                    d = dict(row)
                    d['baseline'] = json.loads(d.get('baseline_json') or '{}')
                    d['current_limits'] = json.loads(d.get('current_limits_json') or '{}')
                    return d
        except Exception as e:
            write_error_log("get_tuner_state", e)
    return {'id': 1, 'mode': 'off', 'auto_switch_enabled': 0, 'poll_interval_sec': 3, 'default_profile_id': 'performance', 'dirty_flag': 0, 'baseline': {}, 'current_limits': {}, 'last_reason': 'Выключен'}


def update_tuner_state(**fields):
    allowed = {
        'mode', 'auto_switch_enabled', 'manual_override_until', 'manual_override_mode',
        'manual_override_policy', 'poll_interval_sec', 'default_profile_id', 'active_rule_id',
        'baseline_json', 'current_limits_json', 'dirty_flag', 'cooldown_until', 'last_action_ts', 'last_reason'
    }
    upd = {k: v for k, v in fields.items() if k in allowed}
    if not upd:
        return
    with app_state_db._lock:
        try:
            clause = ", ".join(f"{k} = ?" for k in upd)
            with app_state_db._get_conn() as conn:
                conn.execute(f"UPDATE tuner_state SET {clause} WHERE id = 1", list(upd.values()))
        except Exception as e:
            write_error_log("update_tuner_state", e)


def list_tuner_profiles():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                rows = conn.execute("SELECT * FROM tuner_profiles ORDER BY sort_order ASC, name ASC").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d['config'] = merge_profile_config(BASE_PROFILE_TEMPLATE, json.loads(d.pop('config_json') or '{}'))
                    out.append(d)
                return out
        except Exception:
            return []


def get_tuner_profiles_map():
    return {p['id']: p for p in list_tuner_profiles()}


def _sanitize_cfg_by_template(tmpl, val):
    out = {}
    for k, tv in tmpl.items():
        v = val.get(k, tv) if isinstance(val, dict) else tv
        if isinstance(tv, dict):
            out[k] = _sanitize_cfg_by_template(tv, v)
        elif isinstance(tv, bool):
            out[k] = bool(v)
        elif isinstance(tv, int):
            out[k] = int(float(v)) if v not in (None, '') else tv
        else:
            out[k] = str(v) if v is not None else tv
    return out


def save_tuner_profile(pid, name, icon, config_dict, is_new=False):
    clean_id = _slugify(pid or name)
    clean_name = str(name or '').strip()[:40] or 'Профиль'
    clean_icon = str(icon or '⚙️').strip()[:8] or '⚙️'
    merged = _sanitize_cfg_by_template(BASE_PROFILE_TEMPLATE, merge_profile_config(BASE_PROFILE_TEMPLATE, config_dict))
    now = time.time()
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            if is_new:
                base_id = clean_id
                idx = 1
                while conn.execute("SELECT 1 FROM tuner_profiles WHERE id = ?", (clean_id,)).fetchone():
                    idx += 1
                    clean_id = f"{base_id}_{idx}"
                max_ord = conn.execute("SELECT COALESCE(MAX(sort_order), 10) FROM tuner_profiles").fetchone()[0]
                conn.execute(
                    "INSERT INTO tuner_profiles (id, name, icon, is_builtin, sort_order, config_json, updated_at) VALUES (?, ?, ?, 0, ?, ?, ?)",
                    (clean_id, clean_name, clean_icon, int(max_ord) + 1, json.dumps(merged, ensure_ascii=False), now)
                )
            else:
                conn.execute(
                    "UPDATE tuner_profiles SET name = ?, icon = ?, config_json = ?, updated_at = ? WHERE id = ?",
                    (clean_name, clean_icon, json.dumps(merged, ensure_ascii=False), now, clean_id)
                )
    return get_tuner_profiles_map().get(clean_id)


def delete_tuner_profile(pid):
    st = get_tuner_state()
    if pid == st.get('default_profile_id'):
        return False, "Нельзя удалить профиль, выбранный по умолчанию!"
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM tuner_profiles").fetchone()[0]
            if cnt <= 1:
                return False, "Нельзя удалить последний профиль!"
            conn.execute("UPDATE tuner_switch_rules SET enabled = 0 WHERE target_profile_id = ?", (pid,))
            conn.execute("DELETE FROM tuner_profiles WHERE id = ?", (pid,))
            if st.get('mode') == pid:
                conn.execute("UPDATE tuner_state SET mode = ?, current_limits_json = '{}' WHERE id = 1", (st.get('default_profile_id', 'performance'),))
            if st.get('manual_override_mode') == pid:
                conn.execute("UPDATE tuner_state SET manual_override_mode = '', manual_override_until = 0 WHERE id = 1")
    return True, "Профиль удалён (связанные правила отключены)"


def reset_builtin_presets():
    now = time.time()
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            for idx, p in enumerate(BUILTIN_PRESETS, start=1):
                cfg_data = merge_profile_config(BASE_PROFILE_TEMPLATE, p['config'])
                conn.execute(
                    "INSERT OR REPLACE INTO tuner_profiles (id, name, icon, is_builtin, sort_order, config_json, updated_at) VALUES (?, ?, ?, 1, ?, ?, ?)",
                    (p['id'], p['name'], p['icon'], idx, json.dumps(cfg_data, ensure_ascii=False), now)
                )
    return list_tuner_profiles()


def list_switch_rules():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                rows = conn.execute("SELECT * FROM tuner_switch_rules ORDER BY priority ASC, id ASC").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d['config'] = merge_profile_config(DEFAULT_RULE_TEMPLATE, json.loads(d.pop('rule_json') or '{}'))
                    out.append(d)
                return out
        except Exception:
            return []


def save_switch_rule(rule_id, name, enabled, target_profile_id, rule_cfg):
    merged = merge_profile_config(DEFAULT_RULE_TEMPLATE, rule_cfg)
    now = time.time()
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            if rule_id:
                conn.execute(
                    "UPDATE tuner_switch_rules SET name = ?, enabled = ?, target_profile_id = ?, rule_json = ?, updated_at = ? WHERE id = ?",
                    (str(name or 'Правило')[:60], 1 if enabled else 0, str(target_profile_id), json.dumps(merged, ensure_ascii=False), now, int(rule_id))
                )
                return int(rule_id)
            max_p = conn.execute("SELECT COALESCE(MAX(priority), 0) FROM tuner_switch_rules").fetchone()[0]
            cur = conn.execute(
                "INSERT INTO tuner_switch_rules (priority, name, enabled, target_profile_id, rule_json, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (int(max_p) + 1, str(name or 'Правило')[:60], 1 if enabled else 0, str(target_profile_id), json.dumps(merged, ensure_ascii=False), now)
            )
            return cur.lastrowid


def delete_switch_rule(rule_id):
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            conn.execute("DELETE FROM tuner_switch_rules WHERE id = ?", (int(rule_id),))


def move_switch_rule(rule_id, direction):
    rules = list_switch_rules()
    idx = next((i for i, r in enumerate(rules) if r['id'] == int(rule_id)), -1)
    if idx < 0:
        return
    swap_idx = idx - 1 if direction == 'up' else idx + 1
    if not (0 <= swap_idx < len(rules)):
        return
    rules[idx], rules[swap_idx] = rules[swap_idx], rules[idx]
    with app_state_db._lock:
        with app_state_db._get_conn() as conn:
            for p_idx, r in enumerate(rules, start=1):
                conn.execute("UPDATE tuner_switch_rules SET priority = ? WHERE id = ?", (p_idx, r['id']))


def add_tuner_history(mode, event_type, reason, metrics, old_slots, new_slots):
    now = time.time()
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    """INSERT INTO tuner_history
                       (ts, mode, event_type, reason, disk_busy, cpu_ext, ram_free, net_pct, old_slots, new_slots)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        now, str(mode), str(event_type), str(reason)[:220],
                        round(float(metrics.get('disk_busy', 0)), 1), round(float(metrics.get('cpu_ext', 0)), 1),
                        round(float(metrics.get('ram_free', 0)), 1), round(float(metrics.get('channel_pct', 0)), 1),
                        int(old_slots or 0), int(new_slots or 0)
                    )
                )
                conn.execute("DELETE FROM tuner_history WHERE ts < ?", (now - 48 * 3600,))
        except Exception as e:
            write_error_log("add_tuner_history", e)


def get_tuner_history(limit=30):
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                return [dict(r) for r in conn.execute("SELECT * FROM tuner_history ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
        except Exception:
            return []
