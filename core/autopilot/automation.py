# core/autopilot/automation.py
import time
import threading
from utils.config import cfg
from utils.helpers import format_file_size, write_log, write_error_log
from core.qb.qb_api import (
    detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info,
    send_qb_command, add_torrent_tags, remove_torrent_tags
)
from core.qb.torrent_parser import get_all_torrents
from core.autopilot.notifiers import notify_all, notify_all_checked, test_notifications
from core.autopilot.system_alerts import system_alerts
from core.ops.app_state_db import app_state_db
from core.autopilot.keep_awake import keep_awake
from core.autopilot.reliability import run_auto_recheck, run_watchdog
from core.qb.disaster_recovery import maybe_run_weekly_manifest
from core.autopilot.smart_timers import tick_snooze, tick_expirations
from core.autopilot.smart_tagging import run_smart_tagging
from core.autopilot.dnd_digest import flush_dnd_if_ready, maybe_send_digest
from core.ops.torrent_targets import evaluate_targets
from core.analytics.achievements import evaluate_achievements
from core.autopilot.autopilot_extras import tick_autopilot_extras
from core.ops.hdd_smart_queue import tick_recheck_queue
from core.ops.lineage_notes_events import record_torrent_event
from core.autopilot.automation_db import AutomationDB
from core.autopilot.automation_eval import (  # noqa: F401
    VALID_TIME_MODES, VALID_SPEED_OPS, format_duration_ru,
    parse_reset_rule_ids, cleanup_deleted_rule_refs,
    evaluate_rule_condition, evaluate_rule_match
)


class AutomationEngine:
    def __init__(self):
        self.db = AutomationDB()
        self.db_file = self.db.db_file
        self._lock = self.db._lock
        self._cycle_lock = threading.RLock()
        self._running = False
        self._thread = None

    def _get_conn(self):
        return self.db._get_conn()

    def get_rules(self):
        return self.db.get_rules()

    def add_rule(self, *args, **kwargs):
        return self.db.add_rule(*args, **kwargs)

    def update_rule(self, *args, **kwargs):
        return self.db.update_rule(*args, **kwargs)

    def toggle_rule(self, rule_id):
        return self.db.toggle_rule(rule_id)

    def delete_rule(self, rule_id):
        return self.db.delete_rule(rule_id)

    def _get_event_state(self, rule_id, t_hash):
        return self.db.get_event_state(rule_id, t_hash)

    def _save_event_state(self, rule_id, t_hash, already_notified, last_notified_ts, is_active_state):
        return self.db.save_event_state(rule_id, t_hash, already_notified, last_notified_ts, is_active_state)

    def _reset_targets_for_hash(self, target_rule_ids, t_hash):
        return self.db.reset_targets_for_hash(target_rule_ids, t_hash)

    def dry_run(self, rule_id=None):
        ip, port = detect_qbittorrent_port(cfg.config)
        if not check_qb_api_alive(ip, port):
            return {'success': False, 'error': 'qBittorrent недоступен', 'matches': []}
        live = get_live_torrent_info(ip, port)
        all_rules = self.get_rules()
        names_map = {r['id']: r['name'] for r in all_rules}
        rules = [r for r in all_rules if r['id'] == int(rule_id)] if rule_id is not None else [r for r in all_rules if r.get('enabled')]
        now_ts, matches = time.time(), []
        for r in rules:
            for t_hash, info in live.items():
                m = evaluate_rule_match(self, r, t_hash, info, now_ts, ignore_history=True, rule_names_map=names_map)
                if m:
                    matches.append(m)
        return {'success': True, 'matches': matches, 'rules_checked': len(rules), 'torrents_scanned': len(live)}

    def test_notifications(self):
        return test_notifications()

    def run_system_tick(self):
        with self._cycle_lock:
            ip, port = detect_qbittorrent_port(cfg.config)
            qb_up = check_qb_api_alive(ip, port) if port else False
            live = get_live_torrent_info(ip, port) if qb_up else {}
            keep_awake.evaluate(live)
            system_alerts.check(qb_up, live=live)
            run_watchdog(qb_up)
            maybe_run_weekly_manifest()
            tick_snooze()
            flush_dnd_if_ready(notify_all)
            maybe_send_digest(notify_all)
            evaluate_achievements(force=False)
            if qb_up:
                try:
                    from core.qb.network_tools import check_network_interface_guard
                    check_network_interface_guard()
                except Exception:
                    pass
                evaluate_targets(live)
                tick_autopilot_extras(ip, port, live)
                tick_recheck_queue(ip, port, live)
            if qb_up and time.time() >= cfg.getint('Autopilot_Frozen_Until', 0):
                run_auto_recheck(ip, port, live)
                tick_expirations(ip, port, live)
                run_smart_tagging(ip, port, live, get_all_torrents(use_cache=True))
            return ip, port, live

    def run_cycle(self):
        with self._cycle_lock:
            ip, port, live = self.run_system_tick()
            if not live or time.time() < cfg.getint('Autopilot_Frozen_Until', 0):
                return 0
            now_ts = time.time()
            return self._run_rules_cycle(ip, port, live, now_ts)

    def _run_rules_cycle(self, ip, port, live, now_ts):
        rules = [r for r in self.get_rules() if r.get('enabled')]
        if not rules:
            return 0
        triggered_count = 0
        for r in rules:
            auto_reset = bool(r.get('auto_reset_on_exit', True))
            min_cd = max(0, int(r.get('min_notify_cooldown_sec', 300) or 0))
            reset_ids = parse_reset_rule_ids(r.get('reset_notified_rule_ids'), self_rule_id=r['id'])

            for t_hash, info in live.items():
                st = self._get_event_state(r['id'], t_hash)
                m = evaluate_rule_condition(r, t_hash, info, now_ts)
                if not m:
                    if st and (st.get('is_active_state') or (auto_reset and st.get('already_notified'))):
                        new_notified = 0 if auto_reset else int(st.get('already_notified') or 0)
                        self._save_event_state(r['id'], t_hash, new_notified, st.get('last_notified_ts', 0), False)
                    continue

                was_active = bool(st and st.get('is_active_state'))
                already_notified = bool(st and st.get('already_notified'))
                last_ts = float(st.get('last_notified_ts') or 0) if st else 0.0

                if not was_active:
                    actions_done = []
                    cur_state = str(info.get('state', '')).lower()
                    already_paused = cur_state in ('pausedup', 'pauseddl', 'stoppedup', 'stoppeddl')
                    if m['want_pause'] and not already_paused and send_qb_command(ip, port, 'stop', t_hash):
                        actions_done.append("⏸️ Поставлено на паузу")
                    if m['add_tag'] and add_torrent_tags(ip, port, t_hash, m['add_tag']):
                        actions_done.append(f"🏷️ +Тег: {m['add_tag']}")
                    if m['rem_tag'] and remove_torrent_tags(ip, port, t_hash, m['rem_tag']):
                        actions_done.append(f"✂️ -Тег: {m['rem_tag']}")
                    self._reset_targets_for_hash(reset_ids, t_hash)
                    triggered_count += 1
                    time_lbl = "Сид" if m['time_mode'] == 'seeding_time' else "Актив"
                    write_log('automation', f"Правило '{r['name']}' -> '{m['name']}' (Ratio: {m['ratio']:.2f}, {time_lbl}: {m['dur_fmt']})")
                    app_state_db.add_audit_event('automation', f"Правило: {r['name']}", m['name'])
                    record_torrent_event(t_hash, 'autopilot', f"Правило '{r['name']}': {', '.join(actions_done) or 'сработало'}")
                else:
                    actions_done = []

                new_notified = already_notified
                new_last_ts = last_ts
                if r.get('notify') and (not already_notified) and ((now_ts - last_ts) >= min_cd):
                    time_lbl = "Сид" if m['time_mode'] == 'seeding_time' else "Актив"
                    stat_line = f"Отдано: {m['uploaded_fmt']} | Ratio: {m['ratio']:.2f}x | {time_lbl}: {m['dur_fmt']}"
                    if m['v_avg'] is not None:
                        stat_line += f" | Ср. скор.: {format_file_size(m['v_avg'])}/s"
                    res_n = notify_all_checked(
                        f"🤖 Сработало правило: {r['name']}",
                        [f"Раздача: {m['name']}", stat_line] + (["Действия: " + ", ".join(actions_done)] if actions_done else [])
                    )
                    if res_n['ok'] or res_n['dnd_deferred']:
                        new_notified = True
                        new_last_ts = now_ts

                self._save_event_state(r['id'], t_hash, new_notified, new_last_ts, True)
        return triggered_count

    def start(self):
        if self._running:
            return
        self._running = True

        def loop():
            time.sleep(8)
            last_auto_ts = 0.0
            while self._running:
                now = time.time()
                try:
                    auto_due = cfg.getboolean('Auto_Enabled', False) and (now - last_auto_ts) >= max(1, cfg.getint('Auto_Interval_Min', 5)) * 60
                    if auto_due:
                        self.run_cycle()
                        last_auto_ts = time.time()
                    else:
                        self.run_system_tick()
                except Exception as e:
                    write_error_log("AutomationEngine loop", e)
                for _ in range(30):
                    if not self._running:
                        return
                    time.sleep(1)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()


automation_engine = AutomationEngine()
