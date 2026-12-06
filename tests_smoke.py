#!/usr/bin/env python3
"""Быстрый набор смоук-тестов для tbr PRO (патчер, Rainmeter, WinCache, Flask API)."""


def test_patcher():
    import apply_patch
    assert apply_patch.run_self_test() == 0


def test_desktop_snapshot_and_kv():
    from core.desktop_snapshot import format_desktop_kv, get_desktop_snapshot, _compute_top10_cached
    kv = format_desktop_kv({'a': None, 'b': 'null', 'c': '', 'd': 12.5, 'e': 'line1\nline2'})
    assert 'a=-' in kv and 'b=-' in kv and 'c=-' in kv and 'd=12.5' in kv and 'e=line1 line2' in kv

    snap = get_desktop_snapshot()
    for i in range(1, 11):
        assert f'top{i}_name' in snap and f'top{i}_norm' in snap
    for h in range(24):
        assert f'h{h}' in snap

    fake_live = {
        'a' * 40: {'name': 'Huge 2TB', 'uploaded': 2 * 1024 ** 4, 'tracker': 'http://tr1.org', 'tags': ''},
        'b' * 40: {'name': 'Small 50GB', 'uploaded': 50 * 1024 ** 3, 'tracker': 'http://tr2.org', 'tags': ''},
    }
    res_log = _compute_top10_cached(fake_live, 'torrents', 'all', scale_top='log10')
    assert res_log['top1_norm'] == 100.0 and res_log['top2_norm'] > 80.0, f"log10 failed: {res_log}"
    assert res_log['top2_gb'] == 50.0


def test_rainmeter_ini_generation():
    from core.rainmeter_gen import generate_rainmeter_ini, DEFAULT_RM_CONFIG
    cfg_1 = dict(DEFAULT_RM_CONFIG, top_n=7, top_period='7d', scale_top='log10', bg_gradient=True, columns=1)
    ini_1 = generate_rainmeter_ini(cfg_1, 'http://0.0.0.0:5000', 'tbr_api_test')
    assert 'ServerURL=http://127.0.0.1:5000' in ini_1
    assert 'ApiToken=tbr_api_test' in ini_1
    assert 'URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#' in ini_1
    assert '0.0.0.0' not in ini_1 and 'ParseKV.lua' not in ini_1 and 'CURRENTCONFIGHEIGHT' not in ini_1
    assert 'Skin ":Нет"' not in ini_1 and 'Fill LinearGradient MyBgGrad' in ini_1
    assert '[MeasureTop7Name]' in ini_1 and '[MeasureTop8Name]' not in ini_1

    cfg_2 = dict(DEFAULT_RM_CONFIG, columns=2, skin_width=560)
    ini_2 = generate_rainmeter_ini(cfg_2, 'http://127.0.0.1:5000', 'tok')
    assert 'SkinWidth=560' in ini_2


def test_win_cache_safety():
    import patcher_gui  # noqa: F401
    from core.win_cache_api import get_memory_breakdown, purge_windows_cache, request_uac_elevation, IS_WINDOWS
    mem = get_memory_breakdown()
    assert isinstance(mem, dict) and 'free_mb' in mem and 'standby_mb' in mem
    if not IS_WINDOWS:
        ok, _, _ = purge_windows_cache()
        assert ok is False
        ok_uac, _ = request_uac_elevation()
        assert ok_uac is False


def test_flask_endpoints():
    from web.app import app
    from core.profiles_db import profiles_db
    prev_exposed = app.config.get('IS_EXPOSED', False)
    app.config['IS_EXPOSED'] = True
    try:
        cl = app.test_client()
        r_bad = cl.get('/api/widget/desktop?format=ini&token=invalid_token_123')
        assert r_bad.status_code == 401, f"Expected 401 on bad token, got {r_bad.status_code}"

        viewer = next((p for p in profiles_db.list_profiles() if p.get('role') == 'viewer' and p.get('api_token')), None)
        if viewer:
            tok = viewer['api_token']
            r_ok = cl.get(f'/api/widget/desktop?format=ini&token={tok}')
            assert r_ok.status_code == 200 and 'qb_status=' in r_ok.get_data(as_text=True)
            assert cl.get('/api/win_cache/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
            assert cl.get('/api/rainmeter/status', headers={'Authorization': f'Bearer {tok}'}).status_code == 403
    finally:
        app.config['IS_EXPOSED'] = prev_exposed


def main():
def test_turbo_recheck_logic():
    from core.turbo_recheck import turbo_recheck_ctrl, INACTIVE_STATES
    prev = turbo_recheck_ctrl.get_state()
    try:
        assert isinstance(prev, dict) and 'is_active' in prev and 'cooldown_sec' in prev
        assert 'pausedup' in INACTIVE_STATES
        turbo_recheck_ctrl.save_settings(enabled=1, scope_mode='SAME_DISK', cooldown_sec=15, pause_checked_on_finish=1)
        st2 = turbo_recheck_ctrl.get_state()
        assert st2['enabled'] == 1 and st2['scope_mode'] == 'SAME_DISK' and st2['cooldown_sec'] == 15 and st2['pause_checked_on_finish'] == 1
    finally:
        turbo_recheck_ctrl.save_settings(
            enabled=prev.get('enabled', 1),
            scope_mode=prev.get('scope_mode', 'ALL'),
            cooldown_sec=prev.get('cooldown_sec', 10),
            pause_checked_on_finish=prev.get('pause_checked_on_finish', 1)
        )


def main():
    tests = [
        ("apply_patch --self-test", test_patcher),
        ("desktop_snapshot + log10 + format=ini", test_desktop_snapshot_and_kv),
        ("rainmeter_gen (1-col & 2-col INI)", test_rainmeter_ini_generation),
        ("win_cache cross-platform safety", test_win_cache_safety),
        ("turbo_recheck controller & state", test_turbo_recheck_logic),
        ("Flask API & RBAC (401/403/200)", test_flask_endpoints),
    ]
    for name, fn in tests:
        fn()
        print(f"✅ [PASS] {name}")
    print("\n🎉 Все смоук-тесты пройдены без ошибок!")


if __name__ == '__main__':
    main()
