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
