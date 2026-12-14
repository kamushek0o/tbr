# web/routes/win_cache_bp.py
from flask import Blueprint, request, jsonify, g
from core.system.win_cache_api import request_uac_elevation
from core.system.win_cache_ctrl import win_cache_ctrl
from core.system.updater import trigger_shutdown_and_exit
from core.ops.app_state_db import app_state_db

win_cache_bp = Blueprint('win_cache_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


def _json_dict():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


@win_cache_bp.route('/api/win_cache/status')
def api_win_cache_status():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify(win_cache_ctrl.get_status())


@win_cache_bp.route('/api/win_cache/settings', methods=['POST'])
def api_win_cache_settings():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = _json_dict()
    try:
        saved = win_cache_ctrl.save_settings(d)
        return jsonify({'success': True, 'settings': saved})
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'error': f'Некорректные значения: {e}'}), 400


@win_cache_bp.route('/api/win_cache/clean', methods=['POST'])
def api_win_cache_clean():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = _json_dict()
    override_flush = d.get('flush_modified') if 'flush_modified' in d else None
    override_paged = d.get('flush_paged_pool') if 'flush_paged_pool' in d else None
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg, res = win_cache_ctrl.execute_clean(trigger_type='manual', details='Ручная очистка из панели', actor=actor, override_flush=override_flush, override_paged=override_paged)
    return jsonify({'success': ok, 'message': msg, 'result': res, 'status': win_cache_ctrl.get_status()}), (200 if ok else 400)


@win_cache_bp.route('/api/win_cache/elevate', methods=['POST'])
def api_win_cache_elevate():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, msg = request_uac_elevation()
    if ok:
        app_state_db.add_audit_event('system', 'Перезапуск с правами Администратора (UAC)', msg, actor='admin')
        trigger_shutdown_and_exit(delay_sec=0.8)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)
