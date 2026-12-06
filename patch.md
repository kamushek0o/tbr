Вот это по-настоящему злая и правильная инженерная фича, бро! Когда 100-гигабайтная раздача хешируется на HDD, а в этот момент рой долбит диск сотнями случайных 16-килобайтных чтений и записей — скорость проверки падает в 5–10 раз, а головки диска стрекочут как пулемёт. 

Монопольный доступ даёт диску читать пластину строго линейно на полной скорости SATA/NVMe (150–250+ МБ/с). И главное — **железная защита от амнезии**: слепок пишется в `app_state.db` строго ДО паузы, поэтому старые паузы никогда не проснутся случайно, а гистерезис в 10 секунд не даст раздачам дергаться между несколькими файлами в очереди.

### План работ
1. **Ядро контроллера (`core/turbo_recheck.py`):**
   * Таблица `turbo_recheck_state` в `app_state.db`.
   * Защита от амнезии: слепок строго активных раздач (`uploading`, `downloading`, `stalled*`, `forced*`, `queued*`), игнорируя старые паузы и проверяемые торренты.
   * Изоляция тома (`SAME_DISK` через `_get_mount_key` vs `ALL`).
   * Гистерезис 10с (защита от дребезга между торрентами очереди) и Crash Recovery при старте сервера.
2. **Интеграция в тикер (`core/tuner_engine.py`):**
   * Включение вызова `turbo_recheck_ctrl.tick(ip, port, live)` в 2–3-секундный цикл опроса для моментальной реакции.
3. **Бэкенд и API (`web/routes/turbo_recheck_bp.py`, `web/app.py`):**
   * Маршруты `/api/turbo_recheck/status`, `/api/turbo_recheck/settings` и аварийный возврат `/api/turbo_recheck/emergency_restore`.
4. **Интерфейс, информер и тесты (`web/templates/partials/tab_automation.html`, `web/templates/index.html`, `web/static/turbo_recheck_ui.js`, `tests_smoke.py`, `v`):**
   * Панель управления в «Автопилоте», индикатор статуса в реальном времени в шапке дашборда и смоук-тесты.

---

#### `core/turbo_recheck.py`
```python
# core/turbo_recheck.py
import json
import time
import threading
from utils.helpers import write_log, write_error_log
from core.app_state_db import app_state_db
from core.disk_monitor import _get_mount_key
from core.qb_api import detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info, send_qb_command
from core.lineage_notes_events import push_activity

CHECKING_STATES = {'checkingup', 'checkingdl', 'checkingresumedata'}
ACTIVE_STATES = {'uploading', 'downloading', 'stalledup', 'stalleddl', 'forcedup', 'forceddl', 'queuedup', 'queueddl'}


class TurboRecheckController:
    def __init__(self):
        self._lock = threading.Lock()
        self._init_table()
        threading.Thread(target=self._delayed_crash_recovery, daemon=True).start()

    def _init_table(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS turbo_recheck_state (
                            id INTEGER PRIMARY KEY CHECK(id = 1),
                            enabled INTEGER NOT NULL DEFAULT 0,
                            is_active INTEGER NOT NULL DEFAULT 0,
                            scope_mode TEXT NOT NULL DEFAULT 'ALL',
                            cooldown_sec INTEGER NOT NULL DEFAULT 10,
                            paused_hashes_json TEXT NOT NULL DEFAULT '[]',
                            target_drive TEXT NOT NULL DEFAULT '',
                            started_at REAL NOT NULL DEFAULT 0,
                            last_check_seen_at REAL NOT NULL DEFAULT 0
                        );
                    """)
                    conn.execute("INSERT OR IGNORE INTO turbo_recheck_state (id) VALUES (1)")
            except Exception as e:
                write_error_log("turbo_recheck init", e)

    def get_state(self):
        with app_state_db._lock:
            try:
                with app_state_db._get_conn() as conn:
                    row = conn.execute("SELECT * FROM turbo_recheck_state WHERE id = 1").fetchone()
                    if row:
                        d = dict(row)
                        d['paused_hashes'] = json.loads(d.get('paused_hashes_json') or '[]')
                        return d
            except Exception:
                pass
        return {
            'id': 1, 'enabled': 0, 'is_active': 0, 'scope_mode': 'ALL',
            'cooldown_sec': 10, 'paused_hashes': [], 'target_drive': '',
            'started_at': 0, 'last_check_seen_at': 0
        }

    def save_settings(self, enabled=None, scope_mode=None, cooldown_sec=None):
        st = self.get_state()
        en = int(enabled) if enabled is not None else st['enabled']
        mode = 'SAME_DISK' if str(scope_mode).upper() == 'SAME_DISK' else 'ALL'
        cd = max(3, min(300, int(cooldown_sec if cooldown_sec is not None else st['cooldown_sec'])))

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    "UPDATE turbo_recheck_state SET enabled = ?, scope_mode = ?, cooldown_sec = ? WHERE id = 1",
                    (en, mode, cd)
                )
        app_state_db.add_audit_event('automation', 'Настройки Турбо-Речека', f"enabled={bool(en)}, scope={mode}, cd={cd}s", actor='admin')
        return self.get_state()

    def _delayed_crash_recovery(self):
        time.sleep(4.0)
        st = self.get_state()
        if not st.get('is_active') or not st.get('paused_hashes'):
            return

        ip, port = detect_qbittorrent_port()
        if not port or not check_qb_api_alive(ip, port):
            return

        live = get_live_torrent_info(ip, port)
        is_checking_now = any(str(v.get('state', '')).lower() in CHECKING_STATES for v in live.values())
        if not is_checking_now:
            hashes = st['paused_hashes']
            send_qb_command(ip, port, 'start', '|'.join(hashes))
            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute(
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )
            write_log('automation', f"Турбо-речек: Crash Recovery восстановил {len(hashes)} раздач после перезапуска сервера")
            app_state_db.add_audit_event('automation', 'Турбо-речек (Crash Recovery)', f"Возобновлено раздач: {len(hashes)}")

    def emergency_restore(self, actor='admin'):
        with self._lock:
            st = self.get_state()
            hashes = st.get('paused_hashes') or []
            ip, port = detect_qbittorrent_port()
            if hashes and port:
                send_qb_command(ip, port, 'start', '|'.join(hashes))

            with app_state_db._lock:
                with app_state_db._get_conn() as conn:
                    conn.execute(
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )

            msg = f"Принудительно возобновлено {len(hashes)} раздач из слепка"
            write_log('automation', f"Турбо-речек аварийный возврат: {msg}")
            app_state_db.add_audit_event('automation', 'Турбо-речек аварийный сброс', msg, actor=actor)
            push_activity('turbo_recheck', msg)
            return True, msg

    def tick(self, ip, port, live):
        st = self.get_state()
        if not st.get('enabled') and not st.get('is_active'):
            return

        now = time.time()
        checking_torrents = {}
        for raw_h, info in (live or {}).items():
            if str(info.get('state', '')).lower() in CHECKING_STATES:
                checking_torrents[raw_h.lower()] = info

        if checking_torrents:
            with self._lock:
                with app_state_db._lock:
                    with app_state_db._get_conn() as conn:
                        conn.execute("UPDATE turbo_recheck_state SET last_check_seen_at = ? WHERE id = 1", (now,))

                if not st.get('is_active'):
                    checking_drives = set()
                    for info in checking_torrents.values():
                        path = info.get('content_path') or info.get('save_path') or ''
                        checking_drives.add(_get_mount_key(path))

                    scope_mode = st.get('scope_mode', 'ALL')
                    target_drive_lbl = ", ".join(sorted(checking_drives)) if checking_drives else "ALL"
                    if scope_mode == 'ALL':
                        target_drive_lbl = "ALL"

                    snapshot_hashes = []
                    checking_hashes = set(checking_torrents.keys())
                    for raw_h, info in (live or {}).items():
                        hl = raw_h.lower()
                        if hl in checking_hashes:
                            continue
                        cur_state = str(info.get('state', '')).lower()
                        if cur_state in ACTIVE_STATES:
                            if scope_mode == 'SAME_DISK':
                                p = info.get('content_path') or info.get('save_path') or ''
                                if _get_mount_key(p) not in checking_drives:
                                    continue
                            snapshot_hashes.append(raw_h)

                    if snapshot_hashes:
                        with app_state_db._lock:
                            with app_state_db._get_conn() as conn:
                                conn.execute(
                                    """UPDATE turbo_recheck_state
                                       SET is_active = 1, paused_hashes_json = ?, target_drive = ?,
                                           started_at = ?, last_check_seen_at = ?
                                       WHERE id = 1""",
                                    (json.dumps(snapshot_hashes), target_drive_lbl, now, now)
                                )
                        send_qb_command(ip, port, 'stop', '|'.join(snapshot_hashes))
                        log_msg = f"Приостановлено {len(snapshot_hashes)} активных раздач для монопольной проверки ({target_drive_lbl})"
                        write_log('automation', f"Турбо-речек: {log_msg}")
                        app_state_db.add_audit_event('automation', 'Турбо-речек активирован', log_msg)
                        push_activity('turbo_recheck', log_msg)
        else:
            if st.get('is_active'):
                cooldown = max(3, int(st.get('cooldown_sec', 10)))
                last_seen = float(st.get('last_check_seen_at') or 0)
                if (now - last_seen) >= cooldown:
                    with self._lock:
                        hashes = st.get('paused_hashes') or []
                        if hashes:
                            send_qb_command(ip, port, 'start', '|'.join(hashes))

                        with app_state_db._lock:
                            with app_state_db._get_conn() as conn:
                                conn.execute(
                                    "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', target_drive = '' WHERE id = 1"
                                )
                        log_msg = f"Проверка завершена. Возобновлено {len(hashes)} раздач из слепка"
                        write_log('automation', f"Турбо-речек: {log_msg}")
                        app_state_db.add_audit_event('automation', 'Турбо-речек завершён', log_msg)
                        push_activity('turbo_recheck', log_msg)


turbo_recheck_ctrl = TurboRecheckController()
```

#### `web/routes/turbo_recheck_bp.py`
```python
# web/routes/turbo_recheck_bp.py
from flask import Blueprint, request, jsonify, g
from core.turbo_recheck import turbo_recheck_ctrl

turbo_recheck_bp = Blueprint('turbo_recheck_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


@turbo_recheck_bp.route('/api/turbo_recheck/status')
def api_turbo_recheck_status():
    st = turbo_recheck_ctrl.get_state()
    return jsonify({
        'enabled': bool(st.get('enabled')),
        'is_active': bool(st.get('is_active')),
        'scope_mode': st.get('scope_mode', 'ALL'),
        'cooldown_sec': st.get('cooldown_sec', 10),
        'paused_count': len(st.get('paused_hashes') or []),
        'target_drive': st.get('target_drive', ''),
        'started_at': st.get('started_at', 0)
    })


@turbo_recheck_bp.route('/api/turbo_recheck/settings', methods=['POST'])
def api_turbo_recheck_settings():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    st = turbo_recheck_ctrl.save_settings(
        enabled=d.get('enabled'),
        scope_mode=d.get('scope_mode'),
        cooldown_sec=d.get('cooldown_sec')
    )
    return jsonify({'success': True, 'state': st})


@turbo_recheck_bp.route('/api/turbo_recheck/emergency_restore', methods=['POST'])
def api_turbo_recheck_emergency():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg = turbo_recheck_ctrl.emergency_restore(actor=actor)
    return jsonify({'success': ok, 'message': msg})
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
from core.turbo_recheck import turbo_recheck_ctrl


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
        if qb_up:
            turbo_recheck_ctrl.tick(ip, port, live)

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
from web.routes.turbo_recheck_bp import turbo_recheck_bp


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
    deep_analytics_bp, ux_bp, hardcore_bp, tuner_bp, rainmeter_bp, win_cache_bp,
    turbo_recheck_bp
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
                    <label class="row-gap pointer lbl-xs">
                        <input type="checkbox" id="auto-alert-qb"> Алерт при отвале WebUI qBittorrent (> 2.5 мин)
                    </label>
                    <label class="row-gap pointer lbl-xs">
                        <input type="checkbox" id="auto-recheck-io"> Авто-перепроверка при ошибках диска (I/O, макс. 1 попытка -> тег io-error)
                    </label>
                </div>
            </div>

            <!-- МОНОПОЛЬНЫЙ ТУРБО-РЕЧЕК -->
            <div class="card mb-10" style="background:var(--bg-input); border:1px solid var(--border); padding:8px 12px;">
                <div class="row-between mb-6">
                    <div class="row-gap">
                        <span class="lbl-sm" style="margin:0; color:var(--accent); font-weight:800;">⚡ МОНОПОЛЬНЫЙ ТУРБО-РЕЧЕК (EXCLUSIVE TURBO-CHECK)</span>
                        <span id="turbo-recheck-status-badge" class="badge badge-pause">Выключен</span>
                    </div>
                    <div class="row-gap">
                        <button class="btn btn-xs" onclick="saveTurboRecheckSettings()">💾 Сохранить</button>
                        <button id="btn-turbo-emergency-restore" class="btn btn-danger btn-xs hidden" onclick="emergencyRestoreTurboRecheck()">♻️ Вернуть раздачи из слепка</button>
                    </div>
                </div>
                <div class="row-wrap" style="gap:14px; align-items:flex-end;">
                    <label class="row-gap pointer lbl-xs">
                        <input type="checkbox" id="turbo-recheck-en" onchange="saveTurboRecheckSettings()"> <b>Включить Турбо-Речек</b>
                    </label>
                    <div class="row-gap">
                        <span class="lbl-xs muted-text">Область глушения:</span>
                        <select id="turbo-recheck-scope" class="form-control" style="width:160px; font-size:11px;">
                            <option value="ALL">Все диски (Весь клиент)</option>
                            <option value="SAME_DISK">Только на том же диске (HDD)</option>
                        </select>
                    </div>
                    <div class="row-gap">
                        <span class="lbl-xs muted-text">Пауза завершения (сек):</span>
                        <input type="number" id="turbo-recheck-cooldown" class="form-control" style="width:70px; font-size:11px;" min="3" max="300" value="10">
                    </div>
                </div>
                <div class="lbl-micro muted-text mt-10">Автоматически глушит активные раздачи на время хеширования, позволяя диску читать данные линейно на полной скорости шины.</div>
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

#### `web/templates/index.html`
```html
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
    <meta name="csrf-token" content="{{ csrf_token }}">
    <meta name="theme-color" content="#1a1a20">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <link rel="manifest" href="/manifest.json">
    <link rel="apple-touch-icon" href="/apple-touch-icon.png">
    <title>tbr PRO — Швейцарский нож qBittorrent</title>
    <link rel="stylesheet" href="/static/style.css?v={{ v }}">
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.min.js"></script>
</head>
<body>
<header>
    <div class="row-gap">
        <svg class="logo-svg" viewBox="0 0 48 48" fill="none">
            <rect width="48" height="48" rx="10" fill="#1A1A20"/>
            <path d="M26 6L12 26H24L20 42L36 22H24L26 6Z" fill="#2ECC71" stroke="#2ECC71" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <span class="logo-text">tbr PRO</span>
        <span id="qb-status-badge" class="badge badge-pause pointer" onclick="toggleQbPower()" data-i18n="qb_loading">⏳ qB...</span>
        <span id="tuner-header-badge" class="badge badge-pause pointer admin-only" onclick="switchTab('automation')" title="Адаптивный авто-тюнер qB">🎛️ Тюнер: Выкл</span>
        <span id="turbo-recheck-header-badge" class="badge badge-stall hidden pointer admin-only" onclick="switchTab('automation')" title="Монопольный Турбо-Речек активен">⚡ Турбо-Речек</span>
        <button id="update-available-badge" class="btn btn-xs hidden" style="background:var(--warning); color:#000;" onclick="openUpdateModal(false)">⬆️ Доступно обновление</button>
    </div>
    <div class="nav-tabs">
        <button class="tab-btn active" data-tab="torrents" onclick="switchTab('torrents')" data-i18n="tab_torrents">⚡ Раздачи</button>
        <button class="tab-btn" data-tab="merger" onclick="switchTab('merger')" data-i18n="tab_merger">🔀 Подменщик</button>
        <button class="tab-btn" data-tab="summary" onclick="switchTab('summary')" data-i18n="tab_summary">📊 Сводка</button>
        <button class="tab-btn" data-tab="analytics" onclick="switchTab('analytics')" data-i18n="tab_analytics">📈 Аналитика</button>
        <button class="tab-btn" data-tab="automation" onclick="switchTab('automation')" data-i18n="tab_automation">🤖 Автопилот</button>
        <button class="tab-btn" data-tab="tools" onclick="switchTab('tools')" data-i18n="tab_tools">🛠️ Инструменты</button>
    </div>
    <div class="row-gap">
        <button class="btn btn-secondary" title="Палитра команд (Ctrl+K)" onclick="openCommandPalette()">🔍 Ctrl+K</button>
        <button id="btn-smart-freeze" class="btn btn-secondary admin-only" title="Заморозить/возобновить только активные раздачи" onclick="toggleSmartFreeze()">❄️ Заморозка</button>
        <button id="btn-snooze-timer" class="btn btn-secondary admin-only" title="Таймер сна для торрентов" onclick="openSnoozeModal()">😴 Сон</button>
        <button id="btn-panic-killswitch" class="btn btn-danger admin-only" title="Экстренная остановка всех раздач (на мобильном удерживайте 2с)" onclick="onPanicBtnClick()">🚨 Экстренная пауза</button>
        <button class="btn btn-secondary" title="Обновить текущую вкладку" onclick="refreshActiveTab()">↻</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
        <button class="btn btn-secondary" onclick="openCustomizeModal()">🎨 Оформление</button>
        <button class="btn btn-secondary" title="Сменить свой пароль" onclick="changeSelfPassword()">🔑</button>
        <button class="btn btn-secondary admin-only" onclick="openSettingsModal()" data-i18n="btn_settings">⚙️ Настройки</button>
        <button class="btn btn-secondary admin-only" onclick="restartQb()" data-i18n="btn_restart_qb">🔄 Перезапуск qB</button>
        {% if auth_enabled %}
        <a href="/logout" class="btn btn-danger" data-i18n="btn_logout">🚪 Выйти</a>
        {% endif %}
    </div>
</header>

<main>
    <div id="tab-torrents" class="tab-content active">
        <div class="torrent-left">
            <div class="table-toolbar">
                <input type="text" id="search-box" class="search-input" placeholder="🔍 Поиск раздач..." data-i18n-ph="search_ph" oninput="filterTorrents()">
                <select id="filter-tag-select" class="form-control" style="width:120px; font-size:12px;" onchange="filterTorrents()"><option value="">Все теги</option></select>
                <select id="filter-tracker-select" class="form-control" style="width:130px; font-size:12px;" onchange="filterTorrents()"><option value="">Все трекеры</option></select>
                <select id="filter-tracker-err-select" class="form-control" style="width:165px; font-size:12px;" onchange="filterTorrents()">
                    <option value="">Проблемы с трекерами</option><option value="any">⚠️ Любая ошибка</option>
                    <option value="unregistered">🚫 Не зарегистрирована</option><option value="auth">🔑 Ошибка passkey/авторизации</option>
                    <option value="timeout">⏱️ Превышен таймаут</option><option value="other">❓ Прочие ошибки</option>
                </select>
                <button class="btn btn-xs admin-only" onclick="openPreflightModal()">➕ Добавить</button>
                <button class="btn btn-secondary admin-only" onclick="scanDeadTorrents()" data-i18n="btn_scan_dead">🩺 Мёртвые</button>
                <button class="btn btn-secondary" onclick="loadTorrents(true)" data-i18n="btn_refresh">🔄</button>
            </div>
            <div id="saved-views-bar" class="row-wrap" style="padding:5px 12px; border-bottom:1px solid var(--border); gap:6px;"></div>
            <div id="bulk-actions-bar" class="row-between hidden" style="background:var(--bg-input); padding:6px 12px; border-bottom:1px solid var(--border);">
                <span class="lbl-xs">Выбрано раздач: <b id="bulk-selected-count" class="accent-txt">0</b></span>
                <div class="row-gap" style="gap:6px;">
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('stop')">⏸️ Пауза</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('start')">▶️ Пуск</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('addTags')">🏷️ +Тег</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('removeTags')">✂️ -Тег</button>
                </div>
            </div>
            <div class="table-container">
                <table>
                    <thead>
                        <tr>
                            <th style="width:28px;"><input type="checkbox" onchange="toggleSelectAllVisible(this)" title="Выбрать все видимые"></th>
                            <th onclick="sortTable('name')"><span data-i18n="th_name">Имя раздачи</span> <span id="sort-icon-name"></span></th>
                            <th onclick="sortTable('size')"><span data-i18n="th_size">Размер</span> <span id="sort-icon-size"></span></th>
                            <th onclick="sortTable('uploaded')"><span data-i18n="th_uploaded">Отдано</span> <span id="sort-icon-uploaded"></span></th>
                            <th onclick="sortTable('ratio')"><span data-i18n="th_ratio">Ratio</span> <span id="sort-icon-ratio"></span></th>
                            <th onclick="sortTable('health_score')"><span>💎 Ценность</span> <span id="sort-icon-health_score"></span></th>
                            <th onclick="sortTable('state')"><span data-i18n="th_state">Состояние</span> <span id="sort-icon-state"></span></th>
                            <th onclick="sortTable('save_path')"><span data-i18n="th_path">Путь</span> <span id="sort-icon-save_path"></span></th>
                        </tr>
                    </thead>
                    <tbody id="torrents-tbody"><tr><td colspan="8" class="center-msg" data-i18n="loading_torrents">Загрузка раздач...</td></tr></tbody>
                </table>
            </div>
        </div>
        <div class="torrent-right">
            <div class="card">
                <div class="card-title" data-i18n="card_selected">ВЫБРАННАЯ РАЗДАЧА</div>
                <div id="selected-title" class="muted-text" style="margin-bottom: 10px; overflow:hidden; text-overflow:ellipsis;" data-i18n="select_left">Выберите раздачу слева</div>
                <div class="grid-3 mb-10">
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('stop')" data-i18n="btn_pause">⏸️ Пауза</button>
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('start')" data-i18n="btn_start">▶️ Пуск</button>
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('setForceStart')" data-i18n="btn_force">⚡ Форс</button>
                </div>
                <button class="btn w-full center-btn mb-8" onclick="goToAnalyticsWithTorrent()" data-i18n="btn_forecast">🔮 Рассчитать прогноз</button>
                <button class="btn btn-secondary w-full center-btn mb-8" onclick="openTorrentInspectorModal()">🔬 Пиры, заметки и файлы</button>
                <div class="grid-2 mb-8">
                    <button class="btn btn-secondary center-btn admin-only" onclick="openTargetModal()">🎯 Цель</button>
                    <button class="btn btn-secondary center-btn admin-only" onclick="openExpirationModal()">⏳ Срок</button>
                </div>
                <div class="grid-2 mb-8">
                    <button class="btn btn-secondary center-btn admin-only" onclick="toggleSelectedSniper()">📡 Маячок</button>
                    <button class="btn btn-secondary center-btn admin-only" onclick="enqueueSelectedRecheck()">💽 Речек (очер.)</button>
                </div>
                <button class="btn btn-danger w-full center-btn admin-only" onclick="deleteSelectedTorrent()">🗑️ Удалить раздачу</button>
            </div>
            <div class="card danger-border admin-only">
                <div class="card-title" style="color: var(--danger);" data-i18n="card_seedbox">УПРАВЛЕНИЕ ВСЕМ СИДБОКСОМ</div>
                <p class="muted-text mb-10" data-i18n="seedbox_desc">Остановить или запустить все раздачи в клиенте:</p>
                <div class="col-gap">
                    <button class="btn btn-danger w-full center-btn" onclick="globalTorrentAction('stop')" data-i18n="btn_pause_all">⏸️ ОСТАНОВИТЬ ВСЕ</button>
                    <button class="btn w-full center-btn" onclick="globalTorrentAction('start')" data-i18n="btn_resume_all">▶️ ВОЗОБНОВИТЬ ВСЕ</button>
                </div>
            </div>
        </div>
    </div>

    <div id="tab-merger" class="tab-content col-center">
        <div id="smart-match-card" class="card mb-12">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">✨ НАЙДЕНЫ КАНДИДАТЫ НА ОБЪЕДИНЕНИЕ (SMART MATCH)</div>
                <button class="btn btn-secondary btn-xs" onclick="loadSmartMatchCandidates()">🔎 Обновить подбор</button>
            </div>
            <div id="smart-match-list" class="col-gap" style="max-height:160px; overflow-y:auto; font-size:12px;"><span class="muted-text">Поиск похожих раздач...</span></div>
        </div>
        <div class="card">
            <div class="card-title" data-i18n="card_merger">🔄 ПОДМЕНЩИК РАЗДАЧ (.FASTRESUME)</div>
            <p class="muted-text mb-10" data-i18n="merger_desc">qBittorrent выгружается перед подменой и перезапускается автоматически — бенкод не пострадает.</p>
            <div class="form-group"><label data-i18n="lbl_old_tor">1. Исходная раздача (старая):</label><select id="merger-old" class="form-control" onchange="onMergerSelectionChange()"></select></div>
            <div class="form-group"><label data-i18n="lbl_new_tor">2. Целевая раздача (приёмник):</label><select id="merger-new" class="form-control" onchange="onMergerSelectionChange()"></select></div>
            <div class="form-group"><label>3. Режим переноса статистики:</label><select id="merger-mode" class="form-control" onchange="updateMergerCalcPreview()"><option value="add" selected>➕ Сложить (рекомендуется, если на цели уже есть отдача)</option><option value="replace">🔄 Заменить (переписать статистику цели начисто)</option></select></div>
            <div id="merger-calc-preview" class="card mb-8" style="background:var(--bg-input); padding:8px 12px; border-radius:6px; border:1px solid var(--border);"><div class="row-between"><span class="lbl-xs">Итоговый расчёт отдачи:</span><b id="merger-calc-txt" class="accent-txt">—</b></div></div>
            <div id="merger-dup-warn" class="lbl-xs hidden mb-8" style="color:var(--warning); background:rgba(243,156,18,0.12); padding:6px 10px; border-radius:6px; border:1px solid rgba(243,156,18,0.3);">⚠️ Внимание: эти раздачи уже объединялись ранее!</div>
            <div class="form-group"><label data-i18n="lbl_del_mode">4. Исходная раздача после переноса:</label><select id="merger-delete-mode" class="form-control" onchange="onMergerDeleteModeChange()"><option value="none" data-i18n="del_mode_none">Не удалять (оставить всё)</option><option value="safe" data-i18n="del_mode_safe">Удалить всё (безопасно: с проверкой путей)</option><option value="force" data-i18n="del_mode_force">Удалить всё (принудительно: файлы с диска)</option></select></div>
            <div id="merger-force-warn" class="lbl-xs hidden" style="color: var(--danger); margin-bottom: 8px;" data-i18n="del_force_warn">⚠️ ОПАСНО: принудительный режим удалит файлы с диска, даже если пути исходника и получателя совпадают!</div>
            <div class="grid-2 mt-10"><button id="btn-merger-diff" class="btn btn-secondary w-full center-btn" onclick="openTorrentDiffModal()">🔍 Сравнить файлы раздач</button><button class="btn w-full center-btn" onclick="runMerger()" data-i18n="btn_merge">🚀 ПЕРЕНЕСТИ СТАТИСТИКУ</button></div>
        </div>
        <div class="card mt-12"><div class="card-title" data-i18n="card_op_log">ЛОГ ОПЕРАЦИИ</div><div id="merger-log" class="terminal" data-i18n="ready">Готов к работе...</div></div>
    </div>

    <div id="tab-summary" class="tab-content col-wide">
        <div class="grid-cards mb-12">
            <div class="card"><div class="lbl-sm" data-i18n="sum_count">Раздач:</div><div id="sum-count" class="val-lg">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_size">Общий объем:</div><div id="sum-size" class="val-lg">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_uploaded">Всего отдано:</div><div id="sum-uploaded" class="val-lg accent-txt">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_1h">Сумма за 1 час:</div><div id="sum-global-hour" class="val-md purple-txt">-</div><div id="sum-global-hour-speed" class="lbl-xs purple-txt">-</div><div id="sum-global-hour-note" class="lbl-xs muted-text"></div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_day">Объем в день:</div><div id="sum-global-day" class="val-md orange-txt">-</div><div id="sum-global-day-speed" class="lbl-xs orange-txt">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_ratio_h">Ratio/ч (всего / 24ч):</div><div id="sum-ratio-h" class="val-sm blue-txt">-</div></div>
        </div>
        <div id="summary-equivalents-bar" class="card mb-12 hidden" style="padding:8px 12px; font-size:12px;"></div>
        <div class="card row-wrap mb-12">
            <div class="grow-1"><label class="lbl-sm" data-i18n="lbl_search">Поиск:</label><input type="text" id="sum-filter-search" class="form-control" placeholder="Фильтр..." data-i18n-ph="filter_ph" oninput="applySummaryFilters()"></div>
            <div style="width:110px"><label class="lbl-sm" data-i18n="lbl_min_ratio">Мин. Ratio:</label><input type="number" step="0.5" id="sum-filter-ratio" class="form-control" oninput="applySummaryFilters()"></div>
            <div style="width:130px"><label class="lbl-sm" data-i18n="lbl_min_up">Мин. отдано (ГБ):</label><input type="number" id="sum-filter-uploaded" class="form-control" oninput="applySummaryFilters()"></div>
            <div class="row-gap" style="align-self:flex-end; flex-wrap:wrap;">
                <button id="btn-live-filter" class="btn btn-secondary" onclick="toggleSummaryLiveFilter()">📡 Прямой эфир</button>
                <button id="btn-last-seed-filter" class="btn btn-secondary" onclick="toggleSummaryLastSeedFilter()">🛡️ Последний сид</button>
                <button class="btn btn-secondary" onclick="sortSummary('health_score')">💎 По ценности</button>
                <button class="btn btn-secondary" onclick="loadSummary(true)" data-i18n="btn_refresh">🔄 Обновить</button>
                <button id="btn-toggle-mobile-cards" class="btn btn-secondary" onclick="toggleMobileCardsMode()">📋 Таблица</button>
                <div style="position:relative;"><button class="btn btn-secondary" onclick="toggleSummaryColsMenu()">🧱 Столбцы</button><div id="summary-cols-menu" class="card hidden" style="position:absolute; right:0; top:34px; z-index:50; min-width:160px;"></div></div>
                <button class="btn btn-secondary" onclick="resetSummaryFilters()" data-i18n="btn_reset">Сброс</button>
                <button class="btn" onclick="exportFilteredSummaryCSV()" data-i18n="btn_export_csv">📥 Экспорт выборки</button>
            </div>
        </div>
        <div id="summary-table-wrap" class="card flex-scroll"><table id="summary-table"><thead id="summary-thead"><tr id="summary-thead-row"></tr></thead><tbody id="summary-tbody"></tbody></table></div>
    </div>

    {% include 'partials/tab_analytics.html' %}
    {% include 'partials/tab_automation.html' %}
    {% include 'partials/tab_tools.html' %}
</main>

<footer class="app-footer">
    <a href="{{ releases_url }}" target="_blank" class="version-pill" title="Открыть релизы на GitHub">⚡ tbr PRO v{{ app_version }}</a>
    <a href="/kiosk" target="_blank" class="btn btn-secondary btn-xs">🖥️ Режим Киоск</a>
    <span id="autopilot-freeze-badge" class="badge badge-stall hidden">❄️ Автопилот заморожен</span>
    <button class="btn btn-secondary btn-xs admin-only" onclick="openUpdateModal(true)">🔄 Ченджлог и обновление</button>
</footer>

{% include 'partials/modals.html' %}

<div id="dry-run-modal" class="modal-backdrop"><div class="modal" style="max-width:740px; max-height:85vh; display:flex; flex-direction:column;">
    <div class="row-between mb-8"><div class="card-title" style="margin:0;">🧪 ПЕСОЧНИЦА АВТОПИЛОТА (DRY-RUN)</div><button class="btn btn-secondary btn-xs" onclick="document.getElementById('dry-run-modal').style.display='none'">✕</button></div>
    <div id="dry-run-summary" class="lbl-xs muted-text mb-8">—</div>
    <div class="scroll-box" style="flex:1; max-height:55vh; border:1px solid var(--border); border-radius:6px;">
        <table><thead><tr><th>Раздача / Правило</th><th>Ratio</th><th>Отдано</th><th>Планируемые действия</th></tr></thead><tbody id="dry-run-tbody"></tbody></table>
    </div>
</div></div>

<div id="qb-diff-modal" class="modal-backdrop"><div class="modal" style="max-width:780px; max-height:85vh; display:flex; flex-direction:column;">
    <div class="row-between mb-8"><div class="card-title" style="margin:0;">🔍 DIFF КОНФИГОВ qBITTORRENT</div><button class="btn btn-secondary btn-xs" onclick="document.getElementById('qb-diff-modal').style.display='none'">✕</button></div>
    <div class="row-wrap mb-8" style="gap:6px;">
        <select id="qb-diff-a" class="form-control grow-1" onchange="runQbConfigDiff()"></select>
        <select id="qb-diff-b" class="form-control grow-1" onchange="runQbConfigDiff()"></select>
        <select id="qb-diff-file" class="form-control" style="width:160px;" onchange="runQbConfigDiff()"><option>qBittorrent.ini</option><option>qBittorrent.conf</option><option>categories.json</option><option>watched_folders.json</option></select>
    </div>
    <pre id="qb-diff-out" class="terminal" style="height:320px; color:var(--text);">—</pre>
</div></div>

<div id="onboarding-modal" class="modal-backdrop"><div class="modal" style="max-width:480px;">
    <div class="card-title">🚀 МАСТЕР ПЕРВОГО ЗАПУСКА tbr PRO</div>
    <div id="onb-step-1"><p class="muted-text mb-10">Шаг 1/4: Автопоиск qBittorrent и окружения</p><div id="onb-probe-status" class="card mb-10" style="background:var(--bg-input); font-size:12px;">Проверка...</div><div class="row-between"><button class="btn btn-secondary" onclick="finishOnboarding(true)">Пропустить</button><button class="btn" onclick="_setOnbStep(2)">Далее →</button></div></div>
    <div id="onb-step-2" class="hidden"><p class="muted-text mb-10">Шаг 2/4: Подключение к WebUI qBittorrent</p><div class="grid-2 mb-8"><input id="onb-qb-ip" class="form-control" placeholder="IP"><input id="onb-qb-port" class="form-control" placeholder="Порт"></div><div class="grid-2 mb-10"><input id="onb-qb-user" class="form-control" placeholder="Логин (admin)"><input id="onb-qb-pass" type="password" class="form-control" placeholder="Пароль"></div><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(1)">← Назад</button><button class="btn" onclick="_setOnbStep(3)">Далее →</button></div></div>
    <div id="onb-step-3" class="hidden"><p class="muted-text mb-10">Шаг 3/4: Диски и потолок канала</p><div class="form-group"><label>Основной диск:</label><select id="onb-disk" class="form-control"></select></div><div class="form-group"><label>Потолок канала (Мбит/с):</label><input id="onb-mbps" type="number" class="form-control" value="1000"></div><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(2)">← Назад</button><button class="btn" onclick="_setOnbStep(4)">Далее →</button></div></div>
    <div id="onb-step-4" class="hidden"><p class="muted-text mb-12">Шаг 4/4: Всё готово к взлёту! Нажмите «Завершить», чтобы сохранить параметры и начать работу.</p><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(3)">← Назад</button><button class="btn" onclick="finishOnboarding(false)">✅ Завершить</button></div></div>
</div></div>

<script src="/static/common.js?v={{ v }}"></script>
<script src="/static/i18n_ru.js?v={{ v }}"></script>
<script src="/static/i18n_en.js?v={{ v }}"></script>
<script src="/static/i18n.js?v={{ v }}"></script>
<script src="/static/settings.js?v={{ v }}"></script>
<script src="/static/profiles.js?v={{ v }}"></script>
<script src="/static/customizer.js?v={{ v }}"></script>
<script src="/static/torrents_merger.js?v={{ v }}"></script>
<script src="/static/torrents.js?v={{ v }}"></script>
<script src="/static/summary.js?v={{ v }}"></script>
<script src="/static/analytics_logs.js?v={{ v }}"></script>
<script src="/static/analytics_insights.js?v={{ v }}"></script>
<script src="/static/smart_calc.js?v={{ v }}"></script>
<script src="/static/analytics_charts_render.js?v={{ v }}"></script>
<script src="/static/analytics.js?v={{ v }}"></script>
<script src="/static/tuner_ui.js?v={{ v }}"></script>
<script src="/static/tuner_rules_ui.js?v={{ v }}"></script>
<script src="/static/automation.js?v={{ v }}"></script>
<script src="/static/system_tools.js?v={{ v }}"></script>
<script src="/static/merger_tools.js?v={{ v }}"></script>
<script src="/static/timers_ui.js?v={{ v }}"></script>
<script src="/static/palette_targets.js?v={{ v }}"></script>
<script src="/static/social_ui.js?v={{ v }}"></script>
<script src="/static/safety_ui.js?v={{ v }}"></script>
<script src="/static/hygiene_ui.js?v={{ v }}"></script>
<script src="/static/rainmeter_ui.js?v={{ v }}"></script>
<script src="/static/phase3_ui.js?v={{ v }}"></script>
<script src="/static/phase4_ui.js?v={{ v }}"></script>
<script src="/static/hardcore_ui.js?v={{ v }}"></script>
<script src="/static/win_cache_ui.js?v={{ v }}"></script>
<script src="/static/turbo_recheck_ui.js?v={{ v }}"></script>
</body>
</html>
```

#### `web/static/turbo_recheck_ui.js`
```javascript
// web/static/turbo_recheck_ui.js
async function loadTurboRecheckStatus() {
    try {
        const res = await api('/api/turbo_recheck/status');
        if (!res.ok) return;
        const d = await res.json();

        const badge = document.getElementById('turbo-recheck-status-badge');
        const hBadge = document.getElementById('turbo-recheck-header-badge');
        const rBtn = document.getElementById('btn-turbo-emergency-restore');

        if (document.activeElement?.closest('#tab-automation') === null) {
            const chk = document.getElementById('turbo-recheck-en');
            if (chk) chk.checked = Boolean(d.enabled);
            const sc = document.getElementById('turbo-recheck-scope');
            if (sc) sc.value = d.scope_mode || 'ALL';
            const cd = document.getElementById('turbo-recheck-cooldown');
            if (cd) cd.value = d.cooldown_sec ?? 10;
        }

        if (d.is_active) {
            const driveTxt = d.target_drive ? ` на ${d.target_drive}` : '';
            const txt = `⚡ Активен (пауза: ${d.paused_count}${driveTxt})`;
            if (badge) { badge.className = 'badge badge-stall'; badge.textContent = txt; }
            if (hBadge) { hBadge.textContent = txt; hBadge.classList.remove('hidden'); }
            if (rBtn) rBtn.classList.remove('hidden');
        } else {
            if (badge) {
                badge.className = d.enabled ? 'badge badge-up' : 'badge badge-pause';
                badge.textContent = d.enabled ? 'Готов к перехвату' : 'Выключен';
            }
            if (hBadge) hBadge.classList.add('hidden');
            if (rBtn) rBtn.classList.add('hidden');
        }
    } catch (e) {
        console.error('[TurboRecheck] loadStatus:', e);
    }
}

async function saveTurboRecheckSettings() {
    try {
        const payload = {
            enabled: document.getElementById('turbo-recheck-en')?.checked || false,
            scope_mode: document.getElementById('turbo-recheck-scope')?.value || 'ALL',
            cooldown_sec: parseInt(document.getElementById('turbo-recheck-cooldown')?.value) || 10
        };
        const res = await api('/api/turbo_recheck/settings', 'POST', payload);
        const d = await res.json();
        if (!res.ok || !d.success) return alert(d.error || 'Ошибка сохранения');
        loadTurboRecheckStatus();
    } catch (e) {
        console.error('[TurboRecheck] saveSettings:', e);
    }
}

async function emergencyRestoreTurboRecheck() {
    if (!confirm('Принудительно вернуть в работу все раздачи из слепка Турбо-Речека прямо сейчас?')) return;
    try {
        const res = await api('/api/turbo_recheck/emergency_restore', 'POST');
        const d = await res.json();
        alert(d.message || (d.success ? 'Готово' : 'Ошибка'));
        loadTurboRecheckStatus();
        if (typeof loadTorrents === 'function') loadTorrents(true);
    } catch (e) {
        console.error('[TurboRecheck] emergencyRestore:', e);
    }
}

setInterval(() => {
    if (!document.hidden) loadTurboRecheckStatus();
}, 4000);
```

#### `web/static/automation.js`
```javascript
<<<<<<< SEARCH
        if (typeof loadDndDigestAndTagging === 'function') loadDndDigestAndTagging();
        if (typeof loadTunerTab === 'function') loadTunerTab();
        if (typeof loadWinCacheStatus === 'function') loadWinCacheStatus();
    } catch (e) { console.error('[Automation] loadAutomation:', e); }
}
=======
        if (typeof loadDndDigestAndTagging === 'function') loadDndDigestAndTagging();
        if (typeof loadTunerTab === 'function') loadTunerTab();
        if (typeof loadWinCacheStatus === 'function') loadWinCacheStatus();
        if (typeof loadTurboRecheckStatus === 'function') loadTurboRecheckStatus();
    } catch (e) { console.error('[Automation] loadAutomation:', e); }
}
>>>>>>> REPLACE
```

#### `tests_smoke.py`
```python
<<<<<<< SEARCH
    tests = [
        ("apply_patch --self-test", test_patcher),
        ("desktop_snapshot + log10 + format=ini", test_desktop_snapshot_and_kv),
        ("rainmeter_gen (1-col & 2-col INI)", test_rainmeter_ini_generation),
        ("win_cache cross-platform safety", test_win_cache_safety),
        ("Flask API & RBAC (401/403/200)", test_flask_endpoints),
    ]
=======
def test_turbo_recheck_logic():
    from core.turbo_recheck import turbo_recheck_ctrl, CHECKING_STATES, ACTIVE_STATES
    st = turbo_recheck_ctrl.get_state()
    assert isinstance(st, dict) and 'is_active' in st and 'cooldown_sec' in st
    assert 'checkingup' in CHECKING_STATES and 'uploading' in ACTIVE_STATES
    turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15)
    st2 = turbo_recheck_ctrl.get_state()
    assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15
    turbo_recheck_ctrl.save_settings(enabled=0, scope_mode='ALL', cooldown_sec=10)


def main():
    tests = [
        ("apply_patch --self-test", test_patcher),
        ("desktop_snapshot + log10 + format=ini", test_desktop_snapshot_and_kv),
        ("rainmeter_gen (1-col & 2-col INI)", test_rainmeter_ini_generation),
        ("win_cache cross-platform safety", test_win_cache_safety),
        ("turbo_recheck controller & state", test_turbo_recheck_logic),
        ("Flask API & RBAC (401/403/200)", test_flask_endpoints),
    ]
>>>>>>> REPLACE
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
    "core/win_cache_api.py", "core/win_cache_ctrl.py", "core/turbo_recheck.py",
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
    "web/routes/turbo_recheck_bp.py",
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
    "web/static/turbo_recheck_ui.js",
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

Копируй весь этот ответ в буфер, в **Patcher Studio** (`python apply_patch.py --gui`) жми **«🚀 ПРИМЕНИТЬ ПАТЧ»**, затем там же жми **«✅ Прогнать v + тесты»**.  
Перезапускай `tbr PRO`, жми `Ctrl+F5` в браузере и проверяй вкладку **«🤖 Автопилот»** — там появился блок **«⚡ МОНОПОЛЬНЫЙ ТУРБО-РЕЧЕК»**! 🚀