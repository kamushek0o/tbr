# core/tuner/tuner_migrations.py
import json
import time
from copy import deepcopy
from core.ops.app_state_db import app_state_db
from core.tuner.tuner_presets import BASE_PROFILE_TEMPLATE, BUILTIN_PRESETS, merge_profile_config
from utils.helpers import write_error_log

DEFAULT_RULE_TEMPLATE = {
    'processes': {'enabled': False, 'names': []},
    'schedule': {'enabled': False, 'start': '01:00', 'end': '08:00', 'days': [0, 1, 2, 3, 4, 5, 6]},
    'external_load': {
        'enabled': False,
        'cpu_enabled': True, 'cpu_warn': 45, 'cpu_recover': 25,
        'net_enabled': True, 'net_warn_pct': 25, 'net_recover_pct': 12,
        'ram_enabled': False, 'ram_min_free': 15, 'ram_recover_free': 25,
        'disk_enabled': False, 'disk_warn': 70, 'disk_recover': 45,
    },
    'enter_sec': 10,
    'exit_sec': 180
}


def _migrate_old_profiles(conn):
    cols = {r['name'] for r in conn.execute("PRAGMA table_info(tuner_profiles)").fetchall()}
    if not cols or 'id' in cols:
        return
    old_rows = [dict(r) for r in conn.execute("SELECT mode, profile_json, updated_at FROM tuner_profiles").fetchall()]
    conn.execute("DROP TABLE IF EXISTS _old_tuner_profiles")
    conn.execute("ALTER TABLE tuner_profiles RENAME TO _old_tuner_profiles")
    conn.execute("""
        CREATE TABLE tuner_profiles (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '⚙️',
            is_builtin INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 10,
            config_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    now = time.time()
    migrated_ids = set()
    for r in old_rows:
        m = r['mode']
        cfg_data = merge_profile_config(BASE_PROFILE_TEMPLATE, json.loads(r.get('profile_json') or '{}'))
        meta = {
            'performance': ('Производительность', '⚡', 2),
            'comfort': ('Комфорт', '🛋️', 4),
        }.get(m, (m.title(), '⚙️', 10))
        conn.execute(
            "INSERT OR REPLACE INTO tuner_profiles (id, name, icon, is_builtin, sort_order, config_json, updated_at) VALUES (?, ?, ?, 1, ?, ?, ?)",
            (m, meta[0], meta[1], meta[2], json.dumps(cfg_data, ensure_ascii=False), float(r.get('updated_at') or now))
        )
        migrated_ids.add(m)
    for idx, p in enumerate(BUILTIN_PRESETS, start=1):
        if p['id'] not in migrated_ids:
            cfg_data = merge_profile_config(BASE_PROFILE_TEMPLATE, p['config'])
            conn.execute(
                "INSERT OR IGNORE INTO tuner_profiles (id, name, icon, is_builtin, sort_order, config_json, updated_at) VALUES (?, ?, ?, 1, ?, ?, ?)",
                (p['id'], p['name'], p['icon'], idx, json.dumps(cfg_data, ensure_ascii=False), now)
            )
    conn.execute("DROP TABLE IF EXISTS _old_tuner_profiles")


def _migrate_old_rules(conn):
    cols = {r['name'] for r in conn.execute("PRAGMA table_info(tuner_switch_rules)").fetchall()}
    if not cols or 'priority' in cols:
        return
    old_row = conn.execute("SELECT rules_json FROM tuner_switch_rules WHERE id = 1").fetchone()
    old_rules = json.loads(old_row['rules_json'] or '{}') if old_row else {}
    conn.execute("DROP TABLE IF EXISTS _old_tuner_switch_rules")
    conn.execute("ALTER TABLE tuner_switch_rules RENAME TO _old_tuner_switch_rules")
    conn.execute("""
        CREATE TABLE tuner_switch_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            priority INTEGER NOT NULL DEFAULT 10,
            name TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            target_profile_id TEXT NOT NULL,
            rule_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    now = time.time()
    def_mode = old_rules.get('default_mode') or 'performance'
    ov_pol = old_rules.get('override_policy') or '2h'
    conn.execute("UPDATE tuner_state SET default_profile_id = ?, manual_override_policy = ? WHERE id = 1", (def_mode, ov_pol))

    prio = 1
    pr = old_rules.get('processes') or {}
    if pr.get('names'):
        rule_cfg = deepcopy(DEFAULT_RULE_TEMPLATE)
        rule_cfg['processes'] = {'enabled': True, 'names': list(pr['names'])}
        rule_cfg['enter_sec'] = int(pr.get('enter_sec', 15) or 15)
        rule_cfg['exit_sec'] = int(pr.get('exit_sec', 180) or 180)
        conn.execute(
            "INSERT INTO tuner_switch_rules (priority, name, enabled, target_profile_id, rule_json, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (prio, 'Отслеживаемые программы', 1 if pr.get('enabled') else 0, pr.get('target_mode', 'comfort'), json.dumps(rule_cfg, ensure_ascii=False), now)
        )
        prio += 1

    ex = old_rules.get('external_load') or {}
    if ex.get('enabled'):
        rule_cfg = deepcopy(DEFAULT_RULE_TEMPLATE)
        rule_cfg['external_load'].update({
            'enabled': True, 'cpu_enabled': True, 'cpu_warn': int(ex.get('cpu_warn', 45)), 'cpu_recover': int(ex.get('cpu_recover', 25)),
            'net_enabled': True, 'net_warn_pct': int(ex.get('net_warn_pct', 25)), 'net_recover_pct': int(ex.get('net_recover_pct', 12)),
            'ram_enabled': True, 'ram_min_free': int(ex.get('ram_min_free', 15)), 'ram_recover_free': int(ex.get('ram_recover_free', 25)),
        })
        rule_cfg['enter_sec'] = int(ex.get('enter_sec', 30) or 30)
        rule_cfg['exit_sec'] = int(ex.get('exit_sec', 300) or 300)
        conn.execute(
            "INSERT INTO tuner_switch_rules (priority, name, enabled, target_profile_id, rule_json, updated_at) VALUES (?, ?, 1, ?, ?, ?)",
            (prio, 'Высокая нагрузка от других программ', ex.get('target_mode', 'comfort'), json.dumps(rule_cfg, ensure_ascii=False), now)
        )
        prio += 1

    for idx, sc in enumerate(old_rules.get('schedules') or [], start=1):
        if isinstance(sc, dict):
            rule_cfg = deepcopy(DEFAULT_RULE_TEMPLATE)
            rule_cfg['schedule'] = {'enabled': True, 'start': sc.get('start', '01:00'), 'end': sc.get('end', '08:00'), 'days': sc.get('days', [0, 1, 2, 3, 4, 5, 6])}
            rule_cfg['enter_sec'], rule_cfg['exit_sec'] = 5, 10
            conn.execute(
                "INSERT INTO tuner_switch_rules (priority, name, enabled, target_profile_id, rule_json, updated_at) VALUES (?, ?, 1, ?, ?, ?)",
                (prio, f"Расписание #{idx}", sc.get('mode', 'performance'), json.dumps(rule_cfg, ensure_ascii=False), now)
            )
            prio += 1
    conn.execute("DROP TABLE IF EXISTS _old_tuner_switch_rules")


def ensure_tuner_tables():
    with app_state_db._lock:
        try:
            with app_state_db._get_conn() as conn:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS tuner_state (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        mode TEXT NOT NULL DEFAULT 'off',
                        auto_switch_enabled INTEGER NOT NULL DEFAULT 0,
                        manual_override_until REAL NOT NULL DEFAULT 0,
                        manual_override_mode TEXT NOT NULL DEFAULT '',
                        manual_override_policy TEXT NOT NULL DEFAULT '2h',
                        poll_interval_sec INTEGER NOT NULL DEFAULT 3,
                        default_profile_id TEXT NOT NULL DEFAULT 'performance',
                        active_rule_id INTEGER NOT NULL DEFAULT 0,
                        baseline_json TEXT NOT NULL DEFAULT '{}',
                        current_limits_json TEXT NOT NULL DEFAULT '{}',
                        dirty_flag INTEGER NOT NULL DEFAULT 0,
                        cooldown_until REAL NOT NULL DEFAULT 0,
                        last_action_ts REAL NOT NULL DEFAULT 0,
                        last_reason TEXT NOT NULL DEFAULT 'Выключен'
                    );
                    CREATE TABLE IF NOT EXISTS tuner_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        mode TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        disk_busy REAL NOT NULL DEFAULT 0,
                        cpu_ext REAL NOT NULL DEFAULT 0,
                        ram_free REAL NOT NULL DEFAULT 0,
                        net_pct REAL NOT NULL DEFAULT 0,
                        old_slots INTEGER NOT NULL DEFAULT 0,
                        new_slots INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE INDEX IF NOT EXISTS idx_tuner_hist_ts ON tuner_history(ts DESC);
                """)
                cols_st = {r['name'] for r in conn.execute("PRAGMA table_info(tuner_state)").fetchall()}
                for col_n, col_d in [('poll_interval_sec', 'INTEGER NOT NULL DEFAULT 3'), ('default_profile_id', "TEXT NOT NULL DEFAULT 'performance'"), ('active_rule_id', 'INTEGER NOT NULL DEFAULT 0')]:
                    if col_n not in cols_st:
                        conn.execute(f"ALTER TABLE tuner_state ADD COLUMN {col_n} {col_d}")
                conn.execute("INSERT OR IGNORE INTO tuner_state (id) VALUES (1)")

                has_prof = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tuner_profiles'").fetchone()
                if has_prof:
                    _migrate_old_profiles(conn)
                else:
                    conn.execute("""
                        CREATE TABLE tuner_profiles (
                            id TEXT PRIMARY KEY, name TEXT NOT NULL, icon TEXT NOT NULL DEFAULT '⚙️',
                            is_builtin INTEGER NOT NULL DEFAULT 0, sort_order INTEGER NOT NULL DEFAULT 10,
                            config_json TEXT NOT NULL, updated_at REAL NOT NULL
                        )
                    """)
                    now = time.time()
                    for idx, p in enumerate(BUILTIN_PRESETS, start=1):
                        cfg_data = merge_profile_config(BASE_PROFILE_TEMPLATE, p['config'])
                        conn.execute(
                            "INSERT INTO tuner_profiles (id, name, icon, is_builtin, sort_order, config_json, updated_at) VALUES (?, ?, ?, 1, ?, ?, ?)",
                            (p['id'], p['name'], p['icon'], idx, json.dumps(cfg_data, ensure_ascii=False), now)
                        )

                has_rules = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tuner_switch_rules'").fetchone()
                if has_rules:
                    _migrate_old_rules(conn)
                else:
                    conn.execute("""
                        CREATE TABLE tuner_switch_rules (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, priority INTEGER NOT NULL DEFAULT 10,
                            name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                            target_profile_id TEXT NOT NULL, rule_json TEXT NOT NULL, updated_at REAL NOT NULL
                        )
                    """)
        except Exception as e:
            write_error_log("ensure_tuner_tables", e)
