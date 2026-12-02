Понял тебя — в новом чате сниму лимит на пачки (раз `apply_patch.py` сам всё раскладывает), оставляем только жёсткое правило `< 300` строк на файл!

### План (финальная пачка — `/api/widget/desktop?format=kv`, все 4 графика в UI + `v`)
1. `web/routes/rainmeter_bp.py` — отдаём плоский `ключ=значение` по `?format=kv` (и JSON для UI), принудительно чистим `0.0.0.0` / `*` → `127.0.0.1` в URL скина.
2. `core/tuner_engine.py` — прокидываем выбранный режим группировки Топ-5 (`torrents` / `trackers` / `tags`) в `update_desktop_snapshot()`.
3. `web/templates/partials/tab_rainmeter.html` — добавляем контролы для всех 4 графиков (высота и цвет 24ч баров, режим Топ-5 по раздачам/трекерам/тегам, цвет баров Топ-5).
4. `web/static/rainmeter_ui.js` — живой рендер всех 4 графиков прямо в превью поверх обоев.
5. `v` — регистрируем `core/rainmeter_templates.py` в `REQUIRED_FILES`.

---

#### `web/routes/rainmeter_bp.py`
```python
# web/routes/rainmeter_bp.py
import os
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from core.desktop_snapshot import get_desktop_snapshot, format_desktop_kv
from core.profiles_db import profiles_db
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
    """Возвращает read-only API-токен уровня viewer (при отсутствии создаёт профиль Rainmeter Viewer)."""
    profs = profiles_db.list_profiles()
    viewer = next((p for p in profs if p.get('role') == 'viewer' and p.get('api_token')), None)
    if viewer:
        return viewer['api_token'], viewer.get('name', 'Viewer')
    pid, _, api_tok, _ = profiles_db.create_profile('Rainmeter Viewer', 'viewer', login='rainmeter_viewer')
    if pid and api_tok:
        return api_tok, 'Rainmeter Viewer'
    return '', ''


def _resolve_server_url(cfg_obj):
    u = str(cfg_obj.get('server_url') or '').strip().rstrip('/')
    if not u.startswith(('http://', 'https://')):
        u = request.host_url.rstrip('/')
    return u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    """Лёгкий эндпоинт для Rainmeter (format=kv) и превью (JSON): читает строго из RAM."""
    snap = get_desktop_snapshot()
    if request.args.get('format', 'json').lower() == 'kv':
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
        'viewer_profile_name': viewer_name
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
    ok, msg = install_rainmeter_local(rm_cfg, _resolve_server_url(rm_cfg), token)
    if ok:
        app_state_db.add_audit_event('system', 'Установка Rainmeter скина', msg, actor='admin')
    return jsonify({'success': ok, 'message': msg, 'env': check_rainmeter_env()}), (200 if ok else 400)


@rainmeter_bp.route('/api/rainmeter/download_rmskin')
def api_rainmeter_download_rmskin():
    if _not_admin():
        return "Только для Admin", 403
    rm_cfg = get_saved_rm_config()
    token, _ = _get_safe_viewer_token()
    raw_bytes, fname = build_rmskin_bytes(rm_cfg, _resolve_server_url(rm_cfg), token)
    return Response(
        raw_bytes,
        mimetype='application/octet-stream',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}"}
    )
```

---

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
from core.tuner_telemetry import telemetry_collector
from core.tuner_switcher import auto_switch_engine
from core.desktop_snapshot import update_desktop_snapshot


def _pct_to_bps(pct, max_chan_bps):
    p = max(0, int(pct or 0))
    if p <= 0 or p >= 100:
        return 0
    return max(1024, int(max_chan_bps * (p / 100.0)))


def _compute_derived_limits(max_up, prof, max_chan_bps, squeezed=False, act_up_val=None, baseline=None):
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
        up_lim = _pct_to_bps(prof.get('squeeze_up_pct', 40), max_chan_bps)
        dl_lim = _pct_to_bps(prof.get('squeeze_dl_pct', 40), max_chan_bps)
    else:
        up_lim = _pct_to_bps(prof.get('up_limit_pct', 0), max_chan_bps)
        dl_lim = _pct_to_bps(prof.get('dl_limit_pct', 0), max_chan_bps)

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


def _evaluate_guards(prof, tel):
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
        return {
            'state': get_tuner_state(),
            'telemetry': dict(self._last_telemetry),
            'switch_reason': self._last_switch_reason
        }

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
            upd['mode'] = new_mode
            upd['current_limits_json'] = '{}'
            upd['last_reason'] = f"Профиль «{p_obj['icon']} {p_obj['name']}»"
            update_tuner_state(**upd)
            self._warn_streak = 0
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
            top_grp = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('top_group_by', 'torrents')
        except Exception:
            top_grp = 'torrents'
        update_desktop_snapshot(live, tr, tel, st, profiles, qb_up, port, top_group_by=top_grp)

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
            init_lim = _compute_derived_limits(prof.get('max_uploads_start', 25), prof, tel['max_channel_bps'], baseline=base)
            self._apply_if_changed(ip, port, {}, init_lim, p_label, 'start', f"Включён профиль «{p_label}»")
            return

        now = time.time()
        poll_sec = max(2, min(30, int(st.get('poll_interval_sec') or 3)))
        req_streak = 3 if poll_sec <= 4 else 2
        warn_list, is_crit, all_green = _evaluate_guards(prof, tel)
        self._warn_streak = (self._warn_streak + 1) if warn_list else 0

        if self._warn_streak >= req_streak and (now - self._last_step_down_ts) >= 18.0:
            self._last_step_down_ts = now
            old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
            step_d = max(5, int(round(old_mu * 0.2)))
            new_mu = max(int(prof.get('max_uploads_min', 4)), old_mu - step_d)
            act_up = cur_limits.get('max_active_uploads')
            if is_crit and prof.get('active_uploads_mode') == 'range' and act_up is not None:
                act_up = max(int(prof.get('active_uploads_min', 3)), int(act_up) - 2)
            new_lim = _compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=True, act_up_val=act_up, baseline=base)
            cd = max(20, int(prof.get('cooldown_sec', 150)))
            update_tuner_state(cooldown_until=now + cd)
            self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_down', f"Защита: {', '.join(warn_list)}")
            return

        if (now - self._last_step_up_ts) >= 90.0 and now >= float(st.get('cooldown_until') or 0):
            if all_green and tel['channel_pct'] < float(prof.get('channel_target_min', 80)) and tel['slots_fill_pct'] >= 75.0:
                self._last_step_up_ts = now
                old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
                step_u = max(1, int(prof.get('step_up_size', 4)))
                new_mu = min(int(prof.get('max_uploads_max', 150)), old_mu + step_u)
                act_up = cur_limits.get('max_active_uploads')
                if prof.get('active_uploads_mode') == 'range' and act_up is not None:
                    act_up = min(int(prof.get('active_uploads_max', 15)), int(act_up) + 1)
                new_lim = _compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=False, act_up_val=act_up, baseline=base)
                self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_up', f"Разгон (канал {tel['channel_pct']}%, пиры {tel['slots_fill_pct']}%)")

    def start(self):
        if self._running:
            return
        self._running = True

        def loop():
            time.sleep(3)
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

#### `web/templates/partials/tab_rainmeter.html`
```html
<!-- Конструктор десктопного виджета Rainmeter (4 графика) -->
<div class="card admin-only" id="rainmeter-card" style="grid-column: 1 / -1;">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🖥️ ВИДЖЕТ ДЛЯ РАБОЧЕГО СТОЛА (RAINMETER)</div>
            <span id="rm-env-badge" class="badge badge-pause">Проверка...</span>
            <span id="rm-viewer-badge" class="badge badge-dl" title="В конфиг вшивается только read-only токен Viewer">🔒 Токен: Viewer</span>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <button class="btn btn-secondary btn-xs" onclick="prepareRainmeterParts()">🔎 Проверить и скачать недостающие части</button>
            <button id="rm-btn-launch-inst" class="btn btn-xs hidden" onclick="launchRainmeterExe()">🚀 Запустить установщик</button>
            <button id="rm-btn-install" class="btn btn-xs" onclick="installRainmeterLocal()">⚡ Установить в Rainmeter</button>
            <button class="btn btn-secondary btn-xs" onclick="downloadRmskinPkg()">📦 Скачать .rmskin</button>
        </div>
    </div>

    <div id="rm-env-status-box" class="card mb-10" style="background:var(--bg-input); padding:8px 12px; font-size:12px;">
        Проверка окружения Rainmeter...
    </div>

    <div class="tuner-columns-grid">
        <!-- Левая колонка: Настройки 4 графиков и оформления -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">⚙️ МАКЕТ И 4 ГРАФИКА</span>
                <button class="btn btn-xs" onclick="saveRainmeterCfg()">💾 Сохранить</button>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Макет размера</span>
                    <select id="rm-layout" class="form-control" onchange="onRmLayoutPresetChange()">
                        <option value="compact">Компактный (скорость + диск)</option>
                        <option value="standard">Стандартный (+ канал, qB, тюнер)</option>
                        <option value="radar">Расширенный (все 4 графика)</option>
                    </select>
                </div>
                <div class="tuner-field">
                    <span class="lbl-micro">Единицы скорости</span>
                    <select id="rm-speed-unit" class="form-control" onchange="onRmCfgChange()">
                        <option value="mbs">МБ/с (MiB/s)</option>
                        <option value="mbps">Мбит/с (Mbit/s)</option>
                    </select>
                </div>
            </div>

            <div class="row-wrap mb-8" style="gap:10px;">
                <label class="lbl-xs pointer"><input id="rm-show-speed" type="checkbox" checked onchange="onRmCfgChange()"> Цифры Up/DL</label>
                <label class="lbl-xs pointer"><input id="rm-show-qb" type="checkbox" checked onchange="onRmCfgChange()"> Статус qB</label>
                <label class="lbl-xs pointer"><input id="rm-show-tuner" type="checkbox" checked onchange="onRmCfgChange()"> Авто-тюнер</label>
            </div>

            <div class="tuner-box mb-8" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="row-between mb-6" style="gap:8px;">
                    <label class="lbl-xs pointer"><input id="rm-show-graph" type="checkbox" checked onchange="onRmCfgChange()"> <b>1. Живая скорость (Up + DL)</b></label>
                    <label class="lbl-xs pointer"><input id="rm-graph-grid" type="checkbox" checked onchange="onRmCfgChange()"> Сетка</label>
                </div>
                <div class="tuner-fields-row mb-6">
                    <div class="tuner-field grow-1"><span class="lbl-micro">Режим</span><select id="rm-graph-mode" class="form-control" onchange="onRmCfgChange()"><option value="up_dl">Up &amp; DL (двойной)</option><option value="up">Только отдача (Up)</option></select></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Высота: <b id="rm-graph-h-lbl">56 px</b></span><input id="rm-graph-h" type="range" min="40" max="120" value="56" oninput="onRmCfgChange()"></div>
                </div>
                <div class="tuner-fields-row">
                    <div class="tuner-field"><span class="lbl-micro">Цвет Up</span><input id="rm-graph-up-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет DL</span><input id="rm-graph-dl-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#3498DB" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Заливка: <b id="rm-graph-op-lbl">75%</b></span><input id="rm-graph-op" type="range" min="10" max="100" value="75" oninput="onRmCfgChange()"></div>
                </div>
            </div>

            <div class="tuner-box mb-8" style="background:rgba(0,0,0,0.16); padding:8px;">
                <div class="tuner-fields-row mb-6">
                    <label class="lbl-xs pointer grow-1"><input id="rm-show-24h" type="checkbox" checked onchange="onRmCfgChange()"> <b>2. Динамика 24ч (бары)</b></label>
                    <div class="tuner-field"><span class="lbl-micro">Высота: <b id="rm-24h-h-lbl">40 px</b></span><input id="rm-24h-h" type="range" min="25" max="100" value="40" oninput="onRmCfgChange()"></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет 24ч</span><input id="rm-24h-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#9B59B6" oninput="onRmCfgChange()"></div>
                </div>
                <div class="row-wrap mb-6" style="gap:12px;">
                    <label class="lbl-xs pointer"><input id="rm-show-chan" type="checkbox" checked onchange="onRmCfgChange()"> <b>3a. Шкала канала %</b></label>
                    <label class="lbl-xs pointer"><input id="rm-show-disk" type="checkbox" checked onchange="onRmCfgChange()"> <b>3b. Шкала диска</b></label>
                </div>
                <div class="tuner-fields-row">
                    <label class="lbl-xs pointer grow-1"><input id="rm-show-top5" type="checkbox" checked onchange="onRmCfgChange()"> <b>4. Топ-5 + Остальные</b></label>
                    <div class="tuner-field grow-1"><span class="lbl-micro">Группировка</span><select id="rm-top-group" class="form-control" onchange="onRmCfgChange()"><option value="torrents">По раздачам</option><option value="trackers">По трекерам</option><option value="tags">По тегам</option></select></div>
                    <div class="tuner-field"><span class="lbl-micro">Цвет баров</span><input id="rm-top-col" type="color" class="form-control" style="height:28px; padding:2px;" value="#F39C12" oninput="onRmCfgChange()"></div>
                </div>
            </div>

            <div class="tuner-section-title">ВНЕШНИЙ ВИД И ПОВЕДЕНИЕ</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1"><span class="lbl-micro">Цвета</span><select id="rm-theme-mode" class="form-control" onchange="syncRmThemeMode()"><option value="custom">Свои</option><option value="sync">Тема tbr</option></select></div>
                <div class="tuner-field"><span class="lbl-micro">Фон</span><input id="rm-bg-color" type="color" class="form-control" style="height:30px; padding:2px;" value="#1A1A20" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Текст</span><input id="rm-txt-color" type="color" class="form-control" style="height:30px; padding:2px;" value="#FFFFFF" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Акцент</span><input id="rm-acc-color" type="color" class="form-control" style="height:30px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8 align-end">
                <div class="tuner-field grow-1"><span class="lbl-micro">Прозрачность фона: <b id="rm-opacity-lbl">88%</b></span><input id="rm-opacity" type="range" min="0" max="100" value="88" oninput="onRmCfgChange()"></div>
                <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:6px;"><input id="rm-frosted" type="checkbox" checked onchange="onRmCfgChange()"> Матовое стекло (Win10/11)</label>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Скругл.(px)</span><input id="rm-radius" type="number" min="0" max="30" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Отступы</span><input id="rm-padding" type="number" min="4" max="32" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Шрифт</span><select id="rm-font" class="form-control" onchange="onRmCfgChange()"><option>Segoe UI</option><option>Consolas</option><option>Arial</option><option>Verdana</option><option>Tahoma</option></select></div>
                <div class="tuner-field"><span class="lbl-micro">Размер</span><input id="rm-font-size" type="number" min="8" max="18" value="10" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Опрос (1..10с)</span><input id="rm-poll-sec" type="number" min="1" max="10" value="2" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Порог диска(GiB)</span><input id="rm-disk-warn" type="number" min="0" value="20" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">URL сервера (пусто = авто 127.0.0.1)</span><input id="rm-server-url" class="form-control" placeholder="http://127.0.0.1:5000"></div>
            </div>
        </div>

        <!-- Правая колонка: Живое предпросмотр-окно поверх обоев -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">🖼️ ЖИВОЕ ПРЕВЬЮ (4 ГРАФИКА НА РАБОЧЕМ СТОЛЕ)</span>
                <span class="lbl-xs muted-text">Обновляется мгновенно</span>
            </div>
            <div id="rm-preview-wallpaper" style="flex:1; min-height:360px; border-radius:8px; padding:18px; display:flex; align-items:center; justify-content:center; background: radial-gradient(circle at 20% 20%, #1e3a5f 0%, #0f172a 45%, #311042 100%); border:1px solid var(--border); overflow:hidden;">
                <div id="rm-preview-box" style="width:350px; border:1px solid rgba(255,255,255,0.14); transition:all 0.15s ease;"></div>
            </div>
        </div>
    </div>
</div>
```

---

#### `web/static/rainmeter_ui.js`
```javascript
// web/static/rainmeter_ui.js
let _rmLastInstallerPath = '';
let _rmLiveSnap = null;

async function loadRainmeterTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const [stRes, snapRes] = await Promise.all([api('/api/rainmeter/status'), api('/api/widget/desktop')]);
        if (snapRes.ok) _rmLiveSnap = await snapRes.json();
        if (!stRes.ok) return;
        const d = await stRes.json();
        _applyRmEnvStatus(d.env || {});
        _applyRmCfgToForm(d.config || {});
        if (d.viewer_profile_name) {
            const vb = document.getElementById('rm-viewer-badge');
            if (vb) vb.textContent = `🔒 Токен: ${d.viewer_profile_name} (Viewer)`;
        }
        renderRainmeterPreview();
    } catch (e) {}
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
        box.innerHTML = `✅ <b>Rainmeter найден:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br><span class="lbl-xs muted-text">SkinPath: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>`;
    } else {
        badge.className = 'badge badge-err'; badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `⚠️ <b>Rainmeter не установлен.</b> Нажмите <b>«Проверить и скачать недостающие части»</b> или скачайте вручную: <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">Сайт</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };
    sv('rm-layout', c.layout || 'radar'); sv('rm-speed-unit', c.speed_unit || 'mbs');
    sc('rm-show-speed', c.show_speed); sc('rm-show-graph', c.show_graph); sc('rm-show-24h', c.show_24h_bars !== false);
    sc('rm-show-chan', c.show_channel_bar); sc('rm-show-disk', c.show_disk);
    sc('rm-show-qb', c.show_qb_status); sc('rm-show-tuner', c.show_tuner); sc('rm-show-top5', c.show_top5 !== false);
    sv('rm-top-group', c.top_group_by || 'torrents'); sv('rm-top-col', c.top_bar_color || '#F39C12');
    sv('rm-graph-mode', c.graph_mode || 'up_dl'); sv('rm-graph-h', c.graph_height ?? 56);
    sv('rm-graph-up-col', c.graph_up_color || '#2ECC71'); sv('rm-graph-dl-col', c.graph_dl_color || '#3498DB');
    sv('rm-graph-op', c.graph_opacity ?? 75); sc('rm-graph-grid', c.graph_grid !== false);
    sv('rm-24h-h', c.graph_24h_height ?? 40); sv('rm-24h-col', c.graph_24h_color || '#9B59B6');
    sv('rm-theme-mode', c.theme_mode || 'custom'); sv('rm-bg-color', c.bg_color || '#1A1A20');
    sv('rm-txt-color', c.text_color || '#FFFFFF'); sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88); sc('rm-frosted', c.frosted_glass);
    sv('rm-radius', c.border_radius ?? 12); sv('rm-padding', c.padding ?? 12);
    sv('rm-font', c.font_name || 'Segoe UI'); sv('rm-font-size', c.font_size ?? 10);
    sv('rm-poll-sec', c.poll_sec ?? 2); sv('rm-disk-warn', c.disk_warn_gb ?? 20); sv('rm-server-url', c.server_url || '');
    if (c.theme_mode === 'sync') syncRmThemeMode();
    onRmCfgChange();
}

function onRmLayoutPresetChange() {
    const lay = document.getElementById('rm-layout')?.value;
    const sc = (id, val) => { const e = document.getElementById(id); if (e) e.checked = val; };
    if (lay === 'compact') { sc('rm-show-chan', false); sc('rm-show-qb', false); sc('rm-show-tuner', false); sc('rm-show-graph', false); sc('rm-show-24h', false); sc('rm-show-top5', false); }
    else if (lay === 'standard') { sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', true); sc('rm-show-24h', false); sc('rm-show-top5', false); }
    else { sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', true); sc('rm-show-24h', true); sc('rm-show-top5', true); }
    onRmCfgChange();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value, gc = id => Boolean(document.getElementById(id)?.checked);
    return {
        layout: gv('rm-layout') || 'radar', speed_unit: gv('rm-speed-unit') || 'mbs',
        show_speed: gc('rm-show-speed'), show_graph: gc('rm-show-graph'), show_24h_bars: gc('rm-show-24h'),
        show_channel_bar: gc('rm-show-chan'), show_disk: gc('rm-show-disk'), show_qb_status: gc('rm-show-qb'),
        show_tuner: gc('rm-show-tuner'), show_top5: gc('rm-show-top5'),
        top_group_by: gv('rm-top-group') || 'torrents', top_bar_color: gv('rm-top-col') || '#F39C12',
        graph_mode: gv('rm-graph-mode') || 'up_dl', graph_height: parseInt(gv('rm-graph-h')) || 56,
        graph_up_color: gv('rm-graph-up-col') || '#2ECC71', graph_dl_color: gv('rm-graph-dl-col') || '#3498DB',
        graph_opacity: parseInt(gv('rm-graph-op')) || 75, graph_grid: gc('rm-graph-grid'),
        graph_24h_height: parseInt(gv('rm-24h-h')) || 40, graph_24h_color: gv('rm-24h-col') || '#9B59B6',
        theme_mode: gv('rm-theme-mode') || 'custom', bg_color: gv('rm-bg-color') || '#1A1A20',
        text_color: gv('rm-txt-color') || '#FFFFFF', accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: parseInt(gv('rm-opacity')) || 0, frosted_glass: gc('rm-frosted'),
        border_radius: parseInt(gv('rm-radius')) || 0, padding: parseInt(gv('rm-padding')) || 12,
        font_name: gv('rm-font') || 'Segoe UI', font_size: parseInt(gv('rm-font-size')) || 10,
        poll_sec: parseInt(gv('rm-poll-sec')) || 2, disk_warn_gb: parseInt(gv('rm-disk-warn')) || 20,
        server_url: (gv('rm-server-url') || '').trim()
    };
}

function syncRmThemeMode() {
    if (document.getElementById('rm-theme-mode')?.value === 'sync') {
        const cs = getComputedStyle(document.documentElement);
        const normHex = v => (/^#[0-9a-f]{6}$/i.test(v.trim()) ? v.trim() : null);
        const bg = normHex(cs.getPropertyValue('--bg-panel')), tx = normHex(cs.getPropertyValue('--text')), ac = normHex(cs.getPropertyValue('--accent'));
        if (bg) document.getElementById('rm-bg-color').value = bg;
        if (tx) document.getElementById('rm-txt-color').value = tx;
        if (ac) document.getElementById('rm-acc-color').value = ac;
    }
    onRmCfgChange();
}

function onRmCfgChange() {
    const setLbl = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setLbl('rm-opacity-lbl', `${document.getElementById('rm-opacity')?.value ?? 88}%`);
    setLbl('rm-graph-h-lbl', `${document.getElementById('rm-graph-h')?.value ?? 56} px`);
    setLbl('rm-graph-op-lbl', `${document.getElementById('rm-graph-op')?.value ?? 75}%`);
    setLbl('rm-24h-h-lbl', `${document.getElementById('rm-24h-h')?.value ?? 40} px`);
    renderRainmeterPreview();
}

function _buildDualGraphSvg(c) {
    const h = c.graph_height, fillOp = (c.graph_opacity / 100).toFixed(2);
    const grid = c.graph_grid
        ? `<line x1="0" y1="${h*0.25}" x2="260" y2="${h*0.25}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.5}" x2="260" y2="${h*0.5}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.75}" x2="260" y2="${h*0.75}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/>` : '';
    const upPts = `0,${h*0.78} 35,${h*0.65} 70,${h*0.42} 105,${h*0.55} 140,${h*0.22} 175,${h*0.34} 210,${h*0.18} 260,${h*0.28}`;
    const dlPts = `0,${h*0.88} 35,${h*0.82} 70,${h*0.75} 105,${h*0.62} 140,${h*0.70} 175,${h*0.52} 210,${h*0.60} 260,${h*0.66}`;
    let paths = `<polygon points="0,${h} ${upPts} 260,${h}" fill="${c.graph_up_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_up_color}" stroke-width="2" points="${upPts}"/>`;
    if (c.graph_mode === 'up_dl') paths += `<polygon points="0,${h} ${dlPts} 260,${h}" fill="${c.graph_dl_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_dl_color}" stroke-width="2" points="${dlPts}"/>`;
    return `<svg viewBox="0 0 260 ${h}" preserveAspectRatio="none" style="width:100%; height:${h}px; background:rgba(0,0,0,0.3); border-radius:4px; margin:6px 0; display:block;">${grid}${paths}</svg>`;
}

function _build24hBarsHtml(c, s) {
    const h = c.graph_24h_height, bars = [];
    for (let i = 0; i < 24; i++) {
        const val = (s && s[`h${i}`] !== undefined) ? Math.max(4, s[`h${i}`]) : (20 + ((i * 19) % 75));
        bars.push(`<div style="flex:1; height:100%; display:flex; align-items:flex-end; background:rgba(255,255,255,0.06); border-radius:2px;"><div style="width:100%; height:${Math.min(100, val)}%; background:${c.graph_24h_color}; border-radius:2px;"></div></div>`);
    }
    return `<div style="font-size:${Math.max(8, c.font_size - 1)}px; opacity:0.75; margin-bottom:3px;">Отдача за 24 часа (пик ${s.h_max_gb ?? 14.2} GiB/ч)</div><div style="display:flex; gap:2px; height:${h}px; margin-bottom:6px;">${bars.join('')}</div>`;
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || {
        qb_status: 'online', up_mbs: 42.5, dl_mbs: 3.1, up_mbps: 356.5, dl_mbps: 26.0,
        channel_cap_mbps: 1000, channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64,
        tuner_mode_name: 'Производительность', tuner_slots: 48, alert_text: 'OK', h_max_gb: 14.2,
        top_total_gb: 420.5, top1_name: 'Ubuntu 24.04 LTS', top1_gb: 120.4, top1_pct: 28.6,
        top2_name: 'Debian 12 ISO', top2_gb: 84.1, top2_pct: 20.0, top3_name: 'Arch Linux', top3_gb: 52.0, top3_pct: 12.4,
        top4_name: 'Fedora 41', top4_gb: 31.0, top4_pct: 7.4, top5_name: 'Mint 22', top5_gb: 21.0, top5_pct: 5.0, other_gb: 112.0, other_pct: 26.6
    };
    const isMbps = c.speed_unit === 'mbps', unit = isMbps ? 'Mbit/s' : 'MiB/s';
    const upVal = isMbps ? s.up_mbps : s.up_mbs, dlVal = isMbps ? s.dl_mbps : s.dl_mbs;
    const rgb = typeof hexToRgb === 'function' ? hexToRgb(c.bg_color) : { r: 26, g: 26, b: 32 };
    box.style.width = `${c.layout === 'compact' ? 270 : (c.layout === 'standard' ? 315 : 350)}px`;
    box.style.padding = `${c.padding}px`; box.style.borderRadius = `${c.border_radius}px`;
    box.style.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${(c.bg_opacity / 100).toFixed(2)})`;
    box.style.color = c.text_color; box.style.fontFamily = `'${c.font_name}', sans-serif`; box.style.fontSize = `${c.font_size + 2}px`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';

    let html = `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.accent_color};">⚡ tbr PRO</b>` +
        (c.show_qb_status && c.layout !== 'compact' ? `<span style="font-size:${c.font_size}px; opacity:0.75;">${s.qb_status === 'offline' ? '🔴 offline' : '🟢 ' + escapeHtml(s.alert_text)}</span>` : '') + `</div>`;
    if (c.show_speed) html += `<div class="row-between" style="margin-bottom:4px;"><b style="color:${c.graph_up_color};">UP: ${upVal} ${unit}</b><span style="color:${c.graph_dl_color};">DL: ${dlVal} ${unit}</span></div>`;
    if (c.show_graph) html += _buildDualGraphSvg(c);
    if (c.show_24h_bars) html += _build24hBarsHtml(c, s);
    if (c.show_channel_bar && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.78;">Канал: ${s.channel_pct}% (потолок ${s.channel_cap_mbps} Мбит/с)</div><div style="height:5px; background:rgba(255,255,255,0.15); border-radius:3px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.channel_pct)}%; background:${c.accent_color}; border-radius:3px;"></div></div>`;
    if (c.show_disk) {
        const warnD = s.disk_free_gb > 0 && s.disk_free_gb < c.disk_warn_gb;
        html += `<div style="font-size:${c.font_size}px; color:${warnD ? '#e74c3c' : '#e67e22'};">Диск ${escapeHtml(s.disk_path)} своб. ${s.disk_free_gb} GiB (${s.disk_used_pct}% занято)</div><div style="height:4px; background:rgba(255,255,255,0.12); border-radius:2px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.disk_used_pct)}%; background:${warnD ? '#e74c3c' : '#e67e22'}; border-radius:2px;"></div></div>`;
    }
    if (c.show_tuner && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75; margin-bottom:6px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`;
    if (c.show_top5) {
        const grpLbl = { trackers: 'по трекерам', tags: 'по тегам' }[c.top_group_by] || 'по раздачам';
        html += `<div style="font-size:${c.font_size}px; color:${c.accent_color}; font-weight:700; margin-bottom:4px;">Топ-5 (${grpLbl}, ${s.top_total_gb ?? 0} GiB)</div>`;
        for (let i = 1; i <= 5; i++) {
            const nm = s[`top${i}_name`] || '—', gb = s[`top${i}_gb`] || 0, pct = s[`top${i}_pct`] || 0;
            html += `<div style="font-size:${Math.max(8, c.font_size - 1)}px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${i}. ${escapeHtml(nm)} — ${gb} GiB (${pct}%)</div><div style="height:3px; background:rgba(255,255,255,0.12); margin:2px 0 4px;"><div style="height:100%; width:${Math.min(100, pct)}%; background:${c.top_bar_color};"></div></div>`;
        }
        html += `<div style="font-size:${Math.max(8, c.font_size - 1)}px; opacity:0.75;">Остальные — ${s.other_gb ?? 0} GiB (${s.other_pct ?? 0}%)</div><div style="height:3px; background:rgba(255,255,255,0.12); margin-top:2px;"><div style="height:100%; width:${Math.min(100, s.other_pct ?? 0)}%; background:#95a5a6;"></div></div>`;
    }
    box.innerHTML = html;
}

async function saveRainmeterCfg() {
    const res = await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    if (res.ok) { alert('✅ Настройки конструктора Rainmeter сохранены'); loadRainmeterTab(); }
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box');
    if (box) box.innerHTML = '⏳ Проверка Rainmeter, шрифтов и загрузка недостающих компонентов...';
    const res = await api('/api/rainmeter/prepare', 'POST');
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    if (d.downloaded?.path) { _rmLastInstallerPath = d.downloaded.path; document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden'); }
    if (!res.ok || !d.success) return alert(d.error || 'Ошибка подготовки Rainmeter');
    alert('✅ Проверка завершена:\n' + (d.actions || []).join('\n'));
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
```

---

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
    "core/desktop_snapshot.py", "core/rainmeter_env.py", "core/rainmeter_templates.py", "core/rainmeter_gen.py",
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

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, проверяй `python v`, жми `Ctrl+F5` в браузере и тыкай **«⚡ Установить в Rainmeter»**!
Теперь на рабочем столе оживут сразу все 4 графика без 401/403 и пустых значений. Удачного дампа в новый чат! 🚀