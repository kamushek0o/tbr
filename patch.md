`cmd.exe` в Windows проектировался ещё под однобайтовые кодировки (CP866/CP1251): когда в `.bat` файле лежит русский текст в UTF-8, каждый русский символ весит **2 байта вместо 1**. Интерпретатор батника сдвигает внутренний указатель файла на `2 - 1 = 1` байт на каждой букве — и через пару строк начинает читать команды с обрывков слов (`'ерки'`, `'OTES.md"'`, `'ри'`, `'г'`). Это неизлечимый баг самого `cmd.exe` при UTF-8.

Решение инженерное и железобетонное:
- **`publish.bat`** делаем ультракоротким файлом из 4 строк чистой ASCII-латиницы (он никогда не сломается и запускается кликом или через `./publish.bat`).
- Всю логику (тесты, `apply_patch`, `VERSION`, Блокнот с патчноутами, git и сборку) переносим в **`publish.py`** — на чистом Python с нативным UTF-8, цветами и полной защитой от сбоев кодировок.

### План
1. Сделать `publish.bat` безопасным загрузчиком в 4 строки латиницы.
2. Реализовать интерактивный пульт `publish.py` строго `< 300` строк:
   - Шаг `apply_patch.py` (если `patch.md` изменён);
   - Верификатор `v` и `tests_smoke.py`;
   - Авто-обновление `VERSION`;
   - Открытие `RELEASE_NOTES.md` в Блокноте под патчноуты;
   - Быстрый коммит + пуш + тег без ожидания компиляции.
3. Добавить `publish.py` в список проверок `v`.

---

#### `publish.bat`
```bat
@echo off
chcp 65001 >nul
python "%~dp0publish.py" %*
if errorlevel 1 pause
```

#### `publish.py`
```python
#!/usr/bin/env python3
"""
tbr PRO — Интерактивный пульт проверок, релизов и сборки.
Работает на нативном UTF-8 без кодовых багов cmd.exe.
"""
import os
import sys
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

ENTRY = ROOT / "main.py"
DATA_VER = f"{ROOT / 'VERSION'};."
DATA_TPL = f"{ROOT / 'web' / 'templates'};web/templates"
DATA_STC = f"{ROOT / 'web' / 'static'};web/static"


def sh(cmd, check=False, capture=False):
    if capture:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return res.stdout.strip()
    res = subprocess.run(cmd)
    if check and res.returncode != 0:
        raise RuntimeError(f"Команда завершилась с ошибкой {res.returncode}: {' '.join(str(c) for c in cmd)}")
    return res.returncode == 0


def get_git_tags():
    sh(["git", "fetch", "--tags", "--quiet"])
    raw = sh(["git", "for-each-ref", "--sort=-creatordate", "--format=%(refname:short)", "refs/tags"], capture=True)
    tags = [t.strip() for t in raw.splitlines() if t.strip()]
    return tags[:5]


def get_current_version():
    vf = ROOT / "VERSION"
    return vf.read_text(encoding="utf-8").strip() if vf.is_file() else "—"


def run_checks():
    print("\n[*] Запуск этапа проверок (apply_patch + v + tests_smoke)...")
    patch_dirty = sh(["git", "status", "--porcelain", "patch.md"], capture=True)
    if patch_dirty and (ROOT / "patch.md").is_file():
        ans = input("📄 Обнаружен измененный patch.md — применить его? [Enter=Да / n=Нет]: ").strip().lower()
        if ans != "n":
            if not sh([sys.executable, "apply_patch.py"], check=True):
                return False

    if (ROOT / "v").is_file():
        print("[*] Запуск верификатора v...")
        if not sh([sys.executable, "v"], check=True):
            return False

    if (ROOT / "tests_smoke.py").is_file():
        print("[*] Запуск tests_smoke.py...")
        if not sh([sys.executable, "tests_smoke.py"], check=True):
            return False

    print("✅ Все проверки успешно пройдены!")
    return True


def edit_release_notes(tag_name):
    ans = input("\n📝 Оставить/изменить патчноуты в RELEASE_NOTES.md? [Enter=Открыть Блокнот / s=Пропустить]: ").strip().lower()
    notes_file = ROOT / "RELEASE_NOTES.md"
    if ans == "s":
        if notes_file.is_file():
            notes_file.write_text("", encoding="utf-8")
        return
    if not notes_file.is_file() or not notes_file.read_text(encoding="utf-8").strip():
        notes_file.write_text(f"## {tag_name}\n\n", encoding="utf-8")

    print("⏳ Открываю Блокнот — вставь патчноуты, сохрани (Ctrl+S) и закрой окно...")
    if os.name == "nt":
        subprocess.run(["notepad.exe", str(notes_file)])
    else:
        editor = os.environ.get("EDITOR", "nano")
        subprocess.run([editor, str(notes_file)])


def update_version_file(tag_name):
    clean_ver = tag_name.strip().lstrip("vV")
    if clean_ver:
        (ROOT / "VERSION").write_text(clean_ver, encoding="utf-8")
        print(f"[*] Файл VERSION обновлен до: {clean_ver}")


def git_commit_and_push(tag_name=""):
    sh(["git", "--version"], check=True)
    dirty = bool(sh(["git", "status", "--porcelain"], capture=True))
    if dirty:
        cmsg = input(f"Сообщение коммита (Enter = авто-релиз {tag_name}): ").strip()
        if not cmsg:
            cmsg = f"release {tag_name}" if tag_name else "update code"
        print(f"[+] Добавляем файлы и коммитим: '{cmsg}'...")
        sh(["git", "add", "."], check=True)
        sh(["git", "commit", "-m", cmsg], check=True)
    else:
        print("[i] Нет локальных изменений для коммита.")

    print("[*] Синхронизируем с origin main (pull --rebase)...")
    sh(["git", "pull", "--rebase", "origin", "main"], check=True)

    print("[*] Отправляем изменения в origin main...")
    sh(["git", "push", "origin", "main"], check=True)


def git_create_and_push_tag(tag_name):
    print(f"[*] Создаем и пушим тег {tag_name}...")
    sh(["git", "tag", tag_name], check=True)
    sh(["git", "push", "origin", tag_name], check=True)
    print(f"🎉 Тег {tag_name} отправлен! GitHub Actions соберет релиз в фоне.")


def kill_running_tbr():
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/IM", "tbr.exe"], capture_output=True)


def build_pyinstaller(onedir=False):
    kill_running_tbr()
    mode_name = "ONEDIR" if onedir else "ONEFILE"
    dist_dir = ROOT / "dist" / ("onedir" if onedir else "onefile")
    work_dir = ROOT / "build" / ("onedir" if onedir else "onefile")

    print(f"[*] Локальная сборка {mode_name}...")
    shutil.rmtree(dist_dir, ignore_errors=True)
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir" if onedir else "--onefile",
        "--windowed", "--name", "tbr",
        "--hidden-import", "waitress",
        "--distpath", str(dist_dir),
        "--workpath", str(work_dir),
        "--specpath", str(work_dir),
        "--add-data", DATA_VER,
        "--add-data", DATA_TPL,
        "--add-data", DATA_STC,
        str(ENTRY)
    ]
    sh(cmd, check=True)
    exe_path = (dist_dir / "tbr" / "tbr.exe") if onedir else (dist_dir / "tbr.exe")
    print(f"✅ Успешно собрано: {exe_path}")


def main():
    tags = get_git_tags()
    last_tag = tags[0] if tags else "нет"
    cur_ver = get_current_version()

    print("=" * 52)
    print("         tbr PRO — ПУЛЬТ СБОРКИ И РЕЛИЗОВ")
    print("=" * 52)
    print(f" Текущий VERSION: {cur_ver}")
    print(f" Последний тег:   {last_tag}")
    print(f" Свежие теги:     {', '.join(tags) if tags else 'нет'}")
    print("-" * 52)
    print(sh(["git", "status", "-s"], capture=True) or "Рабочая директория чистая.")
    print("=" * 52)
    print("\n[1] Проверки + Git: apply_patch / v / тесты + Commit + Push")
    print("[2] Проверки + Релиз (БЕЗ компиляции): VERSION + Патчноуты + Push + Тег")
    print("[3] Только локальная сборка .exe (ONEFILE)")
    print("[4] Только локальная сборка .exe (ONEDIR)")
    print("[5] ВСЕ СРАЗУ: Проверки + Локальный ONEDIR + Релиз (VERSION + Патчноуты + Тег)")
    print("[6] Только проверки (apply_patch + v + tests_smoke)")
    print("[0] Выход\n")

    mode = input("Выберите действие [0-6]: ").strip()
    if mode == "0":
        return

    try:
        if mode == "6":
            run_checks()
        elif mode == "1":
            if run_checks():
                git_commit_and_push()
        elif mode in ("2", "5"):
            tag_name = input(f"\nВведите новый тег релиза (напр. v4.4.1, последний: {last_tag}): ").strip()
            if not tag_name:
                print("❌ Тег не может быть пустым!")
                return
            if not run_checks():
                return
            update_version_file(tag_name)
            edit_release_notes(tag_name)
            if mode == "5":
                build_pyinstaller(onedir=True)
            git_commit_and_push(tag_name)
            git_create_and_push_tag(tag_name)
        elif mode == "3":
            build_pyinstaller(onedir=False)
        elif mode == "4":
            build_pyinstaller(onedir=True)
        else:
            print("❌ Неверный выбор!")
            return
        print("\n🎉 ОПЕРАЦИЯ УСПЕШНО ЗАВЕРШЕНА!")
    except Exception as e:
        print(f"\n❌ ОШИБКА: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
```

#### `v`
```python
<<<<<<< SEARCH
    "VERSION", "tests_smoke.py",
=======
    "VERSION", "tests_smoke.py", "publish.py",
>>>>>>> REPLACE
```