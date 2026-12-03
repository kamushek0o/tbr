Пересобираем Rainmeter-модуль начисто по ТЗ — без Lua, без `#CURRENTCONFIGHEIGHT#`, без формульных `#...#` в `MaxValue` и с нормальной `?token=`-авторизацией без 302-редиректов.

### План
1. `web/security.py` — поддержка read-only `?token=...` и `X-API-Token`; при переданном невалидном токене строгий HTTP `401` для `/api/*` без редиректа на `/login`.
2. `core/desktop_snapshot.py` & `web/routes/rainmeter_bp.py` — плоский `format=ini` (`text/plain`), 30–60с кэш в RAM для `h0..h23` и Топ-5 (с вырезкой Private Vault), ключи `up_mib`/`dl_mib` (+ `up_mbs`/`dl_mbs`), ноль `None`/`null`/пропусков, принудительный `127.0.0.1` вместо `0.0.0.0` и `?format=ini&token=...` в URL.
3. `core/rainmeter_templates.py` & `core/rainmeter_gen.py` — нативный `WebParser`: родитель `[MeasureWeb]` (`RegExp=(?s)(.*)`, `StringIndex=1`), дочерние меры с короткой регуляркой `(?m)^ключ=([^\r\n]*)` и `StringIndex=1`/`StringIndex2=1`, готовые числовые `MaxValue` без формул, точный расчёт `Y` и высоты `skin_h` на стороне Python (виджет никогда не растёт и не разъезжается), `ClipString=1` на длинных названиях, запись `.ini` в `utf-8-sig` (UTF-8 with BOM).
4. `core/rainmeter_env.py` — последовательный `!RefreshApp` → пауза `0.3s` → `!ActivateConfig "tbrPRO" "tbrPRO.ini"`, чтобы активация не обгоняла обновление списка скинов.

---

#### `web/security.py`
```python
# web/security.py
import os
import re
import hmac
import secrets
import ipaddress
import urllib.parse
from flask import request, jsonify, redirect, session, g
from utils.helpers import LOG_FOLDER
from core.summary_tracker import AUTO_FOLDER, MANUAL_FOLDER
from core.profiles_db import profiles_db
from core.sessions import sessions_mgr

HASH_RE = re.compile(r'^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$')

_VIEWER_BLOCKED_GET_PREFIXES = ('/api/settings', '/api/automation', '/api/logs', '/api/profiles', '/api/network', '/api/doctor', '/api/vault')
_PUBLIC_ASSET_PATHS = ('/favicon.ico', '/manifest.json', '/icon-192.png', '/icon-512.png', '/apple-touch-icon.png')


def check_rate_limit(ip, bucket='login'):
    return sessions_mgr.check_rate_limit(ip, bucket=bucket)


def record_failed_login(ip, bucket='login'):
    sessions_mgr.record_failure(ip, bucket=bucket)


def _is_trusted_proxy_ip(ip_str):
    s = str(ip_str or '').strip()
    if s in ('127.0.0.1', '::1'):
        return True
    try:
        obj = ipaddress.ip_address(s)
        return obj.is_loopback or obj.is_private
    except ValueError:
        return False


def get_client_ip():
    """Защита от спуфинга X-Forwarded-For: доверяем прокси-заголовку только если remote_addr — локальный/доверенный прокси."""
    remote = (request.remote_addr or '127.0.0.1').strip()
    if _is_trusted_proxy_ip(remote):
        fwd = (request.headers.get('X-Forwarded-For') or request.headers.get('X-Real-IP') or '').split(',')[0].strip()
        if fwd:
            return fwd
    return remote


def get_csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']


def is_allowed_qb_ip(ip_str):
    s = (ip_str or '').strip().lower()
    if s in ('', 'localhost'):
        return True
    try:
        ip_obj = ipaddress.ip_address(s)
        return ip_obj.is_loopback or ip_obj.is_private or (ip_obj in ipaddress.ip_network('100.64.0.0/10'))
    except ValueError:
        return False


def resolve_log_path(filename):
    if not filename or not isinstance(filename, str):
        return None
    clean = os.path.basename(filename.replace('\\', '/'))
    for directory in (LOG_FOLDER, AUTO_FOLDER, MANUAL_FOLDER):
        try:
            norm_dir = os.path.abspath(directory)
            full_path = os.path.abspath(os.path.join(norm_dir, clean))
            if os.path.commonpath([norm_dir, full_path]) == norm_dir and os.path.isfile(full_path):
                return full_path
        except ValueError:
            continue
    return None


def _resolve_request_profile(is_exposed):
    ip = get_client_ip()
    auth_hdr = request.headers.get('Authorization', '').strip()
    token = (
        auth_hdr[7:].strip() if auth_hdr.lower().startswith('bearer ')
        else (request.headers.get('X-Auth-Token') or request.headers.get('X-API-Token') or request.args.get('token') or '').strip()
    )
    if token:
        if not sessions_mgr.check_rate_limit(ip, bucket='api_token'):
            return None, True
        prof = profiles_db.authenticate_api_token(token)
        if prof:
            sessions_mgr.clear_failures(ip, bucket='api_token')
            return prof, True
        sessions_mgr.record_failure(ip, bucket='api_token')
        return None, True

    pid = session.get('profile_id')
    if pid and session.get('authenticated'):
        sid = session.get('sid')
        if sid:
            if not sessions_mgr.validate_and_touch(sid):
                session.clear()
                return None, False
        else:
            session['sid'] = sessions_mgr.create_session(pid, ip, request.headers.get('User-Agent', ''))
        prof = profiles_db.get_by_id(pid)
        if prof:
            return prof, False

    if not is_exposed:
        return profiles_db.get_default_admin(), False

    return None, False


def register_security(app):
    @app.before_request
    def security_middleware():
        if request.path.startswith('/static/') or request.path in _PUBLIC_ASSET_PATHS:
            return None

        if request.path.startswith('/invite/') or request.path == '/api/auth/exchange':
            return None

        is_exposed = app.config.get('IS_EXPOSED', False)
        prof, used_bearer = _resolve_request_profile(is_exposed)
        g.profile = prof
        g.role = prof['role'] if prof else None

        if request.path in ('/login', '/logout'):
            if request.method == 'POST' and request.path == '/login':
                expected_token = session.get('csrf_token')
                sent_token = request.form.get('csrf_token')
                if not (expected_token and sent_token and hmac.compare_digest(str(expected_token), str(sent_token))):
                    return jsonify({'error': 'CSRF ошибка'}), 403
            return None

        if (is_exposed or used_bearer) and not prof:
            if request.path.startswith('/api/'):
                return jsonify({'error': 'Требуется авторизация'}), 401
            return redirect('/login')

        if g.role == 'viewer':
            if request.path == '/api/profile/password' and request.method == 'POST':
                pass
            elif request.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
                return jsonify({'error': 'Недостаточно прав (режим Viewer — только чтение)'}), 403
            elif any(request.path.startswith(p) for p in _VIEWER_BLOCKED_GET_PREFIXES):
                return jsonify({'error': 'Доступ закрыт для роли Viewer'}), 403

        if request.method == 'POST' and not used_bearer:
            expected_token = session.get('csrf_token')
            sent_token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')
            origin = request.headers.get('Origin') or request.headers.get('Referer')
            allowed_hosts = {request.host}
            for hdr in ('X-Forwarded-Host', 'X-Original-Host'):
                if request.headers.get(hdr):
                    allowed_hosts.add(request.headers.get(hdr).split(',')[0].strip())

            origin_ok = True
            if origin:
                parsed = urllib.parse.urlparse(origin)
                if parsed.netloc and parsed.netloc not in allowed_hosts:
                    origin_ok = False

            token_ok = bool(expected_token and sent_token and hmac.compare_digest(str(expected_token), str(sent_token)))
            if not token_ok or not origin_ok:
                return jsonify({'error': 'CSRF проверка не пройдена. Обновите страницу.'}), 403
```

#### `core/desktop_snapshot.py`
```python
# core/desktop_snapshot.py
import time
import datetime
import threading
import urllib.parse
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.private_vault import get_hidden_hashes, get_vault_settings
from core.scheduler import MIN_DELTA_SEC

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_cap_mbs_init = round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2)

_SNAPSHOT = {
    'qb_status': 'waiting', 'qb_port': 0,
    'up_mib': 0.0, 'dl_mib': 0.0,
    'up_mbs': 0.0, 'dl_mbs': 0.0,
    'up_mbps': 0.0, 'dl_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init,
    'channel_cap_mbs': _cap_mbs_init,
    'channel_pct': 0.0,
    'disk_path': '-', 'disk_free_gb': 0.0, 'disk_total_gb': 0.0, 'disk_free_pct': 0.0, 'disk_used_pct': 0.0,
    'tuner_mode': 'off', 'tuner_mode_name': 'Выключен', 'tuner_slots': 0,
    'alert_level': 'ok', 'alert_text': 'Ожидание...',
    'h_max_gb': 0.0,
    'top_group_by': 'torrents', 'top_total_gb': 0.0,
    'other_gb': 0.0, 'other_pct': 0.0,
    'updated_ts': 0,
}
for _i in range(24):
    _SNAPSHOT[f'h{_i}'] = 0.0
for _i in range(1, 6):
    _SNAPSHOT[f'top{_i}_name'] = '-'
    _SNAPSHOT[f'top{_i}_gb'] = 0.0
    _SNAPSHOT[f'top{_i}_pct'] = 0.0

_HOURLY_CACHE_TS = 0.0
_HOURLY_BUCKETS = [0.0] * 24
_HOURLY_MAX_GB = 0.0

_TOP5_CACHE_TS = 0.0
_TOP5_CACHE_GRP = ''
_TOP5_CACHE_DATA = None


def _refresh_24h_buckets_if_due():
    global _HOURLY_CACHE_TS, _HOURLY_BUCKETS, _HOURLY_MAX_GB
    now = time.time()
    if (now - _HOURLY_CACHE_TS) < 60.0:
        return _HOURLY_BUCKETS, _HOURLY_MAX_GB
    _HOURLY_CACHE_TS = now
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
        _HOURLY_BUCKETS = [round((b / max_b) * 100.0, 1) if max_b > 0 else 0.0 for b in raw_bytes]
    except Exception:
        pass
    return _HOURLY_BUCKETS, _HOURLY_MAX_GB


def _compute_top5_cached(live, group_by):
    global _TOP5_CACHE_TS, _TOP5_CACHE_GRP, _TOP5_CACHE_DATA
    now = time.time()
    if _TOP5_CACHE_DATA is not None and _TOP5_CACHE_GRP == group_by and (now - _TOP5_CACHE_TS) < 30.0:
        return _TOP5_CACHE_DATA

    hidden = get_hidden_hashes(live) if live else set()
    vault_tags = set(get_vault_settings().get('tags') or [])
    buckets = {}

    for h, v in (live or {}).items():
        if h.lower() in hidden:
            continue
        up = int(v.get('uploaded') or 0)
        if up <= 0:
            continue

        if group_by == 'trackers':
            tr = str(v.get('tracker') or '').strip()
            key = urllib.parse.urlparse(tr).netloc.lower().split(':')[0] if tr else 'DHT / Без трекера'
        elif group_by == 'tags':
            t_list = [tg.strip() for tg in str(v.get('tags') or '').split(',') if tg.strip() and tg.strip().lower() not in vault_tags]
            key = t_list[0] if t_list else 'Без тега'
        else:
            key = str(v.get('name') or h)

        buckets[key] = buckets.get(key, 0) + up

    total_b = sum(buckets.values())
    sorted_b = sorted(buckets.items(), key=lambda x: x[1], reverse=True)
    top5 = sorted_b[:5]
    rest_b = sum(x[1] for x in sorted_b[5:])

    res = {'top_total_gb': round(total_b / (1024 ** 3), 1)}
    for i in range(1, 6):
        if i - 1 < len(top5):
            nm, val = top5[i - 1]
            clean_nm = str(nm).replace('\r', ' ').replace('\n', ' ').replace('=', '-').replace('"', "'").strip()[:34]
            res[f'top{i}_name'] = clean_nm or '-'
            res[f'top{i}_gb'] = round(val / (1024 ** 3), 1)
            res[f'top{i}_pct'] = round((val / total_b) * 100.0, 1) if total_b > 0 else 0.0
        else:
            res[f'top{i}_name'] = '-'
            res[f'top{i}_gb'] = 0.0
            res[f'top{i}_pct'] = 0.0

    res['other_gb'] = round(rest_b / (1024 ** 3), 1)
    res['other_pct'] = round((rest_b / total_b) * 100.0, 1) if total_b > 0 else 0.0

    _TOP5_CACHE_TS = now
    _TOP5_CACHE_GRP = group_by
    _TOP5_CACHE_DATA = res
    return res


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port, top_group_by=None):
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

    grp = top_group_by if top_group_by in ('torrents', 'trackers', 'tags') else _SNAPSHOT.get('top_group_by', 'torrents')
    h_buckets, h_max_gb = _refresh_24h_buckets_if_due()
    top_data = _compute_top5_cached(live, grp)

    up_mib = round(up_bps / (1024 * 1024), 2)
    dl_mib = round(dl_bps / (1024 * 1024), 2)

    snap = {
        'qb_status': qb_st, 'qb_port': int(port or 0),
        'up_mib': up_mib, 'dl_mib': dl_mib,
        'up_mbs': up_mib, 'dl_mbs': dl_mib,
        'up_mbps': round((up_bps * 8) / 1_000_000.0, 1), 'dl_mbps': round((dl_bps * 8) / 1_000_000.0, 1),
        'channel_cap_mbps': cap_mbps, 'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '-').replace('=', '-'),
        'disk_free_gb': free_gb, 'disk_total_gb': tot_gb, 'disk_free_pct': free_pct, 'disk_used_pct': used_pct,
        'tuner_mode': t_mode, 'tuner_mode_name': t_name.replace('=', '-'), 'tuner_slots': t_slots,
        'alert_level': al_lvl, 'alert_text': al_txt.replace('=', '-'),
        'h_max_gb': h_max_gb, 'top_group_by': grp,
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

#### `web/routes/rainmeter_bp.py`
```python
# web/routes/rainmeter_bp.py
import os
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from utils.config import cfg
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


def _resolve_server_url(cfg_obj, prefer_local=False):
    u = str(cfg_obj.get('server_url') or '').strip().rstrip('/')
    if not u.startswith(('http://', 'https://')):
        if prefer_local:
            port = cfg.getint('Web_Port', 5000)
            return f"http://127.0.0.1:{port}"
        u = request.host_url.rstrip('/')
    return u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    """Лёгкий эндпоинт для Rainmeter (format=ini|kv) и превью (JSON): читает строго из RAM."""
    snap = get_desktop_snapshot()
    fmt = request.args.get('format', 'json').lower()
    if fmt in ('ini', 'kv', 'txt', 'text'):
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
    ok, msg = install_rainmeter_local(rm_cfg, _resolve_server_url(rm_cfg, prefer_local=True), token)
    if ok:
        app_state_db.add_audit_event('system', 'Установка Rainmeter скина', msg, actor='admin')
    return jsonify({'success': ok, 'message': msg, 'env': check_rainmeter_env()}), (200 if ok else 400)


@rainmeter_bp.route('/api/rainmeter/download_rmskin')
def api_rainmeter_download_rmskin():
    if _not_admin():
        return "Только для Admin", 403
    rm_cfg = get_saved_rm_config()
    token, _ = _get_safe_viewer_token()
    raw_bytes, fname = build_rmskin_bytes(rm_cfg, _resolve_server_url(rm_cfg, prefer_local=False), token)
    return Response(
        raw_bytes,
        mimetype='application/octet-stream',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}"}
    )
```

#### `core/rainmeter_env.py`
```python
# core/rainmeter_env.py
import os
import json
import time
import shutil
import tempfile
import subprocess
import urllib.request
from core.version import get_app_version
from utils.helpers import write_error_log

RAINMETER_SITE = "https://www.rainmeter.net/"
RAINMETER_RELEASES = "https://github.com/rainmeter/rainmeter/releases"
RAINMETER_API_LATEST = "https://api.github.com/repos/rainmeter/rainmeter/releases/latest"

_FONT_FILE_MAP = {
    'Segoe UI': ('seguisb.ttf', 'segoeui.ttf'),
    'Consolas': ('consola.ttf', 'consolab.ttf'),
    'Arial': ('arial.ttf',),
    'Verdana': ('verdana.ttf',),
    'Tahoma': ('tahoma.ttf',),
}


def find_rainmeter_exe():
    if os.name != 'nt':
        return ''
    cands = [
        os.path.expandvars(r"%ProgramFiles%\Rainmeter\Rainmeter.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Rainmeter\Rainmeter.exe"),
        os.path.expandvars(r"%LocalAppData%\Programs\Rainmeter\Rainmeter.exe"),
    ]
    for p in cands:
        if p and os.path.isfile(p):
            return p

    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for sub in (r"SOFTWARE\Rainmeter", r"SOFTWARE\WOW6432Node\Rainmeter"):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        exe = os.path.join(str(val), "Rainmeter.exe")
                        if os.path.isfile(exe):
                            return exe
                except OSError:
                    pass
    except Exception:
        pass
    return ''


def is_rainmeter_running():
    if os.name != 'nt':
        return False
    try:
        import psutil
        for p in psutil.process_iter(['name']):
            if (p.info.get('name') or '').lower() == 'rainmeter.exe':
                return True
    except Exception:
        pass
    return False


def get_rainmeter_skins_dir():
    """Сначала читает SkinPath из %APPDATA%\\Rainmeter\\Rainmeter.ini, иначе Documents / OneDrive."""
    if os.name != 'nt':
        return ''
    ini_p = os.path.join(os.environ.get('APPDATA', ''), 'Rainmeter', 'Rainmeter.ini')
    if os.path.isfile(ini_p):
        try:
            with open(ini_p, 'r', encoding='utf-8-sig', errors='ignore') as f:
                for line in f:
                    s = line.strip()
                    if s.lower().startswith('skinpath='):
                        sp = os.path.expandvars(s.split('=', 1)[1].strip().strip('"'))
                        if sp:
                            return os.path.normpath(sp)
        except Exception:
            pass

    home = os.path.expanduser('~')
    candidates = [
        os.path.join(home, 'Documents', 'Rainmeter', 'Skins'),
        os.path.join(home, 'OneDrive', 'Documents', 'Rainmeter', 'Skins'),
        os.path.join(home, 'OneDrive', 'Документы', 'Rainmeter', 'Skins'),
    ]
    onedrive_env = os.environ.get('OneDrive', '').strip()
    if onedrive_env:
        candidates.append(os.path.join(onedrive_env, 'Documents', 'Rainmeter', 'Skins'))
        candidates.append(os.path.join(onedrive_env, 'Документы', 'Rainmeter', 'Skins'))

    for c in candidates:
        if os.path.isdir(c):
            return os.path.normpath(c)
    return os.path.normpath(candidates[0])


def collect_font_bytes(font_name):
    if os.name != 'nt':
        return None, None
    fonts_dir = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    for fname in _FONT_FILE_MAP.get(font_name, ()):
        fp = os.path.join(fonts_dir, fname)
        if os.path.isfile(fp):
            try:
                with open(fp, 'rb') as f:
                    return fname, f.read()
            except Exception:
                pass
    return None, None


def ensure_skin_fonts(skin_dir, font_name='Segoe UI'):
    if not skin_dir:
        return False, 'Папка скина не определена'
    fonts_dir = os.path.join(skin_dir, '@Resources', 'Fonts')
    os.makedirs(fonts_dir, exist_ok=True)
    fname, raw = collect_font_bytes(font_name)
    if not fname or not raw:
        return True, 'Используется системный шрифт'
    dst = os.path.join(fonts_dir, fname)
    tmp = dst + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(raw)
    os.replace(tmp, dst)
    return True, f'Шрифт {fname} скопирован в @Resources\\Fonts'


def check_rainmeter_env():
    if os.name != 'nt':
        return {
            'is_windows': False, 'local_supported': False,
            'rainmeter_installed': False, 'rainmeter_running': False,
            'rainmeter_exe': '', 'skins_dir': '', 'skins_dir_exists': False,
            'skin_installed': False, 'fonts_ok': False,
            'site_url': RAINMETER_SITE, 'releases_url': RAINMETER_RELEASES,
            'message': 'Локальная установка недоступна (сервер работает в Linux/Docker), можно скачать .rmskin для Windows-ПК.'
        }

    rm_exe = find_rainmeter_exe()
    skins_dir = get_rainmeter_skins_dir()
    tbr_skin_dir = os.path.join(skins_dir, 'tbrPRO') if skins_dir else ''
    skin_ini = os.path.join(tbr_skin_dir, 'tbrPRO.ini') if tbr_skin_dir else ''
    fonts_dir = os.path.join(tbr_skin_dir, '@Resources', 'Fonts') if tbr_skin_dir else ''
    fonts_ok = os.path.isdir(fonts_dir) and any(f.lower().endswith('.ttf') for f in os.listdir(fonts_dir))

    return {
        'is_windows': True, 'local_supported': True,
        'rainmeter_installed': bool(rm_exe), 'rainmeter_running': is_rainmeter_running(),
        'rainmeter_exe': rm_exe, 'skins_dir': skins_dir,
        'skins_dir_exists': bool(skins_dir and os.path.isdir(skins_dir)),
        'skin_installed': bool(skin_ini and os.path.isfile(skin_ini)),
        'fonts_ok': fonts_ok, 'site_url': RAINMETER_SITE, 'releases_url': RAINMETER_RELEASES,
        'message': 'Rainmeter найден и готов к установке скина' if rm_exe else 'Rainmeter не установлен на этом ПК'
    }


def download_rainmeter_installer():
    if os.name != 'nt':
        return {'success': False, 'error': 'Скачивание .exe инсталлятора доступно только на Windows'}
    cur_ver = get_app_version()
    try:
        req = urllib.request.Request(
            RAINMETER_API_LATEST,
            headers={'User-Agent': f'tbr-pro/{cur_ver}', 'Accept': 'application/vnd.github+json'}
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            rel = json.loads(resp.read().decode('utf-8'))
        assets = rel.get('assets') or []
        exe_asset = next((a for a in assets if str(a.get('name', '')).lower().endswith('.exe')), None)
        if not exe_asset:
            return {'success': False, 'error': 'В последнем релизе Rainmeter на GitHub не найден .exe'}

        dl_dir = os.path.join(os.path.expanduser('~'), 'Downloads')
        if not os.path.isdir(dl_dir):
            dl_dir = tempfile.gettempdir()
        fname = os.path.basename(str(exe_asset.get('name') or 'Rainmeter-Installer.exe'))
        dst = os.path.join(dl_dir, fname)
        tmp = dst + '.tmp'

        dl_req = urllib.request.Request(exe_asset['browser_download_url'], headers={'User-Agent': f'tbr-pro/{cur_ver}'})
        with urllib.request.urlopen(dl_req, timeout=60.0) as r, open(tmp, 'wb') as out:
            shutil.copyfileobj(r, out, length=65536)
        os.replace(tmp, dst)
        return {'success': True, 'path': dst, 'version': str(rel.get('tag_name') or ''), 'filename': fname}
    except Exception as e:
        write_error_log('download_rainmeter_installer', e)
        return {'success': False, 'error': f'Ошибка загрузки Rainmeter: {e}'}


def launch_rainmeter_installer(exe_path):
    if os.name != 'nt':
        return False, 'Доступно только на Windows'
    ap = os.path.abspath(str(exe_path or '').strip())
    base = os.path.basename(ap).lower()
    if not os.path.isfile(ap) or not (base.startswith('rainmeter') and base.endswith('.exe')):
        return False, 'Файл установщика Rainmeter не найден'
    try:
        os.startfile(ap)
        return True, f'Запущен установщик {os.path.basename(ap)}'
    except Exception as e:
        return False, str(e)


def refresh_rainmeter_cli(rm_exe):
    if os.name != 'nt' or not rm_exe or not os.path.isfile(rm_exe) or not is_rainmeter_running():
        return False
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run([rm_exe, '!RefreshApp'], timeout=3.0, creationflags=flags)
        time.sleep(0.35)
        subprocess.Popen([rm_exe, '!ActivateConfig', 'tbrPRO', 'tbrPRO.ini'], creationflags=flags)
        return True
    except Exception:
        return False
```

#### `core/rainmeter_templates.py`
```python
# core/rainmeter_templates.py


def wp_child(name, key, default_val='0.0', max_val=None):
    lines = [
        f"[{name}]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]",
        f"RegExp=(?m)^{key}=([^\\r\\n]*)", "StringIndex=1", "StringIndex2=1",
        f'Substitute="":"{default_val}"', "Group=DesktopData",
    ]
    if max_val is not None:
        lines += ["MinValue=0", f"MaxValue={max_val}"]
    return lines


def build_chart1_block(c, sp_suf, cap_def, unit_lbl, up_rgb, dl_rgb, y, line_h):
    max_num = max(0.1, float(cap_def or 100.0))
    lines = (
        wp_child("MeasureUp", f"up_{sp_suf}", "0.0", max_val=max_num)
        + wp_child("MeasureDl", f"dl_{sp_suf}", "0.0", max_val=max_num)
    )
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureUp",
            "X=#Pad#", f"Y={y}", f"Text=UP: %1 {unit_lbl}", f"FontColor={up_rgb},255", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureDl",
            "X=(#SkinW#-#Pad#)", f"Y={y}", "StringAlign=Right", f"Text=DL: %1 {unit_lbl}", f"FontColor={dl_rgb},255",
        ]
        y += line_h + 6

    if c.get('show_graph', True):
        gh = int(c.get('graph_height', 56))
        lines += [
            "[MeterGraphBg]", "Meter=Shape", "X=#Pad#", f"Y={y}",
            "Shape=Rectangle 0,0,(#SkinW#-#Pad#*2),#GraphH#,4 | Fill Color 0,0,0,75 | StrokeWidth 0"
        ]
        if c.get('graph_grid', True):
            lines += [
                "Shape2=Line 0,(#GraphH#*0.25),(#SkinW#-#Pad#*2),(#GraphH#*0.25) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                "Shape3=Line 0,(#GraphH#*0.50),(#SkinW#-#Pad#*2),(#GraphH#*0.50) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                "Shape4=Line 0,(#GraphH#*0.75),(#SkinW#-#Pad#*2),(#GraphH#*0.75) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            ]
        lines += ["[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp"]
        if c.get('graph_mode', 'up_dl') == 'up_dl':
            lines += ["MeasureName2=MeasureDl", "SecondaryColor=#DlGraphCol#", "BothColor=#BothGraphCol#"]
        lines += ["X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]
        y += gh + 8

    return lines, y


def build_chart2_block(c, skin_w, pad, fs, small_h, y):
    if not c.get('show_24h_bars', True):
        return [], y
    plot_w = skin_w - pad * 2
    slot_w = max(6, plot_w // 24)
    bar_w = max(4, slot_w - 2)
    h24 = int(c.get('graph_24h_height', 40))

    lines = wp_child("MeasureHMax", "h_max_gb", "0.0") + [
        "[Meter24hLabel]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureHMax", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        "Text=Отдача за 24 часа (пик %1 GiB/ч)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}"
    ]
    y += small_h + 4
    for i in range(24):
        lines += wp_child(f"MeasureH{i}", f"h{i}", "0.0", max_val=100.0) + [
            f"[MeterH{i}]", "Meter=Bar", f"MeasureName=MeasureH{i}",
            f"X={pad + i * slot_w}", f"Y={y}",
            f"W={bar_w}", f"H={h24}", "BarOrientation=Vertical", "BarColor=#Bar24hCol#", "SolidColor=255,255,255,22"
        ]
    y += h24 + 8
    return lines, y


def build_chart3_block(c, fs, small_h, line_h, cap_mbps, y):
    lines = []
    if c.get('show_channel_bar', True):
        lines += wp_child("MeasureChanPct", "channel_pct", "0.0", max_val=100.0) + [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            f"Text=Канал: %1% (потолок {int(cap_mbps)} Мбит/с)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
        ]
        y += small_h + 3
        lines += [
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=5",
            "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]
        y += 5 + 7

    if c.get('show_disk', True):
        lines += (
            wp_child("MeasureDiskPath", "disk_path", "-")
            + wp_child("MeasureDiskFree", "disk_free_gb", "0.0")
            + wp_child("MeasureDiskUsed", "disk_used_pct", "0.0", max_val=100.0)
            + [
                "[MeterDisk]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree", "MeasureName3=MeasureDiskUsed",
                "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                "Text=Диск %1 своб. %2 GiB (%3% занято)", "FontColor=230,126,34,255",
            ]
        )
        y += line_h + 3
        lines += [
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsed", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=4",
            "BarOrientation=Horizontal", "BarColor=230,126,34,255", "SolidColor=255,255,255,25",
        ]
        y += 4 + 7
    return lines, y


def build_chart4_block(c, fs, small_h, y):
    if not c.get('show_top5', True):
        return [], y
    grp_lbl = {'trackers': 'по трекерам', 'tags': 'по тегам'}.get(c.get('top_group_by', 'torrents'), 'по раздачам')
    lines = wp_child("MeasureTopTotal", "top_total_gb", "0.0") + [
        "[MeterTopTitle]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureTopTotal", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        f"Text=Топ-5 ({grp_lbl}, всего %1 GiB)", "FontColor=#AccCol#", f"FontSize={max(8, fs - 1)}", "FontWeight=700"
    ]
    y += small_h + 5

    for i in range(1, 6):
        lines += (
            wp_child(f"MeasureTop{i}Name", f"top{i}_name", "-")
            + wp_child(f"MeasureTop{i}Gb", f"top{i}_gb", "0.0")
            + wp_child(f"MeasureTop{i}Pct", f"top{i}_pct", "0.0", max_val=100.0)
            + [
                f"[MeterTop{i}Txt]", "Meter=String", "MeterStyle=StyleText",
                f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Gb", f"MeasureName3=MeasureTop{i}Pct",
                "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                f"Text={i}. %1 — %2 GiB (%3%)", f"FontSize={max(8, fs - 1)}", "FontColor=#TxtCol#",
            ]
        )
        y += small_h + 3
        lines += [
            f"[MeterTop{i}Bar]", "Meter=Bar", f"MeasureName=MeasureTop{i}Pct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=3",
            "BarOrientation=Horizontal", "BarColor=#TopBarCol#", "SolidColor=255,255,255,22",
        ]
        y += 3 + 5

    lines += (
        wp_child("MeasureOtherGb", "other_gb", "0.0")
        + wp_child("MeasureOtherPct", "other_pct", "0.0", max_val=100.0)
        + [
            "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureOtherGb", "MeasureName2=MeasureOtherPct",
            "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            "Text=Остальные — %1 GiB (%2%)", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#",
        ]
    )
    y += small_h + 3
    lines += [
        "[MeterOtherBar]", "Meter=Bar", "MeasureName=MeasureOtherPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=3",
        "BarOrientation=Horizontal", "BarColor=149,165,166,200", "SolidColor=255,255,255,20",
    ]
    y += 3 + 5
    return lines, y
```

#### `core/rainmeter_gen.py`
```python
# core/rainmeter_gen.py
import os
import io
import json
import struct
import zipfile
from copy import deepcopy
from utils.config import cfg
from core.version import get_app_version
from core.rainmeter_env import (
    get_rainmeter_skins_dir, find_rainmeter_exe,
    collect_font_bytes, ensure_skin_fonts, refresh_rainmeter_cli
)
from core.rainmeter_templates import (
    wp_child, build_chart1_block, build_chart2_block,
    build_chart3_block, build_chart4_block
)

DEFAULT_RM_CONFIG = {
    'layout': 'radar',
    'speed_unit': 'mbs',
    'show_speed': True,
    'show_graph': True,
    'show_24h_bars': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_top5': True,
    'top_group_by': 'torrents',  # torrents | trackers | tags
    'graph_mode': 'up_dl',
    'graph_height': 56,
    'graph_24h_height': 40,
    'graph_up_color': '#2ECC71',
    'graph_dl_color': '#3498DB',
    'graph_24h_color': '#9B59B6',
    'top_bar_color': '#F39C12',
    'graph_opacity': 75,
    'graph_grid': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',
    'bg_color': '#1A1A20',
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'bg_opacity': 88,
    'frosted_glass': True,
    'border_radius': 12,
    'padding': 12,
    'font_name': 'Segoe UI',
    'font_size': 10,
    'poll_sec': 2,
    'enable_controls': False,
    'server_url': ''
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
    cur['bg_opacity'] = max(0, min(100, int(cur.get('bg_opacity', 88) or 0)))
    cur['graph_opacity'] = max(10, min(100, int(cur.get('graph_opacity', 75) or 75)))
    cur['graph_height'] = max(40, min(120, int(cur.get('graph_height', 56) or 56)))
    cur['graph_24h_height'] = max(25, min(100, int(cur.get('graph_24h_height', 40) or 40)))
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_size'] = max(8, min(18, int(cur.get('font_size', 10) or 10)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    cur['disk_warn_gb'] = max(0, min(10000, int(cur.get('disk_warn_gb', 20) or 0)))
    if cur.get('graph_mode') not in ('up', 'up_dl'):
        cur['graph_mode'] = 'up_dl'
    if cur.get('top_group_by') not in ('torrents', 'trackers', 'tags'):
        cur['top_group_by'] = 'torrents'
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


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
    layout = c['layout'] if c['layout'] in ('compact', 'standard', 'radar') else 'standard'
    is_mbps = (c['speed_unit'] == 'mbps')
    unit_lbl, sp_suf = ('Mbit/s', 'mbps') if is_mbps else ('MiB/s', 'mib')

    w = 270 if layout == 'compact' else (315 if layout == 'standard' else 350)
    pad, rad, fs = int(c['padding']), int(c['border_radius']), int(c['font_size'])
    line_h, small_h = fs + 7, max(8, fs - 1) + 6

    bg_alpha = int(round((int(c['bg_opacity']) / 100.0) * 255))
    gr_alpha = int(round((int(c['graph_opacity']) / 100.0) * 255))
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_def = round(float(cap_mbps), 1) if is_mbps else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    bg_rgb = _rgb_str(_hex_to_rgb_tuple(c['bg_color'], (26, 26, 32)))
    txt_rgb = _rgb_str(_hex_to_rgb_tuple(c['text_color'], (255, 255, 255)))
    acc_rgb = _rgb_str(_hex_to_rgb_tuple(c['accent_color'], (46, 204, 113)))
    up_t = _hex_to_rgb_tuple(c['graph_up_color'], (46, 204, 113))
    dl_t = _hex_to_rgb_tuple(c['graph_dl_color'], (52, 152, 219))
    both_t = ((up_t[0] + dl_t[0]) // 2, (up_t[1] + dl_t[1]) // 2, (up_t[2] + dl_t[2]) // 2)
    h24_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('graph_24h_color'), (155, 89, 182)))
    top_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('top_bar_color'), (243, 156, 18)))

    body = [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c['graph_height'])}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"TopBarCol={top_rgb},220",
        f"PollSec={int(c['poll_sec'])}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        "FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]",
        'OnConnectErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Нет связи с tbr"][!UpdateMeter *][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Ошибка HTTP tbr"][!UpdateMeter *][!Redraw]',
        "", "[StyleText]", "FontFace=#FontName#", "FontSize=#FontSize#", "FontColor=#TxtCol#", "AntiAlias=1",
    ]

    y = pad
    meters = [
        "", "[MeterTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", f"Y={y}",
        f"Text=tbr PRO v{get_app_version()}", "FontColor=#AccCol#", "FontWeight=700", 'LeftMouseUpAction=["#ServerURL#"]',
    ]
    if c.get('show_qb_status', True) and layout != 'compact':
        meters += (
            wp_child("MeasureQbStatus", "qb_status", "waiting")
            + wp_child("MeasureAlertText", "alert_text", "Ожидание...")
            + [
                "[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlertText",
                "X=(#SkinW#-#Pad#)", f"Y={y}", "StringAlign=Right",
                "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
            ]
        )
    y += line_h + 6

    blk1, y = build_chart1_block(c, sp_suf, cap_def, unit_lbl, _rgb_str(up_t), _rgb_str(dl_t), y, line_h)
    blk2, y = build_chart2_block(c, w, pad, fs, small_h, y)
    meters += blk1 + blk2

    if layout != 'compact':
        blk3, y = build_chart3_block(c, fs, small_h, line_h, cap_mbps, y)
        meters += blk3
        if c.get('show_tuner', True):
            meters += (
                wp_child("MeasureTunerName", "tuner_mode_name", "Выключен")
                + wp_child("MeasureTunerSlots", "tuner_slots", "0")
                + [
                    "[MeterTuner]", "Meter=String", "MeterStyle=StyleText",
                    "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots",
                    "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                    "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
                ]
            )
            y += small_h + 7
    elif c.get('show_disk', True):
        blk3, y = build_chart3_block({'show_channel_bar': False, 'show_disk': True}, fs, small_h, line_h, cap_mbps, y)
        meters += blk3

    blk4, y = build_chart4_block(c, fs, small_h, y)
    meters += blk4
    skin_h = max(60, y + pad - 4)

    header = ["[Rainmeter]", "Update=1000", "AccurateText=1", f"SkinWidth={w}", f"SkinHeight={skin_h}"]
    if c.get('frosted_glass'):
        header += ["Blur=1", f"BlurRegion=2,0,0,{w},{skin_h},{rad}"]

    bg_block = [
        "", "[MeterBg]", "Meter=Shape", "X=0", "Y=0",
        f"Shape=Rectangle 1,1,{w - 2},{skin_h - 2},{rad} | Fill Color #BgCol# | StrokeWidth 1 | Stroke Color 255,255,255,30",
    ]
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

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, проверяй `python v`, перезапускай `tbr` и нажимай **«⚡ Установить в Rainmeter»**!  
Теперь виджет жёстко зафиксирован по вычисленной высоте, без единой формулы в `MaxValue`, с `?format=ini&token=...` без редиректов и на чистом нативном `WebParser`. Жду скрин рабочего стола! 🚀