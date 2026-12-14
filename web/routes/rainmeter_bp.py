# web/routes/rainmeter_bp.py
import os
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from utils.config import cfg
from core.rainmeter.desktop_snapshot import (
    get_desktop_snapshot, get_preview_snapshot,
    invalidate_desktop_cache, format_desktop_kv
)
from core.auth.profiles_db import profiles_db
from core.rainmeter.rainmeter_fonts import list_available_fonts, ensure_skin_fonts
from core.rainmeter.rainmeter_presets import list_rm_presets, save_rm_preset, delete_rm_preset, get_rm_preset
from core.rainmeter.rainmeter_env import (
    check_rainmeter_env, download_rainmeter_installer,
    launch_rainmeter_installer
)
from core.rainmeter.rainmeter_gen import (
    get_saved_rm_config, save_rm_config,
    install_rainmeter_local, build_rmskin_bytes
)
from core.ops.app_state_db import app_state_db

rainmeter_bp = Blueprint('rainmeter_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


def _get_safe_viewer_token():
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
    if u and not u.startswith(('http://', 'https://')):
        u = 'http://' + u.lstrip('/')
    if not u:
        if prefer_local:
            port = cfg.getint('Web_Port', 5000)
            return f"http://127.0.0.1:{port}"
        u = request.host_url.rstrip('/')
    return u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')


@rainmeter_bp.route('/api/widget/desktop')
def api_widget_desktop():
    top_period = request.args.get('top_period')
    top_group = request.args.get('top_group_by')
    scale_24h = request.args.get('scale_24h')
    scale_top = request.args.get('scale_top')
    if any(x is not None for x in (top_period, top_group, scale_24h, scale_top)):
        snap = get_preview_snapshot(top_group, top_period, scale_24h, scale_top)
    else:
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
        'viewer_profile_name': viewer_name,
        'fonts': list_available_fonts(),
        'presets': list_rm_presets()
    })


@rainmeter_bp.route('/api/rainmeter/config', methods=['POST'])
def api_rainmeter_config():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    try:
        saved = save_rm_config(d, strict=True)
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'error': f'Некорректные параметры: {e}'}), 400
    invalidate_desktop_cache()
    get_preview_snapshot(
        saved.get('top_group_by'), saved.get('top_period'),
        saved.get('scale_24h'), saved.get('scale_top'), update_snapshot=True
    )
    env = check_rainmeter_env()
    if env.get('local_supported') and env.get('skin_installed'):
        token, _ = _get_safe_viewer_token()
        install_rainmeter_local(saved, _resolve_server_url(saved, prefer_local=True), token)
    return jsonify({'success': True, 'config': saved})


@rainmeter_bp.route('/api/rainmeter/prepare', methods=['POST'])
def api_rainmeter_prepare():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    env = check_rainmeter_env()
    if not env.get('local_supported'):
        return jsonify({'success': False, 'env': env, 'error': env.get('message')})

    rm_cfg = get_saved_rm_config()
    d = request.get_json(silent=True) or {}
    font_name = str(d.get('font_name') or rm_cfg.get('font_name') or 'Segoe UI').strip()
    actions, downloaded = [], None
    if env.get('skins_dir'):
        tbr_dir = os.path.join(env['skins_dir'], 'tbrPRO')
        ok_f, msg_f = ensure_skin_fonts(tbr_dir, font_name)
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
    try:
        rm_cfg = save_rm_config(d, strict=True) if d else get_saved_rm_config()
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'error': f'Некорректные параметры: {e}'}), 400
    invalidate_desktop_cache()
    get_preview_snapshot(
        rm_cfg.get('top_group_by'), rm_cfg.get('top_period'),
        rm_cfg.get('scale_24h'), rm_cfg.get('scale_top'), update_snapshot=True
    )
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


@rainmeter_bp.route('/api/rainmeter/presets', methods=['GET', 'POST'])
def api_rainmeter_presets():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    if request.method == 'GET':
        return jsonify({'presets': list_rm_presets()})
    d = request.get_json(silent=True) or {}
    pid = save_rm_preset(d.get('name', 'Пресет виджета'), d.get('config') or get_saved_rm_config())
    return jsonify({'success': bool(pid), 'id': pid, 'presets': list_rm_presets()})


@rainmeter_bp.route('/api/rainmeter/presets/load', methods=['POST'])
def api_rainmeter_presets_load():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    try:
        pid = int((request.get_json(silent=True) or {}).get('id', 0))
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректный ID пресета'}), 400
    p = get_rm_preset(pid)
    if not p:
        return jsonify({'success': False, 'error': 'Пресет не найден'}), 404
    saved = save_rm_config(p['config'])
    invalidate_desktop_cache()
    get_preview_snapshot(
        saved.get('top_group_by'), saved.get('top_period'),
        saved.get('scale_24h'), saved.get('scale_top'), update_snapshot=True
    )
    return jsonify({'success': True, 'config': saved})


@rainmeter_bp.route('/api/rainmeter/presets/delete', methods=['POST'])
def api_rainmeter_presets_delete():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    try:
        pid = int((request.get_json(silent=True) or {}).get('id', 0))
    except (ValueError, TypeError):
        return jsonify({'success': False, 'error': 'Некорректный ID пресета'}), 400
    ok = delete_rm_preset(pid)
    return jsonify({'success': ok, 'presets': list_rm_presets()})
