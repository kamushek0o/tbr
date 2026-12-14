# VREIFY_PROJECT.PY
import os
import sys

REQUIRED_FILES = [
    "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "tests_smoke.py", "publish.py",
    "core/system/version.py", "core/auth/ui_defaults.py", "core/ops/app_state_db.py", "core/system/updater.py",
    "core/autopilot/keep_awake.py", "core/autopilot/reliability.py", "core/qb/disaster_recovery.py",
    "core/qb/torrent_diff.py", "core/ops/orphan_scanner.py", "core/auth/private_vault.py",
    "core/autopilot/smart_timers.py", "core/autopilot/dnd_digest.py", "core/autopilot/smart_tagging.py",
    "core/ops/torrent_targets.py", "core/ops/tracker_inspector.py", "core/analytics/health_score.py",
    "core/analytics/analytics_insights.py", "core/analytics/records_service.py", "core/analytics/achievements.py",
    "core/ops/disk_monitor.py", "core/auth/sessions.py", "core/qb/soft_trash.py",
    "core/system/config_vault.py", "core/system/env_doctor.py", "core/auth/profiles_auth.py",
    "core/qb/qb_actions.py", "core/autopilot/automation_db.py", "core/autopilot/automation_eval.py", "core/analytics/history_queries.py",
    "core/tuner/tuner_presets.py", "core/tuner/tuner_migrations.py", "core/tuner/tuner_db.py", "core/tuner/tuner_math.py",
    "core/tuner/tuner_disk_win.py", "core/tuner/tuner_telemetry.py", "core/tuner/tuner_switcher.py", "core/tuner/tuner_engine.py",
    "core/system/win_uac.py", "core/system/win_cache_api.py", "core/system/win_cache_ctrl.py", "core/autopilot/turbo_recheck.py",
    "core/rainmeter/desktop_metrics.py", "core/rainmeter/desktop_snapshot.py",
    "core/rainmeter/rainmeter_env.py", "core/rainmeter/rainmeter_fonts.py",
    "core/rainmeter/rainmeter_presets.py", "core/rainmeter/rainmeter_templates.py", "core/rainmeter/rainmeter_gen.py",
    "core/ops/hygiene_trackers.py", "core/ops/hygiene_disk.py", "core/ops/torrent_archiver.py",
    "core/ops/tracker_replacer.py", "core/ops/batch_relocate.py", "core/ops/path_remapper.py",
    "core/qb/network_tools.py", "core/autopilot/webhooks_bundler.py", "core/ops/undo_presets.py",
    "core/ops/preflight_inbox.py", "core/autopilot/autopilot_extras.py", "core/ops/saved_views.py",
    "core/analytics/deep_analytics.py", "core/analytics/swarm_analytics.py", "core/analytics/wrapped_service.py",
    "core/ops/lineage_notes_events.py", "core/ops/file_fts_index.py",
    "core/ops/hdd_smart_queue.py", "core/ops/rss_dedup.py", "core/ops/mediainfo_lite.py",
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
    "web/static/inbox_views_ui.js", "web/static/phase3_ui.js", "web/static/phase4_ui.js",
    "web/static/hardcore_ui.js", "web/static/torrents_merger.js", "web/static/analytics_charts_render.js",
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
