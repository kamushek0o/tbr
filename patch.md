Огонь, пришиваем **оба**! 😎

### План
1. **Самоповышение UAC в `tbr PRO` (`core/updater.py`, `core/win_cache_api.py`, `main.py`, `web/routes/win_cache_bp.py`, `tab_win_cache.html`, `win_cache_ui.js`):**
   * На жёлтой плашке «Нет прав Админа» появляется кнопка **«🛡️ Перезапустить от Администратора»**.
   * По клику вызывается WinAPI `ShellExecuteW(..., "runas", ...)` с сохранением рабочей папки и флагом `--wait-restart` (если в окне UAC нажали «Нет» — текущий `tbr` остаётся работать; если «Да» — текущий освобождает порт/мьютекс и закрывается, а повышенный процесс подхватывает эстафету, браузер сам перезагружается).
2. **Оконный патчер + перехватчик буфера (`patcher_gui.py`, `apply_patch.py`):**
   * Запуск командой `python apply_patch.py --gui` (или `python patcher_gui.py`).
   * Тёмное окно в стиле `tbr PRO` с кнопками **«📋 Вставить»**, **«🧪 Dry-Run»**, **«🚀 Применить»**, **«✅ Тесты (v + smoke)»** и тумблером **«👁️ Ловить патчи из буфера»** (скопировал мой ответ в браузере → окно само подхватило файлы, показало превью и ждёт клика).
3. **Смоук-тест (`tests_smoke.py`):** добавляем проверку `patcher_gui` и кросс-платформенной безопасности UAC-хелпера.

---

#### `core/updater.py`
```python
<<<<<<< SEARCH
def register_shutdown_hook(fn):
    global _SHUTDOWN_HOOK
    _SHUTDOWN_HOOK = fn
=======
def register_shutdown_hook(fn):
    global _SHUTDOWN_HOOK
    _SHUTDOWN_HOOK = fn


def trigger_shutdown_and_exit(delay_sec=0.4):
    def _exit():
        time.sleep(max(0.1, float(delay_sec)))
        if _SHUTDOWN_HOOK:
            try:
                _SHUTDOWN_HOOK()
            except Exception:
                pass
        os._exit(0)
    threading.Thread(target=_exit, daemon=True).start()
>>>>>>> REPLACE
```

#### `main.py`
```python
<<<<<<< SEARCH
    parser.add_argument("--no-web", action="store_true", help="Запустить только окно без веб-сервера")
    return parser.parse_args()
=======
    parser.add_argument("--no-web", action="store_true", help="Запустить только окно без веб-сервера")
    parser.add_argument("--wait-restart", action="store_true", help="Ожидать освобождения мьютекса после рестарта")
    return parser.parse_args()
>>>>>>> REPLACE
<<<<<<< SEARCH
    instance_lock = SingleInstanceLock()
    if not instance_lock.acquire(wait_sec=1.5):
=======
    import time
    wait_sec = 8.0 if args.wait_restart else 1.5
    instance_lock = SingleInstanceLock()
    if not instance_lock.acquire(wait_sec=wait_sec):
>>>>>>> REPLACE
<<<<<<< SEARCH
    if not args.no_web:
        web_server.start(host=web_host, port=web_port)
=======
    if args.wait_restart:
        time.sleep(0.3)
    if not args.no_web:
        web_server.start(host=web_host, port=web_port)
>>>>>>> REPLACE
```

#### `core/win_cache_api.py`
```python
<<<<<<< SEARCH
import os
import ctypes
=======
import os
import sys
import ctypes
import subprocess
>>>>>>> REPLACE
<<<<<<< SEARCH
    return True, "Очистка выполнена", {
        'before_free_mb': before['free_mb'], 'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'], 'standby_after_mb': after['standby_mb'],
        'freed_mb': freed_mb, 'flushed_modified': bool(flush_modified),
    }
=======
    return True, "Очистка выполнена", {
        'before_free_mb': before['free_mb'], 'after_free_mb': after['free_mb'],
        'standby_before_mb': before['standby_mb'], 'standby_after_mb': after['standby_mb'],
        'freed_mb': freed_mb, 'flushed_modified': bool(flush_modified),
    }


def request_uac_elevation():
    """Запрашивает окно Windows UAC и перезапускает текущий tbr с правами Администратора."""
    if not IS_WINDOWS:
        return False, "Доступно только на Windows"
    _, has_priv = check_admin_and_privilege(force=True)
    if has_priv:
        return False, "Приложение уже запущено с правами Администратора"

    clean_args = [a for a in sys.argv[1:] if a != '--wait-restart'] + ['--wait-restart']
    if getattr(sys, 'frozen', False):
        exe = os.path.abspath(sys.executable)
        params = subprocess.list2cmdline(clean_args)
        work_dir = os.path.dirname(exe)
    else:
        exe = os.path.abspath(sys.executable)
        script = os.path.abspath(sys.argv[0])
        params = subprocess.list2cmdline([script] + clean_args)
        work_dir = os.path.dirname(script)

    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, work_dir, 1)
        if int(rc) > 32:
            return True, "Окно UAC подтверждено. Перезапуск tbr от имени Администратора..."
        return False, "Запрос прав Администратора отменён (UAC)"
    except Exception as e:
        return False, f"Не удалось вызвать окно UAC: {e}"
>>>>>>> REPLACE
```

#### `web/routes/win_cache_bp.py`
```python
# web/routes/win_cache_bp.py
from flask import Blueprint, request, jsonify, g
from core.win_cache_api import request_uac_elevation
from core.win_cache_ctrl import win_cache_ctrl
from core.updater import trigger_shutdown_and_exit
from core.app_state_db import app_state_db

win_cache_bp = Blueprint('win_cache_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


@win_cache_bp.route('/api/win_cache/status')
def api_win_cache_status():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify(win_cache_ctrl.get_status())


@win_cache_bp.route('/api/win_cache/settings', methods=['POST'])
def api_win_cache_settings():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    try:
        saved = win_cache_ctrl.save_settings(d)
        return jsonify({'success': True, 'settings': saved})
    except (ValueError, TypeError) as e:
        return jsonify({'success': False, 'error': f'Некорректные значения: {e}'}), 400


@win_cache_bp.route('/api/win_cache/clean', methods=['POST'])
def api_win_cache_clean():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    d = request.get_json(silent=True) or {}
    override_flush = d.get('flush_modified') if 'flush_modified' in d else None
    prof = g.get('profile')
    actor = (prof.get('login') or prof.get('name') or 'admin') if prof else 'admin'
    ok, msg, res = win_cache_ctrl.execute_clean(trigger_type='manual', details='Ручная очистка из панели', actor=actor, override_flush=override_flush)
    return jsonify({'success': ok, 'message': msg, 'result': res, 'status': win_cache_ctrl.get_status()}), (200 if ok else 400)


@win_cache_bp.route('/api/win_cache/elevate', methods=['POST'])
def api_win_cache_elevate():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    ok, msg = request_uac_elevation()
    if ok:
        app_state_db.add_audit_event('system', 'Перезапуск с правами Администратора (UAC)', msg, actor='admin')
        trigger_shutdown_and_exit(delay_sec=0.45)
    return jsonify({'success': ok, 'message': msg}), (200 if ok else 400)
```

#### `web/templates/partials/tab_win_cache.html`
```html
<!-- Контроллер и умная очистка файлового кэша Windows (libtorrent 2.x / mmap) -->
<div class="card admin-only" id="win-cache-card">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🧹 КЭШ ПАМЯТИ WINDOWS (LIBTORRENT / MMAP)</div>
            <span id="wc-priv-badge" class="badge badge-pause">Проверка...</span>
        </div>
        <div class="row-gap">
            <button class="btn btn-secondary btn-xs" onclick="loadWinCacheStatus()">🔄</button>
            <button id="wc-btn-clean-now" class="btn btn-xs" onclick="cleanWinCacheNow()">🧹 Очистить кэш сейчас</button>
        </div>
    </div>

    <div id="wc-nonwin-stub" class="card hidden mb-8" style="background:var(--bg-input); font-size:12px;">
        ℹ️ Мониторинг и очистка системного Standby/Modified кэша доступны только на Windows.
    </div>

    <div id="wc-main-body">
        <div id="wc-admin-warn" class="row-between hidden mb-10" style="background:rgba(243,156,18,0.14); border:1px solid var(--warning); color:#f39c12; padding:8px 10px; border-radius:6px; font-size:12px; gap:8px;">
            <span>⚠️ Для очистки кэша Windows запустите <b>tbr</b> от имени Администратора (<code>SeProfileSingleProcessPrivilege</code>).</span>
            <button id="wc-btn-elevate" class="btn btn-xs" onclick="elevateToAdmin()">🛡️ Перезапустить от Администратора</button>
        </div>

        <div class="tuner-telemetry-grid mb-10">
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Чистая свободная RAM</div><div id="wc-free-val" class="val-sm accent-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Кэш чтения (Standby)</div><div id="wc-standby-val" class="val-sm blue-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Очередь записи (Modified)</div><div id="wc-mod-val" class="val-sm orange-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Освобождено за 24ч</div><div id="wc-24h-val" class="val-sm purple-txt">—</div></div>
            <div class="tuner-stat-card"><div class="lbl-xs muted-text">Последняя очистка</div><div id="wc-last-val" class="val-sm" style="font-size:12px;">—</div></div>
        </div>

        <div id="wc-qb-advisor" class="card mb-10" style="background:var(--bg-input); padding:8px 10px; font-size:12px;">
            Советник qBittorrent: проверка...
        </div>

        <div class="tuner-box mb-10">
            <div class="row-between mb-8">
                <label class="row-gap pointer lbl-xs"><input id="wc-auto-en" type="checkbox"> <b>Включить умную автоочистку Standby List</b></label>
                <button class="btn btn-xs" onclick="saveWinCacheSettings()">💾 Сохранить настройки</button>
            </div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1"><span class="lbl-micro">Порог чистой RAM (&lt; %)</span><input id="wc-min-free" type="number" min="2" max="60" step="1" class="form-control tuner-num-input" value="12"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Мин. кэш Standby (МБ)</span><input id="wc-min-sb" type="number" min="128" max="65536" step="128" class="form-control tuner-num-input" value="1024"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">Пауза (60..3600с)</span><input id="wc-cooldown" type="number" min="60" max="3600" step="30" class="form-control tuner-num-input" value="300"></div>
            </div>
            <label class="row-gap pointer lbl-xs" style="color:var(--warning);">
                <input id="wc-flush-mod" type="checkbox">
                <span>Сбрасывать кэш записи (Modified) перед очисткой <b>(при частых срабатываниях увеличивает нагрузку на HDD!)</b></span>
            </label>
        </div>

        <div class="scroll-box" style="max-height:130px; border:1px solid var(--border); border-radius:6px;">
            <table>
                <thead><tr><th>Время</th><th>Триггер</th><th>Освобождено</th><th>Было → Стало</th><th>Детали</th></tr></thead>
                <tbody id="wc-history-tbody"><tr><td colspan="5" class="center-msg">Нет записей</td></tr></tbody>
            </table>
        </div>
    </div>
</div>
```

#### `web/static/win_cache_ui.js`
```javascript
// web/static/win_cache_ui.js
function _fmtMbOrGb(mb) {
    const v = Number(mb) || 0;
    return v >= 1024 ? `${(v / 1024).toFixed(2)} GiB` : `${v.toFixed(0)} МБ`;
}

async function loadWinCacheStatus() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    const card = document.getElementById('win-cache-card');
    if (!card) return;
    try {
        const res = await api('/api/win_cache/status');
        if (!res.ok) return;
        const d = await res.json();
        const mem = d.memory || {}, st = d.settings || {}, adv = d.qb_advisor || {};
        const stub = document.getElementById('wc-nonwin-stub'), body = document.getElementById('wc-main-body'), badge = document.getElementById('wc-priv-badge');

        if (!mem.is_windows) {
            stub?.classList.remove('hidden'); body?.classList.add('hidden');
            if (badge) { badge.className = 'badge badge-pause'; badge.textContent = 'Только Windows'; }
            document.getElementById('wc-btn-clean-now').disabled = true;
            return;
        }
        stub?.classList.add('hidden'); body?.classList.remove('hidden');

        const hasPriv = Boolean(mem.has_privilege);
        document.getElementById('wc-admin-warn')?.classList.toggle('hidden', hasPriv);
        document.getElementById('wc-btn-clean-now').disabled = !hasPriv;
        if (badge) { badge.className = hasPriv ? 'badge badge-up' : 'badge badge-stall'; badge.textContent = hasPriv ? '🟢 Права Администратора OK' : '⚠️ Нет прав Админа'; }

        document.getElementById('wc-free-val').textContent = mem.exact_lists ? `${_fmtMbOrGb(mem.free_mb)} (${mem.free_pct}%)` : `~${_fmtMbOrGb(mem.free_mb)} (avail)`;
        document.getElementById('wc-standby-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.standby_mb) : 'нужны права Адм.';
        document.getElementById('wc-mod-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.modified_mb) : 'нужны права Адм.';
        document.getElementById('wc-24h-val').textContent = _fmtMbOrGb(d.freed_24h_mb || 0);
        document.getElementById('wc-last-val').textContent = d.last_clean_fmt || '—';

        const advBox = document.getElementById('wc-qb-advisor');
        if (advBox) {
            if (!adv.qb_online) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> клиент сейчас не отвечает.';
            else if (!adv.supported) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> параметр <code>memory_working_set_limit</code> не поддерживается этой версией qB.';
            else if (adv.limit_mib === 0) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> лимит рабочего набора (<code>memory_working_set_limit</code>) сейчас <b>0 (без ограничений)</b>. Аппетиты <code>mmap</code> можно дополнительно ограничить в настройках qB.';
            else advBox.innerHTML = `✅ <b>Советник qBittorrent:</b> задано ограничение <code>memory_working_set_limit = ${adv.limit_mib} MiB</code>.`;
        }

        if (document.activeElement?.closest('#win-cache-card') === null) {
            document.getElementById('wc-auto-en').checked = Boolean(st.auto_enabled);
            document.getElementById('wc-min-free').value = st.min_free_pct ?? 12;
            document.getElementById('wc-min-sb').value = st.min_standby_mb ?? 1024;
            document.getElementById('wc-cooldown').value = st.cooldown_sec ?? 300;
            document.getElementById('wc-flush-mod').checked = Boolean(st.flush_modified);
        }

        const tbody = document.getElementById('wc-history-tbody'), hist = d.history || [];
        const trMap = { manual: 'Ручная', auto_ram: 'Порог RAM', profile_enter: 'Профиль' };
        tbody.innerHTML = hist.length ? hist.map(h => `
            <tr><td>${escapeHtml(h.time)}</td><td><span class="badge badge-pause">${escapeHtml(trMap[h.trigger_type] || h.trigger_type)}</span></td><td class="accent-txt"><b>+${h.freed_mb} МБ</b></td><td>${Math.round(h.before_free_mb)} → ${Math.round(h.after_free_mb)} МБ</td><td class="muted-text" style="white-space:normal;">${escapeHtml(h.details)}</td></tr>
        `).join('') : '<tr><td colspan="5" class="center-msg">Очисток пока не было</td></tr>';
    } catch (e) { console.error('[WinCache] loadWinCacheStatus:', e); }
}

async function elevateToAdmin() {
    const btn = document.getElementById('wc-btn-elevate');
    if (btn) { btn.disabled = true; btn.textContent = '⏳ Запрос UAC...'; }
    try {
        const res = await api('/api/win_cache/elevate', 'POST');
        const d = await res.json();
        if (!res.ok || !d.success) {
            alert(d.message || d.error || 'UAC отменён');
            if (btn) { btn.disabled = false; btn.textContent = '🛡️ Перезапустить от Администратора'; }
            return;
        }
        if (btn) btn.textContent = '🔄 Перезапуск tbr...';
        const poll = setInterval(async () => {
            try {
                const r = await fetch('/api/version');
                if (r.ok) { clearInterval(poll); window.location.reload(); }
            } catch (_) {}
        }, 1200);
    } catch (e) {
        console.error('[WinCache] elevateToAdmin:', e);
        if (btn) { btn.disabled = false; btn.textContent = '🛡️ Перезапустить от Администратора'; }
    }
}

async function saveWinCacheSettings() {
    try {
        const payload = {
            auto_enabled: document.getElementById('wc-auto-en').checked,
            min_free_pct: parseFloat(document.getElementById('wc-min-free').value) || 12,
            min_standby_mb: parseInt(document.getElementById('wc-min-sb').value) || 1024,
            cooldown_sec: parseInt(document.getElementById('wc-cooldown').value) || 300,
            flush_modified: document.getElementById('wc-flush-mod').checked
        };
        const res = await api('/api/win_cache/settings', 'POST', payload);
        const d = await res.json();
        if (!res.ok || !d.success) return alert(d.error || 'Ошибка сохранения');
        alert('✅ Настройки контроллера кэша сохранены');
        loadWinCacheStatus();
    } catch (e) { console.error('[WinCache] saveWinCacheSettings:', e); }
}

async function cleanWinCacheNow() {
    const flushMod = document.getElementById('wc-flush-mod').checked, btn = document.getElementById('wc-btn-clean-now');
    if (btn) btn.disabled = true;
    try {
        const res = await api('/api/win_cache/clean', 'POST', { flush_modified: flushMod });
        const d = await res.json();
        alert(d.success ? `✅ ${d.message}` : `❌ ${d.message || d.error}`);
        loadWinCacheStatus();
    } catch (e) { console.error('[WinCache] cleanWinCacheNow:', e); }
    finally { if (btn) btn.disabled = false; }
}

setInterval(() => {
    const tab = document.getElementById('tab-automation');
    if (tab && tab.classList.contains('active') && !document.hidden && (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin')) loadWinCacheStatus();
}, 10000);
```

---

#### `patcher_gui.py`
```python
#!/usr/bin/env python3
"""
GUI-окошко для apply_patch.py:
- Вставка текста или авто-перехват патчей прямо из буфера обмена Windows
- Dry-Run проверка, применение патча, запуск python v и tests_smoke.py
"""
import io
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
            self.root.after(0, lambda: self.log("\n⏳ Запуск python v && python tests_smoke.py..."))
            for cmd in ([sys.executable, "v"], [sys.executable, "tests_smoke.py"]):
                try:
                    res = subprocess.run(cmd, cwd=str(Path.cwd()), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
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
```

#### `apply_patch.py`
```python
#!/usr/bin/env python3
"""
Умный автоматический раскладчик патчей из .md файла по папкам проекта.
Поддерживает два режима:
  1. Целиком файл (Legacy): перезаписывает или создает файл с нуля.
  2. Точечные правки (Search/Replace): заменяет конкретные функции/блоки:
     <<<<<<< SEARCH
     старый код
     =======
     новый код
     >>>>>>> REPLACE
Использование:
    python apply_patch.py              # читает patch.md
    python apply_patch.py my_fix.md    # читает указанный .md
    python apply_patch.py --dry-run    # только показать, что изменится
    python apply_patch.py --self-test  # прогнать автотесты патчера
    python apply_patch.py --gui        # открыть окно Patcher Studio с ловлей из буфера
"""
import os
import re
import sys
import tempfile
from pathlib import Path

HEADER_RE = re.compile(r"^#{2,6}\s+`([^`\r\n]+)`")
FENCE_RE = re.compile(r"^(`{3,})(.*)$")
KNOWN_NO_EXT = {"Dockerfile", "Makefile", "VERSION", "v", "d"}

SEARCH_START = "<<<<<<< SEARCH"
DIVIDER = "======="
REPLACE_END = ">>>>>>> REPLACE"


def _read_utf8_norm(path: Path) -> str:
    raw = path.read_bytes().decode("utf-8", errors="replace")
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def _write_utf8_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp_patch")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _is_valid_rel_path(raw: str) -> bool:
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/") or " " in p:
        return False
    return ("/" in p) or ("." in p) or (p in KNOWN_NO_EXT)


def parse_search_replace_blocks(raw_content: str) -> list[tuple[str, str]]:
    lines = raw_content.splitlines(keepends=True)
    blocks, state, search_buf, replace_buf = [], "OUTSIDE", [], []
    for line in lines:
        stripped = line.strip()
        if state == "OUTSIDE":
            if stripped == SEARCH_START:
                state, search_buf = "SEARCH", []
        elif state == "SEARCH":
            if stripped == DIVIDER:
                state, replace_buf = "REPLACE", []
            else:
                search_buf.append(line)
        elif state == "REPLACE":
            if stripped == REPLACE_END:
                state = "OUTSIDE"
                blocks.append(("".join(search_buf), "".join(replace_buf)))
                search_buf, replace_buf = [], []
            else:
                replace_buf.append(line)
    return blocks


def parse_markdown_patch(md_text: str) -> list[tuple[str, str]]:
    norm = md_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.splitlines(keepends=True)
    results: list[tuple[str, str]] = []
    pending_path, in_code, fence_len, buf = None, False, 0, []

    for line in lines:
        stripped = line.rstrip("\n")
        if not in_code:
            m_hdr = HEADER_RE.match(stripped)
            if m_hdr:
                cand = m_hdr.group(1).strip().replace("\\", "/")
                pending_path = cand if _is_valid_rel_path(cand) else None
                continue
            if pending_path is not None:
                m_fence = FENCE_RE.match(stripped)
                if m_fence:
                    in_code, fence_len, buf = True, len(m_fence.group(1)), []
                    continue
                if stripped.startswith("#"):
                    pending_path = None
        else:
            m_end = FENCE_RE.match(stripped)
            if m_end and len(m_end.group(1)) >= fence_len and not m_end.group(2).strip():
                results.append((pending_path, "".join(buf)))
                pending_path, in_code, fence_len, buf = None, False, 0, []
            else:
                buf.append(line)
    return results


def _fuzzy_replace(source: str, search: str, replace: str) -> tuple[str, str | None]:
    search_norm = search.replace("\r\n", "\n").replace("\r", "\n")
    replace_norm = replace.replace("\r\n", "\n").replace("\r", "\n")

    count = source.count(search_norm)
    if count == 1:
        return source.replace(search_norm, replace_norm, 1), None
    if count > 1:
        return source, f"Найдено {count} одинаковых вхождений! Дай больше строк контекста."

    src_lines = [l.rstrip() for l in source.splitlines()]
    srch_lines = [l.rstrip() for l in search_norm.splitlines()]
    if not srch_lines:
        return source, "Блок SEARCH пустой."

    match_indices = [i for i in range(len(src_lines) - len(srch_lines) + 1) if src_lines[i : i + len(srch_lines)] == srch_lines]
    if not match_indices:
        return source, "Фрагмент кода из SEARCH не найден в файле."
    if len(match_indices) > 1:
        return source, f"Нестрогий поиск нашел {len(match_indices)} вхождений! Добавь контекст."

    idx = match_indices[0]
    raw_lines = source.splitlines(keepends=True)
    new_source = (
        "".join(raw_lines[:idx]) + replace_norm
        + ("\n" if replace_norm and not replace_norm.endswith("\n") else "")
        + "".join(raw_lines[idx + len(srch_lines) :])
    )
    return new_source, None


def apply_patch_file(target: Path, content: str, dry_run: bool = False) -> tuple[str, int, str | None]:
    sr_blocks = parse_search_replace_blocks(content)
    if not sr_blocks:
        tag = "UPD" if target.exists() else "NEW"
        clean_content = content.replace("\r\n", "\n").replace("\r", "\n")
        line_cnt = clean_content.count("\n") + (0 if clean_content.endswith("\n") or not clean_content else 1)
        if not dry_run:
            _write_utf8_atomic(target, clean_content)
        return tag, line_cnt, None

    if not target.exists():
        return "ERR", 0, "Файл не существует на диске для точечного патча."

    current_text = _read_utf8_norm(target)
    for i, (srch, repl) in enumerate(sr_blocks, 1):
        current_text, err = _fuzzy_replace(current_text, srch, repl)
        if err:
            return "ERR", 0, f"Блок #{i}: {err}"

    line_cnt = current_text.count("\n") + (0 if current_text.endswith("\n") or not current_text else 1)
    tag = f"PATCH ({len(sr_blocks)} блоков)"
    if not dry_run:
        _write_utf8_atomic(target, current_text)
    return tag, line_cnt, None


def apply_files(root: Path, files: list[tuple[str, str]], dry_run: bool = False) -> tuple[int, int]:
    if not files:
        print("⚠️ В .md файле не найдено блоков кода под заголовками вида: #### `path/to/file`")
        return 0, 0
    root_resolved = root.resolve()
    applied, errors = 0, 0
    for rel_str, content in files:
        target = (root_resolved / rel_str).resolve()
        try:
            target.relative_to(root_resolved)
        except ValueError:
            print(f"❌ Пропущен небезопасный путь: {rel_str}")
            errors += 1
            continue
        tag, line_cnt, err = apply_patch_file(target, content, dry_run=dry_run)
        prefix = "[DRY] " if dry_run else ""
        if err:
            print(f"❌ {prefix}{rel_str}: {err}")
            errors += 1
        else:
            print(f"✅ {prefix}[{tag}] {rel_str} ({line_cnt} строк)")
            applied += 1
    print(f"\n📊 Обработано: {applied} | Ошибок: {errors}")
    return applied, errors


def run_self_test() -> int:
    print("🧪 Запуск самотестирования apply_patch.py...\n")
    with tempfile.TemporaryDirectory() as tmpdir:
        root, target = Path(tmpdir), Path(tmpdir) / "demo/mod.py"
        md1 = "#### `demo/mod.py`\n```python\ndef a():\n    return 1\n\ndef b():\n    return 2\n```\n"
        app, err = apply_files(root, parse_markdown_patch(md1), dry_run=False)
        assert app == 1 and err == 0 and target.is_file(), "Тест 1 (NEW) упал"

        md_dry = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\n    return 1\n=======\n    return 99\n>>>>>>> REPLACE\n```\n"
        apply_files(root, parse_markdown_patch(md_dry), dry_run=True)
        assert "return 1" in _read_utf8_norm(target), "Тест 2 (dry-run) изменил файл!"

        target.write_bytes(b"def a():   \r\n    return 1\r\n\r\ndef b():\r\n    return 2\r\n")
        md_multi = (
            "#### `demo/mod.py`\n```python\n"
            "<<<<<<< SEARCH\ndef a():\n    return 1\n=======\ndef a():\n    return 10\n>>>>>>> REPLACE\n"
            "<<<<<<< SEARCH\ndef b():\n    return 2\n=======\ndef b():\n    return 20\n>>>>>>> REPLACE\n```\n"
        )
        app, err = apply_files(root, parse_markdown_patch(md_multi), dry_run=False)
        res_txt = _read_utf8_norm(target)
        assert app == 1 and err == 0 and "return 10" in res_txt and "return 20" in res_txt, "Тест 3 упал"

        target.write_bytes(b"x = 1\nx = 1\n")
        md_dup = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n```\n"
        _, err = apply_files(root, parse_markdown_patch(md_dup), dry_run=False)
        assert err == 1 and _read_utf8_norm(target) == "x = 1\nx = 1\n", "Тест 4 (дубли) упал"

        md_miss = "#### `demo/mod.py`\n```python\n<<<<<<< SEARCH\ny = 999\n=======\ny = 0\n>>>>>>> REPLACE\n```\n"
        _, err = apply_files(root, parse_markdown_patch(md_miss), dry_run=False)
        assert err == 1, "Тест 5 (отсутствующий блок) упал"
    print("\n🎉 ВСЕ 5 ТЕСТОВ ПРОЙДЕНЫ! Патчер работает как швейцарские часы.")
    return 0


def main():
    args = sys.argv[1:]
    if "--self-test" in args:
        sys.exit(run_self_test())
    if "--gui" in args:
        import patcher_gui
        patcher_gui.launch_gui()
        sys.exit(0)

    dry_run = "--dry-run" in args
    md_args = [a for a in args if not a.startswith("-")]
    patch_file = Path(md_args[0]) if md_args else Path("patch.md")
    if not patch_file.is_file():
        print(f"❌ Файл '{patch_file}' не найден. Создай patch.md и вставь туда ответ с кодом.")
        sys.exit(1)

    parsed = parse_markdown_patch(_read_utf8_norm(patch_file))
    _, errors = apply_files(Path.cwd(), parsed, dry_run=dry_run)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
```

#### `tests_smoke.py`
```python
<<<<<<< SEARCH
def test_win_cache_safety():
    from core.win_cache_api import get_memory_breakdown, purge_windows_cache, IS_WINDOWS
    mem = get_memory_breakdown()
    assert isinstance(mem, dict) and 'free_mb' in mem and 'standby_mb' in mem
    if not IS_WINDOWS:
        ok, _, _ = purge_windows_cache()
        assert ok is False
=======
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
>>>>>>> REPLACE
```

---

Закидывай в **`patch.md`** (последний раз руками!), прогоняй:
```powershell
python apply_patch.py
python v
python tests_smoke.py
```
А после этого можешь вообще забыть про `patch.md` — просто запускай **`python apply_patch.py --gui`**, ставь галочку **«👁️ Ловить патчи из буфера»** и жми **«🚀 ПРИМЕНИТЬ ПАТЧ»** в один клик! И в `tbr PRO` зацени новую кнопку **«🛡️ Перезапустить от Администратора»**! 🚀