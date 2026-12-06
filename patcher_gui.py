#!/usr/bin/env python3
"""
GUI-окошко для apply_patch.py:
- Вставка текста или авто-перехват патчей прямо из буфера обмена Windows
- Dry-Run проверка, применение патча, запуск python v и tests_smoke.py
"""
import io
import os
import sys
import hashlib
import threading
import subprocess
import contextlib
from pathlib import Path
import tkinter as tk
from tkinter import scrolledtext, messagebox

import apply_patch


class PatcherStudioApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("⚡ tbr PRO — Умный патчер + Буфер-ловушка")
        self.root.geometry("820x640")
        self.root.minsize(680, 520)
        self.root.configure(bg="#121214")

        self._watch_var = tk.BooleanVar(value=False)
        self._last_clip_hash = ""
        self._build_ui()
        self._poll_clipboard()

    def _build_ui(self):
        top = tk.Frame(self.root, bg="#1a1a20", padx=10, pady=8)
        top.pack(fill="x", padx=10, pady=(10, 6))

        tk.Label(top, text="⚡ PATCHER STUDIO", font=("Segoe UI", 12, "bold"), fg="#2ecc71", bg="#1a1a20").pack(side="left")
        tk.Checkbutton(
            top, text="👁️ Ловить патчи из буфера", variable=self._watch_var,
            command=self._on_watch_toggle, font=("Segoe UI", 9, "bold"),
            bg="#1a1a20", fg="#f39c12", selectcolor="#262630",
            activebackground="#1a1a20", activeforeground="#ffffff", bd=0
        ).pack(side="right")

        btns = tk.Frame(self.root, bg="#121214")
        btns.pack(fill="x", padx=10, pady=4)

        b_cfg = {"font": ("Segoe UI", 9, "bold"), "bd": 0, "cursor": "hand2", "padx": 10, "pady": 6}
        tk.Button(btns, text="📋 Вставить из буфера", bg="#262630", fg="#ffffff", command=self.paste_clipboard, **b_cfg).pack(side="left", padx=(0, 6))
        tk.Button(btns, text="🧪 Dry-Run (проверка)", bg="#262630", fg="#3498db", command=lambda: self.run_patch(True), **b_cfg).pack(side="left", padx=(0, 6))
        tk.Button(btns, text="🚀 ПРИМЕНИТЬ ПАТЧ", bg="#2ecc71", fg="#000000", command=lambda: self.run_patch(False), **b_cfg).pack(side="left", padx=(0, 6))
        tk.Button(btns, text="✅ Прогнать v + тесты", bg="#262630", fg="#2ecc71", command=self.run_project_checks, **b_cfg).pack(side="left", padx=(0, 6))
        tk.Button(btns, text="🧹", bg="#262630", fg="#95a5a6", command=lambda: self.txt_input.delete("1.0", "end"), **b_cfg).pack(side="right")

        self.txt_input = scrolledtext.ScrolledText(
            self.root, font=("Consolas", 10), bg="#1a1a20", fg="#ffffff",
            insertbackground="#2ecc71", bd=1, relief="solid", height=16
        )
        self.txt_input.pack(fill="both", expand=True, padx=10, pady=(4, 6))

        tk.Label(self.root, text="🖥️ Лог выполнения:", font=("Segoe UI", 9, "bold"), fg="#95a5a6", bg="#121214").pack(anchor="w", padx=10)
        self.txt_log = scrolledtext.ScrolledText(
            self.root, font=("Consolas", 9), bg="#0c0c0f", fg="#2ecc71",
            bd=1, relief="solid", height=10
        )
        self.txt_log.pack(fill="both", expand=False, padx=10, pady=(2, 10))
        self.log("Готов к работе! Вставь ответ с патчем или включи «👁️ Ловить патчи из буфера».")

    def log(self, msg: str):
        self.txt_log.insert("end", msg.rstrip() + "\n")
        self.txt_log.see("end")

    def _get_clip_safe(self) -> str:
        try:
            return self.root.clipboard_get() or ""
        except Exception:
            return ""

    def _on_watch_toggle(self):
        if self._watch_var.get():
            cur = self._get_clip_safe()
            self._last_clip_hash = hashlib.sha256(cur.encode("utf-8", errors="ignore")).hexdigest() if cur else ""
            self.log("👁️ Слежение за буфером включено: как скопируешь новый патч — подхвачу автоматически.")

    def _poll_clipboard(self):
        if self._watch_var.get():
            cur = self._get_clip_safe()
            if cur:
                h = hashlib.sha256(cur.encode("utf-8", errors="ignore")).hexdigest()
                if h != self._last_clip_hash:
                    self._last_clip_hash = h
                    parsed = apply_patch.parse_markdown_patch(cur)
                    if parsed:
                        self.txt_input.delete("1.0", "end")
                        self.txt_input.insert("1.0", cur)
                        self.log(f"\n📋 Перехвачен патч из буфера! Найдено файлов: {len(parsed)} ({', '.join(p for p, _ in parsed[:5])})")
                        self.root.deiconify()
                        self.root.lift()
                        self.root.focus_force()
        self.root.after(800, self._poll_clipboard)

    def paste_clipboard(self):
        cur = self._get_clip_safe()
        if not cur:
            return self.log("⚠️ Буфер обмена пуст или не содержит текст.")
        self.txt_input.delete("1.0", "end")
        self.txt_input.insert("1.0", cur)
        parsed = apply_patch.parse_markdown_patch(cur)
        self.log(f"📋 Вставлено из буфера (обнаружено файлов: {len(parsed)}).")

    def run_patch(self, dry_run: bool):
        text = self.txt_input.get("1.0", "end")
        parsed = apply_patch.parse_markdown_patch(text)
        if not parsed:
            return messagebox.showwarning("Патчер", "В тексте не найдено блоков #### `путь/к/файлу` + код!")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            applied, errors = apply_patch.apply_files(Path.cwd(), parsed, dry_run=dry_run)
        self.log(f"\n--- {'DRY-RUN' if dry_run else 'ПРИМЕНЕНИЕ'} ---")
        self.log(buf.getvalue())
        if not dry_run and errors == 0:
            self.log(f"🎉 Успешно обновлено файлов: {applied}!")

    def run_project_checks(self):
        def worker():
            self.root.after(0, lambda: self.log("\n⏳ Запуск python v + python tests_smoke.py..."))
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            for cmd in ([sys.executable, "v"], [sys.executable, "tests_smoke.py"]):
                try:
                    res = subprocess.run(cmd, cwd=str(Path.cwd()), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
                    out = (res.stdout or "") + (res.stderr or "")
                    self.root.after(0, lambda o=out: self.log(o))
                except Exception as e:
                    self.root.after(0, lambda err=e: self.log(f"❌ Ошибка запуска: {err}"))
        threading.Thread(target=worker, daemon=True).start()


def launch_gui():
    root = tk.Tk()
    PatcherStudioApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
