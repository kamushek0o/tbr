#!/usr/bin/env python3
"""
tbr PRO — Модульный контекстный сборщик и AI-Штурман (Smart Intent Router).
Читает правила из .gitignore (с белым списком для publish.bat), режет проект на 6 доменов
и ловит новые файлы вне карты.

Использование:
    python d                          # собрать/обновить все 6 срезов в папку dumps/
    python d "почему полоски пустые" # мгновенный компас: скажет номер чата без записи на диск
    python d "вопрос" -u             # сказать номер чата + обновить дамп этого домена на диске
    python d tuner                    # вручную пересобрать срез одного домена
    python d --all                    # собрать единый общий project_dump.txt
"""
import os
import re
import sys
import fnmatch
import subprocess
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
DUMPS_DIR = ROOT / "dumps"
HEADER_DOCS = [ROOT / "INSTRUCTIONS.md", ROOT / "ARCHITECTURE.md"]

FORCE_INCLUDE = {"publish.bat"}

IGNORE_DIRS = {
    ".git", "__pycache__", "build", "dist", ".idea", ".vscode",
    ".venv", "venv", "env", "node_modules", "ideaforge", "dumps",
    "logs", "_tbr_trash", ".gradle", "fonts_cache", "torrent_archive",
    "fastresume_snapshots", "qb_config_vault", "manifests", "_restore_pending",
    "_test_data", "_test_bt",
}

IGNORE_FILES = {
    "project_dump.txt", "patch.md", "d", "dump", "dump_project.py",
    "README.md", "README_RU.md", "RELEASE_NOTES.md", "refactor_core.py", ".gitignore",
}

IGNORE_EXTENSIONS = {
    ".exe", ".apk", ".aab", ".zip", ".rar", ".7z", ".tar", ".gz",
    ".db", ".sqlite", ".sqlite3", ".wal", ".shm",
    ".png", ".jpg", ".jpeg", ".ico", ".webp", ".gif", ".svg",
    ".ttf", ".otf", ".woff", ".woff2",
    ".keystore", ".jks", ".pyc", ".pyo", ".pyd", ".jar",
    ".dll", ".so", ".dylib", ".bin", ".dat", ".class", ".dex",
    ".spec", ".log", ".tmp", ".bak",
}

DOMAIN_MAP = {
    "core": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "main.py", "v", "tests_smoke.py",
        "apply_patch.py", "patcher_gui.py", "publish.py", "publish.bat", "build.bat",
        "Dockerfile", "requirements.txt", ".github/workflows/*.yml",
        "utils/", "gui/", "core/__init__.py", "core/system/", "core/auth/",
        "web/__init__.py", "web/app.py", "web/security.py", "web/errors.py", "web/routes/__init__.py",
        "web/routes/system*.py", "web/routes/settings*.py", "web/routes/profiles*.py",
        "web/static/common*.js", "web/static/settings*.js", "web/static/profiles*.js",
        "web/static/customizer*.js", "web/static/i18n*.js", "web/static/style.css",
        "web/templates/index.html", "web/templates/login.html", "web/templates/invite.html",
        "web/templates/error.html", "web/templates/partials/modal*.html",
    ],
    "tuner": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "core/tuner/",
        "core/system/win_cache*.py", "core/system/win_uac.py",
        "web/routes/tuner*.py", "web/routes/win_cache*.py",
        "web/static/tuner*.js", "web/static/win_cache*.js",
        "web/templates/partials/tab_tuner*.html", "web/templates/partials/tab_win_cache*.html",
    ],
    "rainmeter": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "core/rainmeter/",
        "web/routes/rainmeter*.py", "web/static/rainmeter*.js",
        "web/templates/partials/tab_rainmeter*.html",
    ],
    "analytics": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "core/analytics/", "core/auth/ui_defaults.py",
        "web/routes/*analytics*.py", "web/routes/insights*.py", "web/routes/widget*.py",
        "web/static/summary*.js", "web/static/analytics*.js", "web/static/smart_calc*.js", "web/static/social*.js", "web/static/phase4*.js",
        "web/templates/kiosk.html", "web/templates/partials/tab_analytics*.html",
    ],
    "autopilot": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "core/autopilot/",
        "web/routes/automation*.py", "web/routes/timers*.py", "web/routes/turbo_recheck*.py",
        "web/static/automation*.js", "web/static/timers*.js", "web/static/turbo_recheck*.js",
        "web/templates/partials/tab_auto*.html",
    ],
    "ops": [
        "VERSION", "INSTRUCTIONS.md", "ARCHITECTURE.md", "core/qb/", "core/ops/",
        "web/routes/torrents*.py", "web/routes/merger*.py", "web/routes/tools*.py",
        "web/routes/safety*.py", "web/routes/hygiene*.py", "web/routes/batch*.py", "web/routes/net_ops*.py",
        "web/routes/inbox*.py", "web/routes/ux*.py", "web/routes/hardcore*.py", "web/routes/social*.py",
        "web/static/torrents*.js", "web/static/merger*.js", "web/static/hygiene*.js",
        "web/static/inbox*.js", "web/static/net_ops*.js", "web/static/phase3*.js",
        "web/static/hardcore*.js", "web/static/palette*.js", "web/static/safety*.js", "web/static/system_tools*.js",
        "web/templates/partials/tab_tools*.html", "web/templates/partials/tab_hygiene*.html",
        "web/templates/partials/tab_net_ops*.html",
    ],
}

INTENT_KEYWORDS = {
    "rainmeter": {
        "rainmeter": 10, "рейнметер": 10, "скин": 8, "полоск": 8, "гистограмм": 7, "бар": 6,
        "rmskin": 9, "webparser": 9, "виджет": 6, "рабоч": 4, "стол": 4, "шрифт": 4, "ini": 5
    },
    "tuner": {
        "тюнер": 10, "tuner": 10, "ram": 9, "озу": 9, "памят": 8, "standby": 9, "modified": 8,
        "пул": 8, "paged": 8, "кэш": 7, "cache": 7, "диск": 5, "pdh": 9, "idle": 8, "слот": 8,
        "профил": 6, "uac": 8, "админ": 6, "игра": 5, "cs2": 8, "нагрузк": 5, "cpu": 6, "проц": 6
    },
    "analytics": {
        "график": 8, "chart": 8, "сводк": 8, "summary": 8, "прогноз": 9, "forecast": 9,
        "степпер": 9, "минут": 6, "час": 4, "хитмап": 8, "heatmap": 8, "рекорд": 8, "lfl": 9,
        "киоск": 9, "kiosk": 9, "1024": 8, "1000": 8, "kib": 8, "mb": 5, "единиц": 7, "скорост": 5
    },
    "autopilot": {
        "автопилот": 10, "правил": 8, "бот": 8, "телеграм": 9, "telegram": 9, "дискорд": 9,
        "discord": 9, "dnd": 9, "тих": 8, "дайджест": 8, "турбо": 9, "речек": 8, "recheck": 8,
        "заморозк": 8, "freeze": 8, "сон": 8, "snooze": 8, "самоуничтож": 8, "сторож": 8, "watchdog": 8
    },
    "ops": {
        "мерджер": 10, "fastresume": 10, "сирот": 9, "orphan": 9, "корзин": 8, "trash": 8,
        "карантин": 9, "трекер": 7, "раздач": 6, "торрент": 5, "переезд": 8, "дубл": 7, "инбокс": 8,
        "preflight": 9, "fts": 9, "поиск": 6, "файл": 5, "папк": 5, "мусор": 7, "чистк": 6
    },
    "core": {
        "парол": 8, "auth": 8, "инвайт": 9, "сесси": 8, "токен": 7, "vault": 9, "скрыт": 8,
        "патч": 7, "patch": 7, "релиз": 8, "publish": 9, "верси": 6, "version": 6, "бэкап": 7,
        "запуск": 5, "сервер": 5, "порт": 5, "main": 7, "оформлен": 6, "тема": 6, "баг": 4, "трей": 8
    }
}

DOMAIN_DESC = {
    "tuner": "ЧАТ #1 [TUNER] — Авто-тюнер, RAM-кэш, телеметрия и UAC",
    "analytics": "ЧАТ #2 [ANALYTICS] — Графики, сводка, степпер, LFL и прогноз",
    "autopilot": "ЧАТ #3 [AUTOPILOT] — Автопилот, боты, DND, Турбо-Речек и таймеры",
    "ops": "ЧАТ #4 [OPS] — Раздачи, fastresume мерджер, сироты и файлы",
    "rainmeter": "ЧАТ #5 [RAINMETER] — Десктопный виджет Rainmeter и скин .ini",
    "core": "ЧАТ #6 [CORE] — База, сервер, трей, безопасность, конфиги и релизы"
}


def load_gitignore_rules() -> tuple[list[str], list[str]]:
    dir_pats, file_pats = [], []
    gi = ROOT / ".gitignore"
    if not gi.is_file():
        return dir_pats, file_pats
    for raw in gi.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        clean = line.lstrip("/")
        if clean.endswith("/"):
            dir_pats.append(clean.rstrip("/"))
        else:
            file_pats.append(clean)
    return dir_pats, file_pats


def is_gitignored(rel_posix: str, is_dir: bool, dir_pats: list[str], file_pats: list[str]) -> bool:
    if rel_posix in FORCE_INCLUDE:
        return False
    name = rel_posix.rsplit("/", 1)[-1]
    if is_dir:
        return any(name == p or rel_posix == p or fnmatch.fnmatch(rel_posix, p) for p in dir_pats)
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel_posix, p) for p in file_pats)


def is_text_file(filepath: Path) -> bool:
    if filepath.name in IGNORE_FILES or filepath.suffix.lower() in IGNORE_EXTENSIONS:
        return False
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(2048)
        if b"\x00" in chunk:
            return False
        chunk.decode("utf-8")
        return True
    except (UnicodeDecodeError, OSError):
        return False


def collect_all_files(root: Path) -> list[Path]:
    dir_pats, file_pats = load_gitignore_rules()
    collected = []
    for cur_root, dirs, files in os.walk(root):
        rel_dir = Path(cur_root).relative_to(root).as_posix()
        kept_dirs = []
        for d_name in sorted(dirs):
            if d_name in IGNORE_DIRS:
                continue
            d_rel = d_name if rel_dir == "." else f"{rel_dir}/{d_name}"
            if not is_gitignored(d_rel, True, dir_pats, file_pats):
                kept_dirs.append(d_name)
        dirs[:] = kept_dirs

        for fname in sorted(files):
            p = Path(cur_root) / fname
            f_rel = p.relative_to(root).as_posix()
            if is_gitignored(f_rel, False, dir_pats, file_pats):
                continue
            if is_text_file(p):
                collected.append(p)
    return collected


def dump_file_list(root: Path, out_path: Path, files: list[Path]) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    ordered = [doc for doc in HEADER_DOCS if doc.is_file()]
    for fp in sorted(set(files)):
        if fp not in ordered:
            ordered.append(fp)

    with open(out_path, "w", encoding="utf-8", errors="replace") as out:
        for fp in ordered:
            rel = fp.relative_to(root).as_posix()
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")
            except Exception as ex:
                print(f"[!] Пропущен {rel}: {ex}")
                continue
            out.write("=" * 80 + "\n" + f"FILE: {rel}\n" + "=" * 80 + "\n" + content)
            if not content.endswith("\n"):
                out.write("\n")
            out.write("\n")
            written += 1
    return written


def filter_domain_files(all_files: list[Path], domain_patterns: list[str]) -> list[Path]:
    matched = []
    for fp in all_files:
        rel = fp.relative_to(ROOT).as_posix()
        for pat in domain_patterns:
            if (pat.endswith("/") and rel.startswith(pat)) or (not pat.endswith("/") and fnmatch.fnmatch(rel, pat)):
                matched.append(fp)
                break
    return matched


def find_orphan_code_files(all_files: list[Path]) -> list[Path]:
    covered = set()
    for patterns in DOMAIN_MAP.values():
        covered.update(filter_domain_files(all_files, patterns))
    return [fp for fp in all_files if fp not in covered]


def run_single_domain(domain_name: str, all_files: list[Path], extra_files: list[Path] = None) -> Path:
    matched = filter_domain_files(all_files, DOMAIN_MAP[domain_name])
    if extra_files:
        matched.extend(extra_files)
    out_file = DUMPS_DIR / f"dump_{domain_name}.txt"
    written = dump_file_list(ROOT, out_file, matched)
    print(f"📦 Срез [{domain_name}]: {written} файлов ({os.path.getsize(out_file) / 1024:.1f} KB) -> {out_file.relative_to(ROOT)}")
    return out_file


def run_all_domains(all_files: list[Path]):
    print(f"[*] Генерирую срезы по {len(DOMAIN_MAP)} доменам (с учётом .gitignore + publish.bat)...\n")
    orphans = find_orphan_code_files(all_files)
    for dname in DOMAIN_MAP:
        run_single_domain(dname, all_files, extra_files=(orphans if dname == "core" and orphans else None))
    if orphans:
        print("\n⚠️ Найдены новые файлы без привязки к домену (временно добавлены в dump_core.txt):")
        for o in orphans:
            print(f"   - {o.relative_to(ROOT).as_posix()}")


def copy_to_clipboard(text: str):
    if os.name == "nt":
        try:
            p = subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", "$input | Set-Clipboard"], stdin=subprocess.PIPE, text=True, encoding="utf-8")
            p.communicate(input=text)
            return True
        except Exception:
            pass
    return False


def route_only(query: str, update_dump: bool = False, all_files: list[Path] = None):
    clean_q = re.sub(r"\s+-(?:u|-update)\b", "", query, flags=re.IGNORECASE).strip()
    q_words = re.findall(r"[a-zа-яё0-9_\-\+]+", clean_q.lower())
    if not q_words:
        return print("⚠️ Пустой запрос для навигатора.")

    scores = {d: 0 for d in DOMAIN_MAP}
    matches = {d: [] for d in DOMAIN_MAP}
    for word in q_words:
        for domain, kw_dict in INTENT_KEYWORDS.items():
            for kw, weight in kw_dict.items():
                if kw in word or word in kw:
                    scores[domain] += weight
                    matches[domain].append(kw)

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    best_domain, best_score = ranked[0]
    runner_up, runner_score = ranked[1] if len(ranked) > 1 else (None, 0)
    reason = "общий системный вопрос" if best_score == 0 else f"ключевые слова: {', '.join(list(set(matches[best_domain]))[:4])}"
    if best_score == 0:
        best_domain = "core"

    print("=" * 60)
    print(f"🧭 НАВИГАТОР: ТЕБЕ В -> {DOMAIN_DESC.get(best_domain)}")
    print(f"🔎 Причина: {reason}")
    if runner_score > 0 and (runner_score / max(1, best_score)) >= 0.55:
        print(f"ℹ️ Если логика смежная, может затрагивать: {DOMAIN_DESC.get(runner_up)}")
    print("=" * 60)

    if update_dump:
        run_single_domain(best_domain, all_files or collect_all_files(ROOT))
    if copy_to_clipboard(clean_q):
        print(f"\n📋 Вопрос скопирован в буфер! Открывай {DOMAIN_DESC[best_domain].split('—')[0].strip()} и жми Ctrl+V.")


def main():
    args = sys.argv[1:]
    if not args:
        return run_all_domains(collect_all_files(ROOT))
    first = args[0].strip()
    if first.startswith("--all") or first == "all":
        all_files = collect_all_files(ROOT)
        out_file = ROOT / "project_dump.txt"
        cnt = dump_file_list(ROOT, out_file, all_files)
        print(f"✅ Полный дамп: {cnt} файлов ({os.path.getsize(out_file) / (1024 * 1024):.2f} MB) -> project_dump.txt")
    elif first.lower() in DOMAIN_MAP and len(args) == 1:
        run_single_domain(first.lower(), collect_all_files(ROOT))
    else:
        wants_update = any(a in ("-u", "--update") for a in args)
        route_only(" ".join(args), update_dump=wants_update, all_files=(collect_all_files(ROOT) if wants_update else None))


if __name__ == "__main__":
    main()
