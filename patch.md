### План (Пачка 3 — живой конструктор Rainmeter поверх обоев, UI и проверка проекта)
1. `web/templates/partials/tab_rainmeter.html` *(новый)* — панель проверки/докачки Rainmeter, 3 макета размера, переключатель `МБ/с` / `Мбит/с`, кастомизация внешнего вида (цвета, прозрачность, Frosted Glass, скругление, отступы, шрифт) и живое превью на фоне обоев.
2. `web/templates/partials/tab_tools.html` — подключаем карточку конструктора Rainmeter на вкладке «Инструменты».
3. `web/static/rainmeter_ui.js` *(новый)* — мгновенное интерактивное обновление превью, синхронизация с темой `tbr`, проверка/скачивание компонентов, установка в один клик и экспорт `.rmskin`.
4. `web/templates/index.html` — подключаем `rainmeter_ui.js`.
5. `web/static/common.js` — автозагрузка конструктора Rainmeter при переходе и обновлении вкладки `tools`.
6. `v` — добавляем `VERSION` и все новые файлы Rainmeter-конструктора в `REQUIRED_FILES`.

---

#### `web/templates/partials/tab_rainmeter.html` *(новый файл)*
```html
<!-- Конструктор десктопного виджета Rainmeter -->
<div class="card admin-only" id="rainmeter-card" style="grid-column: 1 / -1;">
    <div class="row-between mb-8">
        <div class="row-gap" style="flex-wrap:wrap;">
            <div class="card-title" style="margin:0;">🖥️ ВИДЖЕТ ДЛЯ РАБОЧЕГО СТОЛА (RAINMETER)</div>
            <span id="rm-env-badge" class="badge badge-pause">Проверка...</span>
            <span id="rm-viewer-badge" class="badge badge-dl" title="В конфиг вшивается только read-only токен Viewer">🔒 Токен: Viewer</span>
        </div>
        <div class="row-gap" style="flex-wrap:wrap;">
            <button class="btn btn-secondary btn-xs" onclick="prepareRainmeterParts()">🔎 Проверить и скачать недостающие части</button>
            <button id="rm-btn-launch-inst" class="btn btn-xs hidden" onclick="launchRainmeterExe()">🚀 Запустить установщик</button>
            <button id="rm-btn-install" class="btn btn-xs" onclick="installRainmeterLocal()">⚡ Установить в Rainmeter</button>
            <button class="btn btn-secondary btn-xs" onclick="downloadRmskinPkg()">📦 Скачать .rmskin</button>
        </div>
    </div>

    <div id="rm-env-status-box" class="card mb-10" style="background:var(--bg-input); padding:8px 12px; font-size:12px;">
        Проверка окружения Rainmeter...
    </div>

    <div class="tuner-columns-grid">
        <!-- Левая колонка: Настройки конструктора -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">⚙️ МАКЕТ И МОДУЛИ</span>
                <button class="btn btn-xs" onclick="saveRainmeterCfg()">💾 Сохранить</button>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Макет размера</span>
                    <select id="rm-layout" class="form-control" onchange="onRmCfgChange()">
                        <option value="compact">Компактный (скорость + диск)</option>
                        <option value="standard">Стандартный (+ канал, qB, тюнер)</option>
                        <option value="radar">Расширенный («Сидбокс-радар» + график + Топ-3)</option>
                    </select>
                </div>
                <div class="tuner-field">
                    <span class="lbl-micro">Единицы скорости</span>
                    <select id="rm-speed-unit" class="form-control" onchange="onRmCfgChange()">
                        <option value="mbs">МБ/с (MiB/s)</option>
                        <option value="mbps">Мбит/с (Mbit/s)</option>
                    </select>
                </div>
            </div>

            <div class="row-wrap mb-8" style="gap:10px;">
                <label class="lbl-xs pointer"><input id="rm-show-speed" type="checkbox" checked onchange="onRmCfgChange()"> Скорость Up/DL</label>
                <label class="lbl-xs pointer"><input id="rm-show-chan" type="checkbox" checked onchange="onRmCfgChange()"> Полоса канала %</label>
                <label class="lbl-xs pointer"><input id="rm-show-disk" type="checkbox" checked onchange="onRmCfgChange()"> Место на диске</label>
                <label class="lbl-xs pointer"><input id="rm-show-qb" type="checkbox" checked onchange="onRmCfgChange()"> Статус qB и алерты</label>
                <label class="lbl-xs pointer"><input id="rm-show-tuner" type="checkbox" checked onchange="onRmCfgChange()"> Режим авто-тюнера</label>
                <label class="lbl-xs pointer"><input id="rm-show-graph" type="checkbox" checked onchange="onRmCfgChange()"> Мини-график</label>
                <label class="lbl-xs pointer"><input id="rm-show-top3" type="checkbox" checked onchange="onRmCfgChange()"> Топ-3 раздачи</label>
            </div>

            <div class="tuner-section-title">ВНЕШНИЙ ВИД И ПОВЕДЕНИЕ</div>
            <div class="tuner-fields-row mb-8">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Цветовая схема</span>
                    <select id="rm-theme-mode" class="form-control" onchange="syncRmThemeMode()">
                        <option value="custom">Свои цвета</option>
                        <option value="sync">Синхронизировать с темой tbr</option>
                    </select>
                </div>
                <div class="tuner-field"><span class="lbl-micro">Фон</span><input id="rm-bg-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#1A1A20" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Текст</span><input id="rm-txt-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#FFFFFF" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Акцент</span><input id="rm-acc-color" type="color" class="form-control" style="height:32px; padding:2px;" value="#2ECC71" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8 align-end">
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Прозрачность фона: <b id="rm-opacity-lbl">88%</b></span>
                    <input id="rm-opacity" type="range" min="0" max="100" value="88" oninput="onRmCfgChange()">
                </div>
                <label class="row-gap pointer lbl-xs no-wrap" style="padding-bottom:6px;">
                    <input id="rm-frosted" type="checkbox" checked onchange="onRmCfgChange()"> Матовое стекло (Win10/11)
                </label>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Скругление (px)</span><input id="rm-radius" type="number" min="0" max="30" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Отступы (px)</span><input id="rm-padding" type="number" min="4" max="32" value="12" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Шрифт (@Resources\Fonts)</span>
                    <select id="rm-font" class="form-control" onchange="onRmCfgChange()">
                        <option value="Segoe UI">Segoe UI</option>
                        <option value="Consolas">Consolas</option>
                        <option value="Arial">Arial</option>
                        <option value="Verdana">Verdana</option>
                        <option value="Tahoma">Tahoma</option>
                    </select>
                </div>
                <div class="tuner-field"><span class="lbl-micro">Размер</span><input id="rm-font-size" type="number" min="8" max="18" value="10" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
            </div>

            <div class="tuner-fields-row mb-8">
                <div class="tuner-field"><span class="lbl-micro">Опрос (1..10 с)</span><input id="rm-poll-sec" type="number" min="1" max="10" value="2" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field"><span class="lbl-micro">Порог диска (GiB)</span><input id="rm-disk-warn" type="number" min="0" value="20" class="form-control tuner-num-input" oninput="onRmCfgChange()"></div>
                <div class="tuner-field grow-1"><span class="lbl-micro">URL сервера (пусто = авто)</span><input id="rm-server-url" class="form-control" placeholder="http://127.0.0.1:5000"></div>
            </div>

            <div style="border-top:1px dashed var(--border); padding-top:6px;">
                <label class="row-gap pointer lbl-xs">
                    <input id="rm-enable-controls" type="checkbox" onchange="onRmCfgChange()">
                    <span>Опционально: быстрые кнопки на виджете (выкл по умолчанию)</span>
                </label>
                <div id="rm-controls-warn" class="lbl-xs orange-txt hidden" style="margin-top:4px;">
                    ⚠️ Внимание: скин Rainmeter хранится открытым текстом в Documents — по умолчанию вшивается только read-only Viewer-токен.
                </div>
            </div>
        </div>

        <!-- Правая колонка: Живое предпросмотр-окно поверх обоев -->
        <div class="tuner-box">
            <div class="row-between mb-8">
                <span class="lbl-sm" style="margin:0; font-weight:700;">🖼️ ЖИВОЕ ПРЕВЬЮ (РАБОЧИЙ СТОЛ)</span>
                <span class="lbl-xs muted-text">Обновляется мгновенно</span>
            </div>
            <div id="rm-preview-wallpaper" style="flex:1; min-height:290px; border-radius:8px; padding:18px; display:flex; align-items:center; justify-content:center; background: radial-gradient(circle at 20% 20%, #1e3a5f 0%, #0f172a 45%, #311042 100%); border:1px solid var(--border); overflow:hidden;">
                <div id="rm-preview-box" style="width:310px; border:1px solid rgba(255,255,255,0.14); transition:all 0.15s ease;"></div>
            </div>
        </div>
    </div>
</div>
```

---

#### `web/templates/partials/tab_tools.html`
```html
<!-- TAB 6: Инструменты -->
<div id="tab-tools" class="tab-content col-wide">
    <div class="tools-grid">
        {% include 'partials/tab_rainmeter.html' %}

        <div class="card admin-only">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🧯 АВАРИЙНЫЙ МАНИФЕСТ (DISASTER RECOVERY)</div>
                <button class="btn btn-xs" onclick="createManifestNow()">📥 Выгрузить сейчас</button>
            </div>
            <p class="muted-text mb-10">Компактный JSON со списком всех раздач, трекеров и готовыми magnet-ссылками. Хранятся только 2 последние копии.</p>
            <label class="row-gap pointer lbl-xs mb-10">
                <input type="checkbox" id="tools-manifest-weekly" onchange="toggleManifestWeeklyFromTools()">
                <span>Создавать резервный список еженедельно</span>
            </label>
            <div id="tools-manifest-list" class="col-gap" style="font-size:12px;"><span class="muted-text">Загрузка списка манифестов...</span></div>
        </div>

        <div class="card" id="tools-achievements-card">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🏆 АЧИВКИ И ЗАЛ СЛАВЫ СИДЕРА</div>
                <div class="row-gap">
                    <span id="ach-progress-badge" class="badge badge-up">0 / 11</span>
                    <button class="btn btn-secondary btn-xs" onclick="loadAchievements()">🔄</button>
                </div>
            </div>
            <div id="ach-grid" class="grid-2" style="gap:8px; max-height:280px; overflow-y:auto;"><span class="muted-text">Загрузка достижений...</span></div>
        </div>

        <div class="card admin-only">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🩺 ДОКТОР ОКРУЖЕНИЯ</div>
                <div class="row-gap">
                    <button class="btn btn-secondary btn-xs" onclick="runEnvDoctor()">🔎 Проверить</button>
                    <button id="btn-doctor-copy-md" class="btn btn-xs hidden" onclick="copyDoctorReport()">📋 Отчёт GitHub</button>
                </div>
            </div>
            <p class="muted-text mb-8">Проверка API qB, прав `BT_backup`, целостности 5 SQLite-БД (WAL) и рассинхрона времени.</p>
            <div id="doctor-results-box" style="font-size:12px;"><span class="muted-text">Нажмите «Проверить»</span></div>
        </div>

        <div class="card admin-only">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🛡️ СЕЙФ КОНФИГОВ qB (CONFIG VAULT)</div>
                <button class="btn btn-xs" onclick="createQbVaultBackup()">💾 Снимок</button>
            </div>
            <div class="row-gap mb-8">
                <input type="text" id="qb-vault-dir" class="form-control grow-1" placeholder="Папка конфигов qB (авто)">
                <button class="btn btn-secondary btn-xs" onclick="saveQbVaultDir()">Ок</button>
            </div>
            <div id="qb-vault-list" class="col-gap scroll-box" style="max-height:170px; font-size:12px;"><span class="muted-text">Загрузка...</span></div>
        </div>

        {% include 'partials/tab_net_ops.html' %}

        <div class="card admin-only" style="grid-column: 1 / -1;">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🔐 АКТИВНЫЕ СЕССИИ И БЕЗОПАСНОСТЬ</div>
                <div class="row-gap">
                    <button class="btn btn-secondary btn-xs" onclick="loadActiveSessions()">🔄</button>
                    <button class="btn btn-danger btn-xs" onclick="revokeOtherSessions()">🚪 Завершить остальные сессии</button>
                </div>
            </div>
            <div id="sessions-list-box" class="col-gap scroll-box" style="max-height:170px; font-size:12px;"><span class="muted-text">Загрузка...</span></div>
        </div>

        <div class="card admin-only" style="grid-column: 1 / -1;">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🗑️ КОРЗИНА SOFT-DELETE (_tbr_trash)</div>
                <button class="btn btn-secondary btn-xs" onclick="loadTrashItems()">🔄</button>
            </div>
            <div class="scroll-box" style="max-height:220px; border:1px solid var(--border); border-radius:6px;">
                <table>
                    <thead><tr><th>Объект / Исходный путь</th><th>Размер</th><th>Автоудаление</th><th>Действие</th></tr></thead>
                    <tbody id="trash-tbody"><tr><td colspan="4" class="center-msg">Загрузка...</td></tr></tbody>
                </table>
            </div>
        </div>

        {% include 'partials/tab_hygiene_cards.html' %}

        <div class="card admin-only" id="tools-orphan-card" style="grid-column: 1 / -1;">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">🧹 СКАНЕР «СИРОТ» НА ДИСКЕ (ORPHAN FILES FINDER)</div>
                <div class="row-gap">
                    <button class="btn btn-secondary btn-xs" onclick="scanOrphans()">🔎 Сканировать папки</button>
                    <button id="btn-delete-orphans" class="btn btn-danger btn-xs hidden" onclick="deleteSelectedOrphans()">🗑️ В корзину _tbr_trash</button>
                </div>
            </div>
            <div class="row-wrap mb-8" style="gap:8px;">
                <input type="text" id="orphan-custom-root" class="form-control grow-1" placeholder="Опционально: свой путь корневой папки (пусто = автоопределение из qB)">
                <span id="orphan-summary" class="badge badge-pause">Не сканировалось</span>
            </div>
            <div id="orphan-roots-info" class="lbl-xs muted-text mb-8"></div>
            <div class="scroll-box" style="max-height:260px; border:1px solid var(--border); border-radius:6px;">
                <table>
                    <thead><tr><th style="width:28px;"><input type="checkbox" id="orphan-chk-all" onchange="toggleAllOrphans(this)"></th><th>Имя / Путь</th><th>Тип</th><th>Размер</th><th>Изменён</th></tr></thead>
                    <tbody id="orphan-tbody"><tr><td colspan="5" class="center-msg">Нажмите «Сканировать папки»</td></tr></tbody>
                </table>
            </div>
        </div>

        <div class="card admin-only" id="tools-audit-card" style="grid-column: 1 / -1;">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">📜 ЛЕНТА СОБЫТИЙ / МИНИ-АУДИТ (ПОСЛЕДНИЕ 1000)</div>
                <div class="row-gap">
                    <select id="audit-cat-filter" class="form-control" style="width:150px; padding:3px 6px; font-size:12px;" onchange="loadAuditLog()">
                        <option value="">Все категории</option><option value="auth">🔑 Авторизация</option>
                        <option value="automation">🤖 Автопилот</option><option value="merger">🔀 Мерджер</option>
                        <option value="system">⚙️ Система</option>
                    </select>
                    <button class="btn btn-secondary btn-xs" onclick="loadAuditLog()">🔄</button>
                </div>
            </div>
            <div class="scroll-box" style="max-height:260px; border:1px solid var(--border); border-radius:6px;">
                <table>
                    <thead><tr><th>Время</th><th>Категория</th><th>Актор</th><th>Событие</th><th>Детали</th></tr></thead>
                    <tbody id="audit-tbody"><tr><td colspan="5" class="center-msg">Загрузка событий...</td></tr></tbody>
                </table>
            </div>
        </div>
    </div>
</div>
```

---

#### `web/static/rainmeter_ui.js` *(новый файл)*
```javascript
// web/static/rainmeter_ui.js
let _rmLastInstallerPath = '';
let _rmLiveSnap = null;

async function loadRainmeterTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const [stRes, snapRes] = await Promise.all([api('/api/rainmeter/status'), api('/api/widget/desktop')]);
        if (snapRes.ok) _rmLiveSnap = await snapRes.json();
        if (!stRes.ok) return;
        const d = await stRes.json();
        _applyRmEnvStatus(d.env || {});
        _applyRmCfgToForm(d.config || {});
        if (d.viewer_profile_name) {
            const vb = document.getElementById('rm-viewer-badge');
            if (vb) vb.textContent = `🔒 Токен: ${d.viewer_profile_name} (Viewer)`;
        }
        renderRainmeterPreview();
    } catch (e) {}
}

function _applyRmEnvStatus(env) {
    const badge = document.getElementById('rm-env-badge');
    const box = document.getElementById('rm-env-status-box');
    const instBtn = document.getElementById('rm-btn-install');
    if (!badge || !box) return;

    if (!env.local_supported) {
        badge.className = 'badge badge-stall';
        badge.textContent = 'Linux / Docker';
        if (instBtn) instBtn.disabled = true;
        box.innerHTML = `ℹ️ ${escapeHtml(env.message)} <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">rainmeter.net</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
        return;
    }

    if (instBtn) instBtn.disabled = false;
    if (env.rainmeter_installed) {
        badge.className = 'badge badge-up';
        badge.textContent = env.rainmeter_running ? '🟢 Rainmeter запущен' : '🟡 Rainmeter установлен';
        box.innerHTML = `
            ✅ <b>Rainmeter найден:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br>
            <span class="lbl-xs muted-text">Папка скинов: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>
        `;
    } else {
        badge.className = 'badge badge-err';
        badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `
            ⚠️ <b>Rainmeter не установлен на этом ПК.</b> Нажмите <b>«Проверить и скачать недостающие части»</b> справа или скачайте вручную:
            <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">Официальный сайт</a> •
            <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>
        `;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };
    sv('rm-layout', c.layout || 'standard');
    sv('rm-speed-unit', c.speed_unit || 'mbs');
    sc('rm-show-speed', c.show_speed); sc('rm-show-chan', c.show_channel_bar);
    sc('rm-show-disk', c.show_disk); sc('rm-show-qb', c.show_qb_status);
    sc('rm-show-tuner', c.show_tuner); sc('rm-show-graph', c.show_graph);
    sc('rm-show-top3', c.show_top3); sc('rm-enable-controls', c.enable_controls);
    sv('rm-theme-mode', c.theme_mode || 'custom');
    sv('rm-bg-color', c.bg_color || '#1A1A20');
    sv('rm-txt-color', c.text_color || '#FFFFFF');
    sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88);
    sc('rm-frosted', c.frosted_glass);
    sv('rm-radius', c.border_radius ?? 12);
    sv('rm-padding', c.padding ?? 12);
    sv('rm-font', c.font_name || 'Segoe UI');
    sv('rm-font-size', c.font_size ?? 10);
    sv('rm-poll-sec', c.poll_sec ?? 2);
    sv('rm-disk-warn', c.disk_warn_gb ?? 20);
    sv('rm-server-url', c.server_url || '');
    if (c.theme_mode === 'sync') syncRmThemeMode();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value;
    const gc = id => Boolean(document.getElementById(id)?.checked);
    return {
        layout: gv('rm-layout') || 'standard',
        speed_unit: gv('rm-speed-unit') || 'mbs',
        show_speed: gc('rm-show-speed'), show_channel_bar: gc('rm-show-chan'),
        show_disk: gc('rm-show-disk'), show_qb_status: gc('rm-show-qb'),
        show_tuner: gc('rm-show-tuner'), show_graph: gc('rm-show-graph'),
        show_top3: gc('rm-show-top3'), enable_controls: gc('rm-enable-controls'),
        theme_mode: gv('rm-theme-mode') || 'custom',
        bg_color: gv('rm-bg-color') || '#1A1A20',
        text_color: gv('rm-txt-color') || '#FFFFFF',
        accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: parseInt(gv('rm-opacity')) || 0,
        frosted_glass: gc('rm-frosted'),
        border_radius: parseInt(gv('rm-radius')) || 0,
        padding: parseInt(gv('rm-padding')) || 12,
        font_name: gv('rm-font') || 'Segoe UI',
        font_size: parseInt(gv('rm-font-size')) || 10,
        poll_sec: parseInt(gv('rm-poll-sec')) || 2,
        disk_warn_gb: parseInt(gv('rm-disk-warn')) || 20,
        server_url: (gv('rm-server-url') || '').trim()
    };
}

function syncRmThemeMode() {
    if (document.getElementById('rm-theme-mode')?.value === 'sync') {
        const cs = getComputedStyle(document.documentElement);
        const normHex = v => (/^#[0-9a-f]{6}$/i.test(v.trim()) ? v.trim() : null);
        const bg = normHex(cs.getPropertyValue('--bg-panel')), tx = normHex(cs.getPropertyValue('--text')), ac = normHex(cs.getPropertyValue('--accent'));
        if (bg) document.getElementById('rm-bg-color').value = bg;
        if (tx) document.getElementById('rm-txt-color').value = tx;
        if (ac) document.getElementById('rm-acc-color').value = ac;
    }
    onRmCfgChange();
}

function onRmCfgChange() {
    const op = document.getElementById('rm-opacity')?.value ?? 88;
    const opLbl = document.getElementById('rm-opacity-lbl');
    if (opLbl) opLbl.textContent = `${op}%`;
    document.getElementById('rm-controls-warn')?.classList.toggle('hidden', !document.getElementById('rm-enable-controls')?.checked);
    renderRainmeterPreview();
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || {
        qb_status: 'online', up_speed_mbs: 42.5, dl_speed_mbs: 3.1, up_speed_mbps: 356.5, dl_speed_mbps: 26.0,
        channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64,
        tuner_mode_name: 'Производительность', tuner_slots: 48, alert_text: 'OK',
        top1_name: 'Ubuntu 24.04 LTS ISO', top1_mbs: 18.4, top1_mbps: 154.3,
        top2_name: 'Debian 12 Netinst', top2_mbs: 11.2, top2_mbps: 93.9,
        top3_name: 'Arch Linux x86_64', top3_mbs: 6.8, top3_mbps: 57.0
    };
    const isMbps = c.speed_unit === 'mbps', unit = isMbps ? 'Mbit/s' : 'MiB/s';
    const upVal = isMbps ? s.up_speed_mbps : s.up_speed_mbs, dlVal = isMbps ? s.dl_speed_mbps : s.dl_speed_mbs;
    const rgb = typeof hexToRgb === 'function' ? hexToRgb(c.bg_color) : { r: 26, g: 26, b: 32 };
    const alpha = (c.bg_opacity / 100).toFixed(2);
    const w = c.layout === 'compact' ? 270 : (c.layout === 'standard' ? 310 : 340);

    box.style.width = `${w}px`;
    box.style.padding = `${c.padding}px`;
    box.style.borderRadius = `${c.border_radius}px`;
    box.style.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${alpha})`;
    box.style.color = c.text_color;
    box.style.fontFamily = `'${c.font_name}', sans-serif`;
    box.style.fontSize = `${c.font_size + 2}px`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';

    const warnDisk = s.disk_free_gb > 0 && s.disk_free_gb < c.disk_warn_gb;
    let html = `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.accent_color};">⚡ tbr PRO</b>` +
        (c.show_qb_status && c.layout !== 'compact' ? `<span style="font-size:${c.font_size}px; opacity:0.75;">${s.qb_status === 'offline' ? '🔴 offline' : '🟢 ' + escapeHtml(s.alert_text)}</span>` : '') + `</div>`;
    if (c.show_speed) html += `<div class="row-between" style="margin-bottom:6px;"><b>UP: ${upVal} ${unit}</b><span style="color:#3498db;">DL: ${dlVal} ${unit}</span></div>`;
    if (c.show_channel_bar && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75;">Канал: ${s.channel_pct}%</div><div style="height:5px; background:rgba(255,255,255,0.15); border-radius:3px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.channel_pct)}%; background:${c.accent_color}; border-radius:3px;"></div></div>`;
    if (c.show_disk) html += `<div style="font-size:${c.font_size}px; color:${warnDisk ? '#e74c3c' : '#e67e22'};">Диск ${escapeHtml(s.disk_path)} свободно ${s.disk_free_gb} GiB</div><div style="height:4px; background:rgba(255,255,255,0.12); border-radius:2px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.disk_used_pct)}%; background:${warnDisk ? '#e74c3c' : '#e67e22'}; border-radius:2px;"></div></div>`;
    if (c.show_tuner && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75; margin-bottom:6px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`;
    if (c.show_graph && c.layout === 'radar') html += `<svg viewBox="0 0 260 36" style="width:100%; height:36px; background:rgba(0,0,0,0.28); border-radius:4px; margin-bottom:6px;"><polyline fill="none" stroke="${c.accent_color}" stroke-width="2" points="0,28 35,24 70,18 105,22 140,10 175,14 210,8 260,12"/></svg>`;
    if (c.show_top3 && c.layout === 'radar') {
        [1, 2, 3].forEach(i => {
            const nm = s[`top${i}_name`] || '—', sp = isMbps ? s[`top${i}_mbps`] : s[`top${i}_mbs`];
            html += `<div style="font-size:${c.font_size}px; opacity:0.78; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${i}. ${escapeHtml(nm)} (${sp} ${unit})</div>`;
        });
    }
    if (c.enable_controls) html += `<div class="row-gap" style="margin-top:6px;"><span class="badge badge-pause">⏸️ Пауза</span><span class="badge badge-up">▶️ Пуск</span></div>`;
    box.innerHTML = html;
}

async function saveRainmeterCfg() {
    const res = await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    if (res.ok) alert('✅ Настройки конструктора Rainmeter сохранены');
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box');
    if (box) box.innerHTML = '⏳ Проверка Rainmeter, шрифтов и загрузка недостающих компонентов...';
    const res = await api('/api/rainmeter/prepare', 'POST');
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    if (d.downloaded?.path) {
        _rmLastInstallerPath = d.downloaded.path;
        document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden');
    }
    if (!res.ok || !d.success) return alert(d.error || 'Ошибка подготовки Rainmeter');
    alert('✅ Проверка завершена:\n' + (d.actions || []).join('\n'));
}

async function launchRainmeterExe() {
    if (!_rmLastInstallerPath) return;
    const res = await api('/api/rainmeter/launch_installer', 'POST', { path: _rmLastInstallerPath });
    const d = await res.json();
    alert(d.message || d.error);
}

async function installRainmeterLocal() {
    const res = await api('/api/rainmeter/install', 'POST', _collectRmCfg());
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    alert(d.message || d.error);
}

async function downloadRmskinPkg() {
    await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    window.location.href = '/api/rainmeter/download_rmskin';
}
```

---

#### `web/templates/index.html`
```html
<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
    <meta name="csrf-token" content="{{ csrf_token }}">
    <meta name="theme-color" content="#1a1a20">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <link rel="manifest" href="/manifest.json">
    <link rel="apple-touch-icon" href="/apple-touch-icon.png">
    <title>tbr PRO — Швейцарский нож qBittorrent</title>
    <link rel="stylesheet" href="/static/style.css?v={{ v }}">
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.min.js"></script>
</head>
<body>
<header>
    <div class="row-gap">
        <svg class="logo-svg" viewBox="0 0 48 48" fill="none">
            <rect width="48" height="48" rx="10" fill="#1A1A20"/>
            <path d="M26 6L12 26H24L20 42L36 22H24L26 6Z" fill="#2ECC71" stroke="#2ECC71" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <span class="logo-text">tbr PRO</span>
        <span id="qb-status-badge" class="badge badge-pause pointer" onclick="toggleQbPower()" data-i18n="qb_loading">⏳ qB...</span>
        <span id="tuner-header-badge" class="badge badge-pause pointer admin-only" onclick="switchTab('automation')" title="Адаптивный авто-тюнер qB">🎛️ Тюнер: Выкл</span>
        <button id="update-available-badge" class="btn btn-xs hidden" style="background:var(--warning); color:#000;" onclick="openUpdateModal(false)">⬆️ Доступно обновление</button>
    </div>
    <div class="nav-tabs">
        <button class="tab-btn active" data-tab="torrents" onclick="switchTab('torrents')" data-i18n="tab_torrents">⚡ Раздачи</button>
        <button class="tab-btn" data-tab="merger" onclick="switchTab('merger')" data-i18n="tab_merger">🔀 Подменщик</button>
        <button class="tab-btn" data-tab="summary" onclick="switchTab('summary')" data-i18n="tab_summary">📊 Сводка</button>
        <button class="tab-btn" data-tab="analytics" onclick="switchTab('analytics')" data-i18n="tab_analytics">📈 Аналитика</button>
        <button class="tab-btn" data-tab="automation" onclick="switchTab('automation')" data-i18n="tab_automation">🤖 Автопилот</button>
        <button class="tab-btn" data-tab="tools" onclick="switchTab('tools')" data-i18n="tab_tools">🛠️ Инструменты</button>
    </div>
    <div class="row-gap">
        <button class="btn btn-secondary" title="Палитра команд (Ctrl+K)" onclick="openCommandPalette()">🔍 Ctrl+K</button>
        <button id="btn-smart-freeze" class="btn btn-secondary admin-only" title="Заморозить/возобновить только активные раздачи" onclick="toggleSmartFreeze()">❄️ Заморозка</button>
        <button id="btn-snooze-timer" class="btn btn-secondary admin-only" title="Таймер сна для торрентов" onclick="openSnoozeModal()">😴 Сон</button>
        <button id="btn-panic-killswitch" class="btn btn-danger admin-only" title="Экстренная остановка всех раздач (на мобильном удерживайте 2с)" onclick="onPanicBtnClick()">🚨 Экстренная пауза</button>
        <button class="btn btn-secondary" title="Обновить текущую вкладку" onclick="refreshActiveTab()">↻</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
        <button class="btn btn-secondary" onclick="openCustomizeModal()">🎨 Оформление</button>
        <button class="btn btn-secondary" title="Сменить свой пароль" onclick="changeSelfPassword()">🔑</button>
        <button class="btn btn-secondary admin-only" onclick="openSettingsModal()" data-i18n="btn_settings">⚙️ Настройки</button>
        <button class="btn btn-secondary admin-only" onclick="restartQb()" data-i18n="btn_restart_qb">🔄 Перезапуск qB</button>
        {% if auth_enabled %}
        <a href="/logout" class="btn btn-danger" data-i18n="btn_logout">🚪 Выйти</a>
        {% endif %}
    </div>
</header>

<main>
    <div id="tab-torrents" class="tab-content active">
        <div class="torrent-left">
            <div class="table-toolbar">
                <input type="text" id="search-box" class="search-input" placeholder="🔍 Поиск раздач..." data-i18n-ph="search_ph" oninput="filterTorrents()">
                <select id="filter-tag-select" class="form-control" style="width:120px; font-size:12px;" onchange="filterTorrents()"><option value="">Все теги</option></select>
                <select id="filter-tracker-select" class="form-control" style="width:130px; font-size:12px;" onchange="filterTorrents()"><option value="">Все трекеры</option></select>
                <select id="filter-tracker-err-select" class="form-control" style="width:165px; font-size:12px;" onchange="filterTorrents()">
                    <option value="">Проблемы с трекерами</option><option value="any">⚠️ Любая ошибка</option>
                    <option value="unregistered">🚫 Не зарегистрирована</option><option value="auth">🔑 Ошибка passkey/авторизации</option>
                    <option value="timeout">⏱️ Превышен таймаут</option><option value="other">❓ Прочие ошибки</option>
                </select>
                <button class="btn btn-xs admin-only" onclick="openPreflightModal()">➕ Добавить</button>
                <button class="btn btn-secondary admin-only" onclick="scanDeadTorrents()" data-i18n="btn_scan_dead">🩺 Мёртвые</button>
                <button class="btn btn-secondary" onclick="loadTorrents(true)" data-i18n="btn_refresh">🔄</button>
            </div>
            <div id="saved-views-bar" class="row-wrap" style="padding:5px 12px; border-bottom:1px solid var(--border); gap:6px;"></div>
            <div id="bulk-actions-bar" class="row-between hidden" style="background:var(--bg-input); padding:6px 12px; border-bottom:1px solid var(--border);">
                <span class="lbl-xs">Выбрано раздач: <b id="bulk-selected-count" class="accent-txt">0</b></span>
                <div class="row-gap" style="gap:6px;">
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('stop')">⏸️ Пауза</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('start')">▶️ Пуск</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('addTags')">🏷️ +Тег</button>
                    <button class="btn btn-secondary btn-xs" onclick="bulkTorrentAction('removeTags')">✂️ -Тег</button>
                </div>
            </div>
            <div class="table-container">
                <table>
                    <thead>
                        <tr>
                            <th style="width:28px;"><input type="checkbox" onchange="toggleSelectAllVisible(this)" title="Выбрать все видимые"></th>
                            <th onclick="sortTable('name')"><span data-i18n="th_name">Имя раздачи</span> <span id="sort-icon-name"></span></th>
                            <th onclick="sortTable('size')"><span data-i18n="th_size">Размер</span> <span id="sort-icon-size"></span></th>
                            <th onclick="sortTable('uploaded')"><span data-i18n="th_uploaded">Отдано</span> <span id="sort-icon-uploaded"></span></th>
                            <th onclick="sortTable('ratio')"><span data-i18n="th_ratio">Ratio</span> <span id="sort-icon-ratio"></span></th>
                            <th onclick="sortTable('health_score')"><span>💎 Ценность</span> <span id="sort-icon-health_score"></span></th>
                            <th onclick="sortTable('state')"><span data-i18n="th_state">Состояние</span> <span id="sort-icon-state"></span></th>
                            <th onclick="sortTable('save_path')"><span data-i18n="th_path">Путь</span> <span id="sort-icon-save_path"></span></th>
                        </tr>
                    </thead>
                    <tbody id="torrents-tbody"><tr><td colspan="8" class="center-msg" data-i18n="loading_torrents">Загрузка раздач...</td></tr></tbody>
                </table>
            </div>
        </div>
        <div class="torrent-right">
            <div class="card">
                <div class="card-title" data-i18n="card_selected">ВЫБРАННАЯ РАЗДАЧА</div>
                <div id="selected-title" class="muted-text" style="margin-bottom: 10px; overflow:hidden; text-overflow:ellipsis;" data-i18n="select_left">Выберите раздачу слева</div>
                <div class="grid-3 mb-10">
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('stop')" data-i18n="btn_pause">⏸️ Пауза</button>
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('start')" data-i18n="btn_start">▶️ Пуск</button>
                    <button class="btn btn-secondary admin-only" onclick="torrentAction('setForceStart')" data-i18n="btn_force">⚡ Форс</button>
                </div>
                <button class="btn w-full center-btn mb-8" onclick="goToAnalyticsWithTorrent()" data-i18n="btn_forecast">🔮 Рассчитать прогноз</button>
                <button class="btn btn-secondary w-full center-btn mb-8" onclick="openTorrentInspectorModal()">🔬 Пиры, заметки и файлы</button>
                <div class="grid-2 mb-8">
                    <button class="btn btn-secondary center-btn admin-only" onclick="openTargetModal()">🎯 Цель</button>
                    <button class="btn btn-secondary center-btn admin-only" onclick="openExpirationModal()">⏳ Срок</button>
                </div>
                <div class="grid-2 mb-8">
                    <button class="btn btn-secondary center-btn admin-only" onclick="toggleSelectedSniper()">📡 Маячок</button>
                    <button class="btn btn-secondary center-btn admin-only" onclick="enqueueSelectedRecheck()">💽 Речек (очер.)</button>
                </div>
                <button class="btn btn-danger w-full center-btn admin-only" onclick="deleteSelectedTorrent()">🗑️ Удалить раздачу</button>
            </div>
            <div class="card danger-border admin-only">
                <div class="card-title" style="color: var(--danger);" data-i18n="card_seedbox">УПРАВЛЕНИЕ ВСЕМ СИДБОКСОМ</div>
                <p class="muted-text mb-10" data-i18n="seedbox_desc">Остановить или запустить все раздачи в клиенте:</p>
                <div class="col-gap">
                    <button class="btn btn-danger w-full center-btn" onclick="globalTorrentAction('stop')" data-i18n="btn_pause_all">⏸️ ОСТАНОВИТЬ ВСЕ</button>
                    <button class="btn w-full center-btn" onclick="globalTorrentAction('start')" data-i18n="btn_resume_all">▶️ ВОЗОБНОВИТЬ ВСЕ</button>
                </div>
            </div>
        </div>
    </div>

    <div id="tab-merger" class="tab-content col-center">
        <div id="smart-match-card" class="card mb-12">
            <div class="row-between mb-8">
                <div class="card-title" style="margin:0;">✨ НАЙДЕНЫ КАНДИДАТЫ НА ОБЪЕДИНЕНИЕ (SMART MATCH)</div>
                <button class="btn btn-secondary btn-xs" onclick="loadSmartMatchCandidates()">🔎 Обновить подбор</button>
            </div>
            <div id="smart-match-list" class="col-gap" style="max-height:160px; overflow-y:auto; font-size:12px;"><span class="muted-text">Поиск похожих раздач...</span></div>
        </div>
        <div class="card">
            <div class="card-title" data-i18n="card_merger">🔄 ПОДМЕНЩИК РАЗДАЧ (.FASTRESUME)</div>
            <p class="muted-text mb-10" data-i18n="merger_desc">qBittorrent выгружается перед подменой и перезапускается автоматически — бенкод не пострадает.</p>
            <div class="form-group"><label data-i18n="lbl_old_tor">1. Исходная раздача (старая):</label><select id="merger-old" class="form-control" onchange="onMergerSelectionChange()"></select></div>
            <div class="form-group"><label data-i18n="lbl_new_tor">2. Целевая раздача (приёмник):</label><select id="merger-new" class="form-control" onchange="onMergerSelectionChange()"></select></div>
            <div class="form-group"><label>3. Режим переноса статистики:</label><select id="merger-mode" class="form-control" onchange="updateMergerCalcPreview()"><option value="add" selected>➕ Сложить (рекомендуется, если на цели уже есть отдача)</option><option value="replace">🔄 Заменить (переписать статистику цели начисто)</option></select></div>
            <div id="merger-calc-preview" class="card mb-8" style="background:var(--bg-input); padding:8px 12px; border-radius:6px; border:1px solid var(--border);"><div class="row-between"><span class="lbl-xs">Итоговый расчёт отдачи:</span><b id="merger-calc-txt" class="accent-txt">—</b></div></div>
            <div id="merger-dup-warn" class="lbl-xs hidden mb-8" style="color:var(--warning); background:rgba(243,156,18,0.12); padding:6px 10px; border-radius:6px; border:1px solid rgba(243,156,18,0.3);">⚠️ Внимание: эти раздачи уже объединялись ранее!</div>
            <div class="form-group"><label data-i18n="lbl_del_mode">4. Исходная раздача после переноса:</label><select id="merger-delete-mode" class="form-control" onchange="onMergerDeleteModeChange()"><option value="none" data-i18n="del_mode_none">Не удалять (оставить всё)</option><option value="safe" data-i18n="del_mode_safe">Удалить всё (безопасно: с проверкой путей)</option><option value="force" data-i18n="del_mode_force">Удалить всё (принудительно: файлы с диска)</option></select></div>
            <div id="merger-force-warn" class="lbl-xs hidden" style="color: var(--danger); margin-bottom: 8px;" data-i18n="del_force_warn">⚠️ ОПАСНО: принудительный режим удалит файлы с диска, даже если пути исходника и получателя совпадают!</div>
            <div class="grid-2 mt-10"><button id="btn-merger-diff" class="btn btn-secondary w-full center-btn" onclick="openTorrentDiffModal()">🔍 Сравнить файлы раздач</button><button class="btn w-full center-btn" onclick="runMerger()" data-i18n="btn_merge">🚀 ПЕРЕНЕСТИ СТАТИСТИКУ</button></div>
        </div>
        <div class="card mt-12"><div class="card-title" data-i18n="card_op_log">ЛОГ ОПЕРАЦИИ</div><div id="merger-log" class="terminal" data-i18n="ready">Готов к работе...</div></div>
    </div>

    <div id="tab-summary" class="tab-content col-wide">
        <div class="grid-cards mb-12">
            <div class="card"><div class="lbl-sm" data-i18n="sum_count">Раздач:</div><div id="sum-count" class="val-lg">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_size">Общий объем:</div><div id="sum-size" class="val-lg">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_uploaded">Всего отдано:</div><div id="sum-uploaded" class="val-lg accent-txt">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_1h">Сумма за 1 час:</div><div id="sum-global-hour" class="val-md purple-txt">-</div><div id="sum-global-hour-speed" class="lbl-xs purple-txt">-</div><div id="sum-global-hour-note" class="lbl-xs muted-text"></div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_day">Объем в день:</div><div id="sum-global-day" class="val-md orange-txt">-</div><div id="sum-global-day-speed" class="lbl-xs orange-txt">-</div></div>
            <div class="card"><div class="lbl-sm" data-i18n="sum_ratio_h">Ratio/ч (всего / 24ч):</div><div id="sum-ratio-h" class="val-sm blue-txt">-</div></div>
        </div>
        <div id="summary-equivalents-bar" class="card mb-12 hidden" style="padding:8px 12px; font-size:12px;"></div>
        <div class="card row-wrap mb-12">
            <div class="grow-1"><label class="lbl-sm" data-i18n="lbl_search">Поиск:</label><input type="text" id="sum-filter-search" class="form-control" placeholder="Фильтр..." data-i18n-ph="filter_ph" oninput="applySummaryFilters()"></div>
            <div style="width:110px"><label class="lbl-sm" data-i18n="lbl_min_ratio">Мин. Ratio:</label><input type="number" step="0.5" id="sum-filter-ratio" class="form-control" oninput="applySummaryFilters()"></div>
            <div style="width:130px"><label class="lbl-sm" data-i18n="lbl_min_up">Мин. отдано (ГБ):</label><input type="number" id="sum-filter-uploaded" class="form-control" oninput="applySummaryFilters()"></div>
            <div class="row-gap" style="align-self:flex-end; flex-wrap:wrap;">
                <button id="btn-live-filter" class="btn btn-secondary" onclick="toggleSummaryLiveFilter()">📡 Прямой эфир</button>
                <button id="btn-last-seed-filter" class="btn btn-secondary" onclick="toggleSummaryLastSeedFilter()">🛡️ Последний сид</button>
                <button class="btn btn-secondary" onclick="sortSummary('health_score')">💎 По ценности</button>
                <button class="btn btn-secondary" onclick="loadSummary(true)" data-i18n="btn_refresh">🔄 Обновить</button>
                <button id="btn-toggle-mobile-cards" class="btn btn-secondary" onclick="toggleMobileCardsMode()">📋 Таблица</button>
                <div style="position:relative;"><button class="btn btn-secondary" onclick="toggleSummaryColsMenu()">🧱 Столбцы</button><div id="summary-cols-menu" class="card hidden" style="position:absolute; right:0; top:34px; z-index:50; min-width:160px;"></div></div>
                <button class="btn btn-secondary" onclick="resetSummaryFilters()" data-i18n="btn_reset">Сброс</button>
                <button class="btn" onclick="exportFilteredSummaryCSV()" data-i18n="btn_export_csv">📥 Экспорт выборки</button>
            </div>
        </div>
        <div id="summary-table-wrap" class="card flex-scroll"><table id="summary-table"><thead id="summary-thead"><tr id="summary-thead-row"></tr></thead><tbody id="summary-tbody"></tbody></table></div>
    </div>

    {% include 'partials/tab_analytics.html' %}
    {% include 'partials/tab_automation.html' %}
    {% include 'partials/tab_tools.html' %}
</main>

<footer class="app-footer">
    <a href="{{ releases_url }}" target="_blank" class="version-pill" title="Открыть релизы на GitHub">⚡ tbr PRO v{{ app_version }}</a>
    <a href="/kiosk" target="_blank" class="btn btn-secondary btn-xs">🖥️ Режим Киоск</a>
    <span id="autopilot-freeze-badge" class="badge badge-stall hidden">❄️ Автопилот заморожен</span>
    <button class="btn btn-secondary btn-xs admin-only" onclick="openUpdateModal(true)">🔄 Ченджлог и обновление</button>
</footer>

{% include 'partials/modals.html' %}

<div id="dry-run-modal" class="modal-backdrop"><div class="modal" style="max-width:740px; max-height:85vh; display:flex; flex-direction:column;">
    <div class="row-between mb-8"><div class="card-title" style="margin:0;">🧪 ПЕСОЧНИЦА АВТОПИЛОТА (DRY-RUN)</div><button class="btn btn-secondary btn-xs" onclick="document.getElementById('dry-run-modal').style.display='none'">✕</button></div>
    <div id="dry-run-summary" class="lbl-xs muted-text mb-8">—</div>
    <div class="scroll-box" style="flex:1; max-height:55vh; border:1px solid var(--border); border-radius:6px;">
        <table><thead><tr><th>Раздача / Правило</th><th>Ratio</th><th>Отдано</th><th>Планируемые действия</th></tr></thead><tbody id="dry-run-tbody"></tbody></table>
    </div>
</div></div>

<div id="qb-diff-modal" class="modal-backdrop"><div class="modal" style="max-width:780px; max-height:85vh; display:flex; flex-direction:column;">
    <div class="row-between mb-8"><div class="card-title" style="margin:0;">🔍 DIFF КОНФИГОВ qBITTORRENT</div><button class="btn btn-secondary btn-xs" onclick="document.getElementById('qb-diff-modal').style.display='none'">✕</button></div>
    <div class="row-wrap mb-8" style="gap:6px;">
        <select id="qb-diff-a" class="form-control grow-1" onchange="runQbConfigDiff()"></select>
        <select id="qb-diff-b" class="form-control grow-1" onchange="runQbConfigDiff()"></select>
        <select id="qb-diff-file" class="form-control" style="width:160px;" onchange="runQbConfigDiff()"><option>qBittorrent.ini</option><option>qBittorrent.conf</option><option>categories.json</option><option>watched_folders.json</option></select>
    </div>
    <pre id="qb-diff-out" class="terminal" style="height:320px; color:var(--text);">—</pre>
</div></div>

<div id="onboarding-modal" class="modal-backdrop"><div class="modal" style="max-width:480px;">
    <div class="card-title">🚀 МАСТЕР ПЕРВОГО ЗАПУСКА tbr PRO</div>
    <div id="onb-step-1"><p class="muted-text mb-10">Шаг 1/4: Автопоиск qBittorrent и окружения</p><div id="onb-probe-status" class="card mb-10" style="background:var(--bg-input); font-size:12px;">Проверка...</div><div class="row-between"><button class="btn btn-secondary" onclick="finishOnboarding(true)">Пропустить</button><button class="btn" onclick="_setOnbStep(2)">Далее →</button></div></div>
    <div id="onb-step-2" class="hidden"><p class="muted-text mb-10">Шаг 2/4: Подключение к WebUI qBittorrent</p><div class="grid-2 mb-8"><input id="onb-qb-ip" class="form-control" placeholder="IP"><input id="onb-qb-port" class="form-control" placeholder="Порт"></div><div class="grid-2 mb-10"><input id="onb-qb-user" class="form-control" placeholder="Логин (admin)"><input id="onb-qb-pass" type="password" class="form-control" placeholder="Пароль"></div><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(1)">← Назад</button><button class="btn" onclick="_setOnbStep(3)">Далее →</button></div></div>
    <div id="onb-step-3" class="hidden"><p class="muted-text mb-10">Шаг 3/4: Диски и потолок канала</p><div class="form-group"><label>Основной диск:</label><select id="onb-disk" class="form-control"></select></div><div class="form-group"><label>Потолок канала (Мбит/с):</label><input id="onb-mbps" type="number" class="form-control" value="1000"></div><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(2)">← Назад</button><button class="btn" onclick="_setOnbStep(4)">Далее →</button></div></div>
    <div id="onb-step-4" class="hidden"><p class="muted-text mb-12">Шаг 4/4: Всё готово к взлёту! Нажмите «Завершить», чтобы сохранить параметры и начать работу.</p><div class="row-between"><button class="btn btn-secondary" onclick="_setOnbStep(3)">← Назад</button><button class="btn" onclick="finishOnboarding(false)">✅ Завершить</button></div></div>
</div></div>

<script src="/static/common.js?v={{ v }}"></script>
<script src="/static/i18n_ru.js?v={{ v }}"></script>
<script src="/static/i18n_en.js?v={{ v }}"></script>
<script src="/static/i18n.js?v={{ v }}"></script>
<script src="/static/settings.js?v={{ v }}"></script>
<script src="/static/profiles.js?v={{ v }}"></script>
<script src="/static/customizer.js?v={{ v }}"></script>
<script src="/static/torrents_merger.js?v={{ v }}"></script>
<script src="/static/torrents.js?v={{ v }}"></script>
<script src="/static/summary.js?v={{ v }}"></script>
<script src="/static/analytics_logs.js?v={{ v }}"></script>
<script src="/static/analytics_insights.js?v={{ v }}"></script>
<script src="/static/smart_calc.js?v={{ v }}"></script>
<script src="/static/analytics_charts_render.js?v={{ v }}"></script>
<script src="/static/analytics.js?v={{ v }}"></script>
<script src="/static/tuner_ui.js?v={{ v }}"></script>
<script src="/static/tuner_rules_ui.js?v={{ v }}"></script>
<script src="/static/automation.js?v={{ v }}"></script>
<script src="/static/system_tools.js?v={{ v }}"></script>
<script src="/static/merger_tools.js?v={{ v }}"></script>
<script src="/static/timers_ui.js?v={{ v }}"></script>
<script src="/static/palette_targets.js?v={{ v }}"></script>
<script src="/static/social_ui.js?v={{ v }}"></script>
<script src="/static/safety_ui.js?v={{ v }}"></script>
<script src="/static/hygiene_ui.js?v={{ v }}"></script>
<script src="/static/rainmeter_ui.js?v={{ v }}"></script>
<script src="/static/phase3_ui.js?v={{ v }}"></script>
<script src="/static/phase4_ui.js?v={{ v }}"></script>
<script src="/static/hardcore_ui.js?v={{ v }}"></script>
</body>
</html>
```

---

#### `web/static/common.js`
```javascript
// web/static/common.js
const VALID_TABS = ['torrents', 'merger', 'summary', 'analytics', 'automation', 'tools'];
const CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content || '';

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

async function api(url, method = 'GET', body = null) {
    const opts = { method, headers: {} };
    if (method === 'POST') {
        opts.headers['X-CSRF-Token'] = CSRF_TOKEN;
        if (body !== null) {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(body);
        }
    }
    const res = await fetch(url, opts);
    if (res.status === 401) {
        window.location.href = '/login';
        throw new Error('Auth required');
    }
    return res;
}

function formatBytesJS(bytes) {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
    let val = parseFloat(bytes);
    let u = 0;
    while (val >= 1024 && u < units.length - 1) { val /= 1024; u++; }
    return `${val.toFixed(2)} ${units[u]}`;
}

function parseDateToTs(str) {
    if (!str || typeof str !== 'string' || str.includes('неизвестна')) return 0;
    const parts = str.trim().split(' ');
    if (parts.length < 2) return 0;
    const dmy = parts[0].split('.');
    const hm = parts[1].split(':');
    if (dmy.length !== 3 || hm.length !== 2) return 0;
    return new Date(parseInt(dmy[2]), parseInt(dmy[1]) - 1, parseInt(dmy[0]), parseInt(hm[0]), parseInt(hm[1])).getTime();
}

function switchTab(name, updateHash = true) {
    if (!VALID_TABS.includes(name)) name = 'torrents';
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.toggle('active', c.id === 'tab-' + name));
    if (updateHash && window.location.hash !== '#' + name) window.location.hash = name;

    if (name === 'torrents') loadTorrents();
    if (name === 'merger') loadMergerLists();
    if (name === 'summary') loadSummary();
    if (name === 'analytics') {
        loadAnalyticsTab();
        if (typeof loadDeepAnalyticsWidgets === 'function') loadDeepAnalyticsWidgets();
    }
    if (name === 'automation') {
        loadAutomation();
        if (typeof loadAutoExtrasTab === 'function') loadAutoExtrasTab();
    }
    if (name === 'tools') {
        if (typeof loadRainmeterTab === 'function') loadRainmeterTab();
        if (typeof loadToolsTab === 'function') loadToolsTab();
        if (typeof loadSafetyToolsTab === 'function') loadSafetyToolsTab();
        if (typeof loadNetOpsTab === 'function') loadNetOpsTab();
    }
}

function refreshActiveTab() {
    const active = document.querySelector('.tab-btn.active')?.dataset.tab || 'torrents';
    if (active === 'torrents') loadTorrents(true);
    else if (active === 'summary') loadSummary(true);
    else if (active === 'analytics') {
        loadAnalyticsTab();
        if (typeof loadDeepAnalyticsWidgets === 'function') loadDeepAnalyticsWidgets();
    } else if (active === 'automation') {
        loadAutomation();
        if (typeof loadAutoExtrasTab === 'function') loadAutoExtrasTab();
    } else if (active === 'merger') loadTorrents(true);
    else if (active === 'tools') {
        if (typeof loadRainmeterTab === 'function') loadRainmeterTab();
        if (typeof loadToolsTab === 'function') loadToolsTab();
        if (typeof loadSafetyToolsTab === 'function') loadSafetyToolsTab();
        if (typeof loadNetOpsTab === 'function') loadNetOpsTab();
    }
    checkQbStatus();
}

function syncTabWithHash() {
    const rawHash = (window.location.hash || '').replace('#', '').trim();
    switchTab(VALID_TABS.includes(rawHash) ? rawHash : 'torrents', false);
}
window.addEventListener('hashchange', syncTabWithHash);

document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (typeof openCommandPalette === 'function') openCommandPalette();
    }
});

document.addEventListener('DOMContentLoaded', async () => {
    applyI18n();
    await loadMeAndApplyRole();
    syncTabWithHash();
    if (typeof initSystemStatusAndUpdates === 'function') initSystemStatusAndUpdates();
    if (typeof initTimersUi === 'function') initTimersUi();
    setInterval(checkQbStatus, 5000);
});
```

---

#### `v`
```python
# VREIFY_PROJECT.PY
import os
import sys

REQUIRED_FILES = [
    "VERSION",
    "core/version.py", "core/ui_defaults.py", "core/app_state_db.py", "core/updater.py",
    "core/keep_awake.py", "core/reliability.py", "core/disaster_recovery.py",
    "core/torrent_diff.py", "core/orphan_scanner.py", "core/private_vault.py",
    "core/smart_timers.py", "core/dnd_digest.py", "core/smart_tagging.py",
    "core/torrent_targets.py", "core/tracker_inspector.py", "core/health_score.py",
    "core/analytics_insights.py", "core/records_service.py", "core/achievements.py",
    "core/disk_monitor.py", "core/sessions.py", "core/soft_trash.py",
    "core/config_vault.py", "core/env_doctor.py", "core/profiles_auth.py",
    "core/qb_actions.py", "core/automation_eval.py", "core/history_queries.py",
    "core/tuner_presets.py", "core/tuner_db.py", "core/tuner_telemetry.py",
    "core/tuner_switcher.py", "core/tuner_engine.py",
    "core/desktop_snapshot.py", "core/rainmeter_env.py", "core/rainmeter_gen.py",
    "core/hygiene_trackers.py", "core/hygiene_disk.py", "core/torrent_archiver.py",
    "core/tracker_replacer.py", "core/batch_relocate.py", "core/path_remapper.py",
    "core/network_tools.py", "core/webhooks_bundler.py", "core/undo_presets.py",
    "core/preflight_inbox.py", "core/autopilot_extras.py", "core/saved_views.py",
    "core/deep_analytics.py", "core/swarm_analytics.py", "core/wrapped_service.py",
    "core/lineage_notes_events.py", "core/file_fts_index.py",
    "core/hdd_smart_queue.py", "core/rss_dedup.py", "core/mediainfo_lite.py",
    "web/errors.py",
    "web/routes/system_bp.py", "web/routes/tools_bp.py", "web/routes/timers_bp.py",
    "web/routes/insights_bp.py", "web/routes/social_bp.py", "web/routes/safety_bp.py",
    "web/routes/hygiene_bp.py", "web/routes/batch_bp.py", "web/routes/net_ops_bp.py",
    "web/routes/inbox_ops_bp.py", "web/routes/deep_analytics_bp.py",
    "web/routes/ux_bp.py", "web/routes/hardcore_bp.py", "web/routes/merger_bp.py",
    "web/routes/tuner_bp.py", "web/routes/rainmeter_bp.py",
    "web/templates/error.html", "web/templates/kiosk.html",
    "web/templates/partials/tab_tools.html", "web/templates/partials/tab_hygiene_cards.html",
    "web/templates/partials/tab_net_ops.html", "web/templates/partials/tab_auto_extras.html",
    "web/templates/partials/tab_analytics_deep.html", "web/templates/partials/modal_system.html",
    "web/templates/partials/tab_tuner.html", "web/templates/partials/tab_rainmeter.html",
    "web/static/system_tools.js", "web/static/merger_tools.js", "web/static/timers_ui.js",
    "web/static/palette_targets.js", "web/static/analytics_insights.js", "web/static/social_ui.js",
    "web/static/smart_calc.js", "web/static/safety_ui.js", "web/static/hygiene_ui.js",
    "web/static/phase3_ui.js", "web/static/phase4_ui.js", "web/static/hardcore_ui.js",
    "web/static/torrents_merger.js", "web/static/analytics_charts_render.js",
    "web/static/tuner_ui.js", "web/static/tuner_rules_ui.js", "web/static/rainmeter_ui.js",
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
    print("✅ Тестовый импорт web.app и main прошёл успешно! Можно собирать .exe через build.bat.")
except Exception as e:
    print(f"❌ Ошибка импорта: {e}")
    sys.exit(1)
```

---

Кидай в `patch.md`, прогоняй `python apply_patch.py`, проверяй `python v` и жми `Ctrl+F5` в браузере → вкладка **🛠️ Инструменты**!

Что у нас теперь работает:
1. В конструкторе сразу видишь статус Rainmeter, можешь в 1 клик скачать установщик с GitHub (если не стоит), сразу покрутить цвета, прозрачность, Frosted Glass, макеты, шрифт — и тут же воткнуть в Rainmeter или скачать `.rmskin` с правильным 16-байтным бинарным футером.
2. В `tbr PRO` версия теперь живёт в `VERSION` и автоматически подхватывает тег/имя релиза при сборке на GitHub Actions.