Скриншот всё объяснил за секунду: в `input_file_2.txt` я вырезал мёртвый дубль `ensure_skin_fonts` из `core/rainmeter_env.py`, а **`web/routes/rainmeter_bp.py`** на строке 13 всё ещё импортировал его оттуда вместо `core.rainmeter_fonts`! Поэтому `.exe` упал при запуске.

А идею с распилом `core/` поддерживаю на 100% — **85 файлов в одной плоской папке** уже превратились в свалку. Сделал атомарный скрипт **`refactor_core.py`**, который разложит весь `core/` по 8 тематическим подпакетам (`analytics/`, `auth/`, `autopilot/`, `ops/`, `qb/`, `rainmeter/`, `system/`, `tuner/`), сам поправит импорты во всём проекте (включая `v`, `tests_smoke.py` и глубину пути к `VERSION` в `version.py`) и снесёт 2 пустые заглушки (`automation_rules.py`, `digest_service.py`).

### План
1. Починить импорт `ensure_skin_fonts` в `web/routes/rainmeter_bp.py` (плюс защита `int(id)` в пресетах).
2. Добавить скрипт `refactor_core.py` с режимами `--dry-run` и боевым переносом (через `git mv` / `shutil.move`, идемпотентный).
3. Прогнать сначала фикс `rainmeter_bp.py`, затем `python refactor_core.py --dry-run` → `python refactor_core.py` → `python v && python tests_smoke.py` → пересобрать `.exe`.

---

#### `web/routes/rainmeter_bp.py`
```python
# web/routes/rainmeter_bp.py
import os
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from utils.config import cfg
from core.desktop_snapshot import (
    get_desktop_snapshot, get_preview_snapshot,
    invalidate_desktop_cache, format_desktop_kv
)
from core.profiles_db import profiles_db
from core.rainmeter_fonts import list_available_fonts, ensure_skin_fonts
from core.rainmeter_presets import list_rm_presets, save_rm_preset, delete_rm_preset, get_rm_preset
from core.rainmeter_env import (
    check_rainmeter_env, download_rainmeter_installer,
    launch_rainmeter_installer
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
    saved = save_rm_config(d)
    invalidate_desktop_cache()
    get_preview_snapshot(
        saved.get('top_group_by'), saved.get('top_period'),
        saved.get('scale_24h'), saved.get('scale_top')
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
    actions, downloaded = [], None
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
    invalidate_desktop_cache()
    get_preview_snapshot(
        rm_cfg.get('top_group_by'), rm_cfg.get('top_period'),
        rm_cfg.get('scale_24h'), rm_cfg.get('scale_top')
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
        saved.get('scale_24h'), saved.get('scale_top')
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
```

#### `refactor_core.py`
```python
#!/usr/bin/env python3
"""
Безопасный рефакторинг папки core/ по тематическим подпакетам:
  core/analytics/, core/auth/, core/autopilot/, core/ops/,
  core/qb/, core/rainmeter/, core/system/, core/tuner/
Автоматически переносит файлы (через git mv или shutil.move),
создаёт __init__.py, удаляет пустые заглушки и обновляет все импорты.

Использование:
    python refactor_core.py --dry-run   # предпросмотр без изменений
    python refactor_core.py             # выполнить перенос
"""
import re
import sys
import shutil
import subprocess
from pathlib import Path

MOVE_MAP = {
    "tuner_presets": "tuner", "tuner_migrations": "tuner", "tuner_db": "tuner",
    "tuner_math": "tuner", "tuner_telemetry": "tuner", "tuner_switcher": "tuner", "tuner_engine": "tuner",
    "desktop_metrics": "rainmeter", "desktop_snapshot": "rainmeter",
    "rainmeter_env": "rainmeter", "rainmeter_fonts": "rainmeter", "rainmeter_presets": "rainmeter",
    "rainmeter_templates": "rainmeter", "rainmeter_gen": "rainmeter",
    "version": "system", "updater": "system", "single_instance": "system",
    "autostart": "system", "backup_manager": "system", "config_vault": "system",
    "env_doctor": "system", "win_cache_api": "system", "win_cache_ctrl": "system",
    "ui_defaults": "auth", "profiles_auth": "auth", "profiles_db": "auth",
    "sessions": "auth", "private_vault": "auth",
    "qb_process": "qb", "qb_actions": "qb", "qb_api": "qb",
    "torrent_parser": "qb", "torrent_diff": "qb", "fastresume_merger": "qb",
    "soft_trash": "qb", "disaster_recovery": "qb", "network_tools": "qb",
    "automation_eval": "autopilot", "automation_db": "autopilot", "automation": "autopilot",
    "notifiers": "autopilot", "system_alerts": "autopilot", "dnd_digest": "autopilot",
    "smart_timers": "autopilot", "smart_tagging": "autopilot", "autopilot_extras": "autopilot",
    "webhooks_bundler": "autopilot", "turbo_recheck": "autopilot",
    "keep_awake": "autopilot", "reliability": "autopilot",
    "history_migrations": "analytics", "history_queries": "analytics", "history_db": "analytics",
    "scheduler": "analytics", "forecaster": "analytics", "summary_tracker": "analytics",
    "records_service": "analytics", "analytics_insights": "analytics", "deep_analytics": "analytics",
    "swarm_analytics": "analytics", "wrapped_service": "analytics", "widget_service": "analytics",
    "health_score": "analytics", "achievements": "analytics",
    "app_state_db": "ops", "disk_monitor": "ops", "orphan_scanner": "ops",
    "hygiene_trackers": "ops", "hygiene_disk": "ops", "torrent_archiver": "ops",
    "tracker_inspector": "ops", "tracker_replacer": "ops", "batch_relocate": "ops",
    "path_remapper": "ops", "undo_presets": "ops", "preflight_inbox": "ops",
    "saved_views": "ops", "torrent_targets": "ops", "lineage_notes_events": "ops",
    "file_fts_index": "ops", "hdd_smart_queue": "ops", "rss_dedup": "ops", "mediainfo_lite": "ops",
}

DEAD_EMPTY_FILES = {"core/automation_rules.py", "core/digest_service.py"}

NAMES_ALT = "|".join(sorted(MOVE_MAP.keys(), key=len, reverse=True))
MOD_RE = re.compile(rf"\bcore\.({NAMES_ALT})\b")
PATH_RE = re.compile(rf"\bcore/({NAMES_ALT})\.py\b")


def _move_file(root: Path, src: Path, dst: Path, use_git: bool):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if use_git:
        res = subprocess.run(["git", "mv", str(src.relative_to(root)), str(dst.relative_to(root))], cwd=root, capture_output=True)
        if res.returncode == 0:
            return
    shutil.move(str(src), str(dst))


def _remove_file(root: Path, src: Path, use_git: bool):
    if use_git:
        res = subprocess.run(["git", "rm", "-f", str(src.relative_to(root))], cwd=root, capture_output=True)
        if res.returncode == 0:
            return
    src.unlink(missing_ok=True)


def run_refactor(dry_run: bool = False):
    root = Path.cwd()
    use_git = (root / ".git").is_dir() and shutil.which("git") is not None

    moved = 0
    for mod, pkg in sorted(MOVE_MAP.items()):
        src = root / "core" / f"{mod}.py"
        dst = root / "core" / pkg / f"{mod}.py"
        if src.is_file():
            print(f"{'[DRY] ' if dry_run else ''}MOVE: {src.relative_to(root)} -> {dst.relative_to(root)}")
            if not dry_run:
                _move_file(root, src, dst, use_git)
            moved += 1
        elif not dst.is_file():
            print(f"⚠️ Не найден: {src.relative_to(root)}")

    for pkg in sorted(set(MOVE_MAP.values())):
        init_f = root / "core" / pkg / "__init__.py"
        if not init_f.exists():
            print(f"{'[DRY] ' if dry_run else ''}INIT: {init_f.relative_to(root)}")
            if not dry_run:
                init_f.parent.mkdir(parents=True, exist_ok=True)
                init_f.write_text("", encoding="utf-8")

    for dead_rel in sorted(DEAD_EMPTY_FILES):
        dead_p = root / dead_rel
        if dead_p.is_file() and dead_p.stat().st_size <= 8:
            print(f"{'[DRY] ' if dry_run else ''}DEL : {dead_rel}")
            if not dry_run:
                _remove_file(root, dead_p, use_git)

    targets = [
        p for p in root.rglob("*.py")
        if ".git" not in p.parts and "build" not in p.parts and "dist" not in p.parts
        and "__pycache__" not in p.parts and p.name != "refactor_core.py"
    ]
    v_file = root / "v"
    if v_file.is_file():
        targets.append(v_file)

    updated = 0
    for fpath in targets:
        orig = fpath.read_text(encoding="utf-8", errors="replace")
        new_txt = MOD_RE.sub(lambda m: f"core.{MOVE_MAP[m.group(1)]}.{m.group(1)}", orig)
        new_txt = PATH_RE.sub(lambda m: f"core/{MOVE_MAP[m.group(1)]}/{m.group(1)}.py", new_txt)

        if fpath.name == "version.py" and ("system" in fpath.parts or not dry_run):
            old_depth = "os.path.dirname(os.path.dirname(os.path.abspath(__file__)))"
            new_depth = "os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))"
            if old_depth in new_txt and new_depth not in new_txt:
                new_txt = new_txt.replace(old_depth, new_depth)

        if new_txt != orig:
            print(f"{'[DRY] ' if dry_run else ''}UPD : {fpath.relative_to(root)}")
            if not dry_run:
                fpath.write_text(new_txt, encoding="utf-8")
            updated += 1

    print(f"\n📊 {'[DRY-RUN] ' if dry_run else ''}Перенесено: {moved} | Обновлено импортов/путей в файлах: {updated}")


if __name__ == "__main__":
    run_refactor(dry_run=("--dry-run" in sys.argv[1:]))
```

---

После наката патча запускай:
```bash
python refactor_core.py --dry-run
python refactor_core.py
python v && python tests_smoke.py
```
И пересобирай `build.bat` (он сам сносит старые `build/` и `dist/` перед сборкой, так что старые хвосты в `_internal\core\` не останутся). 🚀