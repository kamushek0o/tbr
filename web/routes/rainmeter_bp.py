# web/routes/rainmeter_bp.py
import os
import json
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from core.desktop_snapshot import get_desktop_snapshot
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
    if u.startswith(('http://', 'https://')):
        return u
    return request.host_url.rstrip('/')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    """Плоский JSON-эндпоинт для Rainmeter WebParser + Histogram: читает строго из RAM."""
    snap = get_desktop_snapshot()
    ordered_keys = (
        'qb_status', 'up_mbs', 'dl_mbs', 'up_mbps', 'dl_mbps',
        'channel_cap_mbs', 'channel_cap_mbps', 'channel_pct',
        'disk_path', 'disk_free_gb', 'disk_used_pct', 'tuner_mode_name',
        'tuner_slots', 'alert_text', 'top1_name', 'top1_mbs', 'top1_mbps',
        'top2_name', 'top2_mbs', 'top2_mbps', 'top3_name', 'top3_mbs', 'top3_mbps',
        'up_speed_mbs', 'dl_speed_mbs', 'up_speed_mbps', 'dl_speed_mbps',
        'qb_port', 'disk_total_gb', 'disk_free_pct', 'tuner_mode', 'alert_level', 'updated_ts'
    )
    ordered = {k: snap.get(k) for k in ordered_keys}
    return Response(json.dumps(ordered, ensure_ascii=False), mimetype='application/json', headers={'Cache-Control': 'no-store'})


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
