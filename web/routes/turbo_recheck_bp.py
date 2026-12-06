# web/routes/turbo_recheck_bp.py
from flask import Blueprint, request, jsonify, g
from core.autopilot.turbo_recheck import turbo_recheck_ctrl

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
