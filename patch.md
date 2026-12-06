Отлично, врубаем **Вариант А**! Теперь, как только проверка хеша завершается и проходит защитный гистерезис:
1. Проверенная раздача (или несколько раздач из очереди проверки) **моментально глушится на паузу (`torrents/pause`)**, не успевая начать сидироваться или жрать трафик.
2. Раздачи из сохранённого слепка спокойно возобновляются в работу.
3. В настройки Турбо-Речека добавлен тумблер **«Ставить проверенную раздачу на паузу после завершения»** (по умолчанию включён).

### План работ
1. `core/turbo_recheck.py` — миграция таблицы `turbo_recheck_state` (колонка `pause_checked_on_finish` + фиксация хешей проверяемых раздач `checked_hashes_json`), авто-пауза проверенных торрентов по окончании проверки.
2. `web/routes/turbo_recheck_bp.py` — проброс параметра `pause_checked_on_finish` в API статуса и настроек.
3. `web/templates/partials/tab_automation.html` & `web/static/turbo_recheck_ui.js` — тумблер в интерфейсе с автосохранением.
4. `tests_smoke.py` — смоук-тест флага авто-паузы проверенных раздач.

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
        self._observed_checking_hashes = set()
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
                            pause_checked_on_finish INTEGER NOT NULL DEFAULT 1,
                            paused_hashes_json TEXT NOT NULL DEFAULT '[]',
                            checked_hashes_json TEXT NOT NULL DEFAULT '[]',
                            target_drive TEXT NOT NULL DEFAULT '',
                            started_at REAL NOT NULL DEFAULT 0,
                            last_check_seen_at REAL NOT NULL DEFAULT 0
                        );
                    """)
                    conn.execute("INSERT OR IGNORE INTO turbo_recheck_state (id) VALUES (1)")
                    cols = {r['name'] for r in conn.execute("PRAGMA table_info(turbo_recheck_state)").fetchall()}
                    if 'pause_checked_on_finish' not in cols:
                        conn.execute("ALTER TABLE turbo_recheck_state ADD COLUMN pause_checked_on_finish INTEGER NOT NULL DEFAULT 1")
                    if 'checked_hashes_json' not in cols:
                        conn.execute("ALTER TABLE turbo_recheck_state ADD COLUMN checked_hashes_json TEXT NOT NULL DEFAULT '[]'")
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
                        d['checked_hashes'] = json.loads(d.get('checked_hashes_json') or '[]')
                        return d
            except Exception:
                pass
        return {
            'id': 1, 'enabled': 0, 'is_active': 0, 'scope_mode': 'ALL',
            'cooldown_sec': 10, 'pause_checked_on_finish': 1,
            'paused_hashes': [], 'checked_hashes': [], 'target_drive': '',
            'started_at': 0, 'last_check_seen_at': 0
        }

    def save_settings(self, enabled=None, scope_mode=None, cooldown_sec=None, pause_checked_on_finish=None):
        st = self.get_state()
        en = int(enabled) if enabled is not None else st['enabled']
        mode = 'SAME_DISK' if str(scope_mode).upper() == 'SAME_DISK' else 'ALL'
        cd = max(3, min(300, int(cooldown_sec if cooldown_sec is not None else st['cooldown_sec'])))
        p_chk = int(pause_checked_on_finish) if pause_checked_on_finish is not None else st.get('pause_checked_on_finish', 1)

        with app_state_db._lock:
            with app_state_db._get_conn() as conn:
                conn.execute(
                    """UPDATE turbo_recheck_state
                       SET enabled = ?, scope_mode = ?, cooldown_sec = ?, pause_checked_on_finish = ?
                       WHERE id = 1""",
                    (en, mode, cd, p_chk)
                )
        app_state_db.add_audit_event('automation', 'Настройки Турбо-Речека', f"enabled={bool(en)}, scope={mode}, cd={cd}s, pause_checked={bool(p_chk)}", actor='admin')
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
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1"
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
                        "UPDATE turbo_recheck_state SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = '' WHERE id = 1"
                    )
            self._observed_checking_hashes.clear()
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
                checking_torrents[raw_h.lower()] = (raw_h, info)

        if checking_torrents:
            with self._lock:
                for raw_h, _ in checking_torrents.values():
                    self._observed_checking_hashes.add(raw_h)

                ch_json = json.dumps(list(self._observed_checking_hashes))
                with app_state_db._lock:
                    with app_state_db._get_conn() as conn:
                        conn.execute(
                            "UPDATE turbo_recheck_state SET last_check_seen_at = ?, checked_hashes_json = ? WHERE id = 1",
                            (now, ch_json)
                        )

                if not st.get('is_active'):
                    checking_drives = set()
                    for _, info in checking_torrents.values():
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
                                       SET is_active = 1, paused_hashes_json = ?, checked_hashes_json = ?,
                                           target_drive = ?, started_at = ?, last_check_seen_at = ?
                                       WHERE id = 1""",
                                    (json.dumps(snapshot_hashes), ch_json, target_drive_lbl, now, now)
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
                        all_checked = list(self._observed_checking_hashes | set(st.get('checked_hashes') or []))
                        if st.get('pause_checked_on_finish', 1) and all_checked:
                            send_qb_command(ip, port, 'stop', '|'.join(all_checked))

                        checked_lower = {h.lower() for h in all_checked}
                        snapshot_hashes = [h for h in (st.get('paused_hashes') or []) if h.lower() not in checked_lower]
                        if snapshot_hashes:
                            send_qb_command(ip, port, 'start', '|'.join(snapshot_hashes))

                        with app_state_db._lock:
                            with app_state_db._get_conn() as conn:
                                conn.execute(
                                    """UPDATE turbo_recheck_state
                                       SET is_active = 0, paused_hashes_json = '[]', checked_hashes_json = '[]', target_drive = ''
                                       WHERE id = 1"""
                                )
                        self._observed_checking_hashes.clear()
                        chk_lbl = f", проверено и поставлено на паузу: {len(all_checked)}" if st.get('pause_checked_on_finish', 1) else ""
                        log_msg = f"Проверка завершена. Возобновлено раздач: {len(snapshot_hashes)}{chk_lbl}"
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
        'pause_checked_on_finish': bool(st.get('pause_checked_on_finish', 1)),
        'paused_count': len(st.get('paused_hashes') or []),
        'checked_count': len(st.get('checked_hashes') or []),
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
        cooldown_sec=d.get('cooldown_sec'),
        pause_checked_on_finish=d.get('pause_checked_on_finish')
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
                <div class="row-wrap mb-6" style="gap:14px; align-items:flex-end;">
                    <label class="row-gap pointer lbl-xs">
                        <input type="checkbox" id="turbo-recheck-en" onchange="saveTurboRecheckSettings()"> <b>Включить Турбо-Речек</b>
                    </label>
                    <div class="row-gap">
                        <span class="lbl-xs muted-text">Область глушения:</span>
                        <select id="turbo-recheck-scope" class="form-control" style="width:160px; font-size:11px;" onchange="saveTurboRecheckSettings()">
                            <option value="ALL">Все диски (Весь клиент)</option>
                            <option value="SAME_DISK">Только на том же диске (HDD)</option>
                        </select>
                    </div>
                    <div class="row-gap">
                        <span class="lbl-xs muted-text">Пауза завершения (сек):</span>
                        <input type="number" id="turbo-recheck-cooldown" class="form-control" style="width:70px; font-size:11px;" min="3" max="300" value="10">
                    </div>
                </div>
                <div class="row-wrap mb-4">
                    <label class="row-gap pointer lbl-xs" style="color:var(--warning);">
                        <input type="checkbox" id="turbo-pause-checked-en" checked onchange="saveTurboRecheckSettings()">
                        <span><b>Ставить проверенную раздачу на паузу после завершения</b> (чтобы qB сам не переводил её в активный сид/закачку)</span>
                    </label>
                </div>
                <div class="lbl-micro muted-text">Автоматически глушит активные раздачи на время хеширования, позволяя диску читать данные линейно на полной скорости шины.</div>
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
            const pChk = document.getElementById('turbo-pause-checked-en');
            if (pChk) pChk.checked = Boolean(d.pause_checked_on_finish);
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
            cooldown_sec: parseInt(document.getElementById('turbo-recheck-cooldown')?.value) || 10,
            pause_checked_on_finish: document.getElementById('turbo-pause-checked-en')?.checked || false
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

#### `tests_smoke.py`
```python
<<<<<<< SEARCH
    turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15)
    st2 = turbo_recheck_ctrl.get_state()
    assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15
    turbo_recheck_ctrl.save_settings(enabled=0, scope_mode='ALL', cooldown_sec=10)
=======
    turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15, pause_checked_on_finish=1)
    st2 = turbo_recheck_ctrl.get_state()
    assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15 and st2['pause_checked_on_finish'] == 1
    turbo_recheck_ctrl.save_settings(enabled=0, scope_mode='ALL', cooldown_sec=10, pause_checked_on_finish=1)
>>>>>>> REPLACE
```

---

Копируй весь этот ответ в буфер, в **Patcher Studio** (`python apply_patch.py --gui`) жми **«🚀 ПРИМЕНИТЬ ПАТЧ»**, затем **«✅ Прогнать v + тесты»** и перезапускай `tbr PRO`!  
Теперь любой торрент, который закончил речек, будет **железно отправляться в паузу**, а все остальные раздачи вернутся к раздаче на полную катушку. 🚀