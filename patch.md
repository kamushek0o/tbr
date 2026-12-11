В шапке размножились кнопки `[1000 (KB)]` и `[1024 (KiB)]` — целых 3 штуки подряд!  
Это произошло из-за того, что в `index.html` несколько раз накатили точечный патч или дубль строки перед `<button id="lang-toggle-btn">`.

### План
1. Привести правый блок кнопок в шапке `web/templates/index.html` к строго одной кнопке `[1024 (KiB)]` с уникальным ID `unit-toggle-btn`.
2. Оставить ровно 1 экземпляр каждой кнопки.

---

#### `web/templates/index.html`
```html
<<<<<<< SEARCH
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
=======
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
>>>>>>> REPLACE
```

*(Если Search/Replace по дублям не сойдётся, вот гарантированный блок шапки целиком:)*

#### `web/templates/index.html`
```html
<<<<<<< SEARCH
    <div class="row-gap">
        <button class="btn btn-secondary" title="Палитра команд (Ctrl+K)" onclick="openCommandPalette()">🔍 Ctrl+K</button>
        <button id="btn-smart-freeze" class="btn btn-secondary admin-only" title="Заморозить/возобновить только активные раздачи" onclick="toggleSmartFreeze()">❄️ Заморозка</button>
        <button id="btn-snooze-timer" class="btn btn-secondary admin-only" title="Таймер сна для торрентов" onclick="openSnoozeModal()">😴 Сон</button>
        <button id="btn-panic-killswitch" class="btn btn-danger admin-only" title="Экстренная остановка всех раздач (на мобильном удерживайте 2с)" onclick="onPanicBtnClick()">🚨 Экстренная пауза</button>
        <button class="btn btn-secondary" title="Обновить текущую вкладку" onclick="refreshActiveTab()">↻</button>
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
        <button class="btn btn-secondary" onclick="openCustomizeModal()">🎨 Оформление</button>
        <button class="btn btn-secondary" title="Сменить свой пароль" onclick="changeSelfPassword()">🔑</button>
        <button class="btn btn-secondary admin-only" onclick="openSettingsModal()" data-i18n="btn_settings">⚙️ Настройки</button>
        <button class="btn btn-secondary admin-only" onclick="restartQb()" data-i18n="btn_restart_qb">🔄 Перезапуск qB</button>
        {% if auth_enabled %}
        <a href="/logout" class="btn btn-danger" data-i18n="btn_logout">🚪 Выйти</a>
        {% endif %}
    </div>
=======
    <div class="row-gap">
        <button class="btn btn-secondary" title="Палитра команд (Ctrl+K)" onclick="openCommandPalette()">🔍 Ctrl+K</button>
        <button id="btn-smart-freeze" class="btn btn-secondary admin-only" title="Заморозить/возобновить только активные раздачи" onclick="toggleSmartFreeze()">❄️ Заморозка</button>
        <button id="btn-snooze-timer" class="btn btn-secondary admin-only" title="Таймер сна для торрентов" onclick="openSnoozeModal()">😴 Сон</button>
        <button id="btn-panic-killswitch" class="btn btn-danger admin-only" title="Экстренная остановка всех раздач (на мобильном удерживайте 2с)" onclick="onPanicBtnClick()">🚨 Экстренная пауза</button>
        <button class="btn btn-secondary" title="Обновить текущую вкладку" onclick="refreshActiveTab()">↻</button>
        <button id="unit-toggle-btn" class="btn btn-secondary" title="Переключить единицы: 1024 (KiB/MiB) vs 1000 (KB/MB)" onclick="toggleUnitSystem()">📐 1024 (KiB)</button>
        <button id="lang-toggle-btn" class="btn btn-secondary" onclick="toggleLang()">🌐 RU</button>
        <button class="btn btn-secondary" onclick="openCustomizeModal()">🎨 Оформление</button>
        <button class="btn btn-secondary" title="Сменить свой пароль" onclick="changeSelfPassword()">🔑</button>
        <button class="btn btn-secondary admin-only" onclick="openSettingsModal()" data-i18n="btn_settings">⚙️ Настройки</button>
        <button class="btn btn-secondary admin-only" onclick="restartQb()" data-i18n="btn_restart_qb">🔄 Перезапуск qB</button>
        {% if auth_enabled %}
        <a href="/logout" class="btn btn-danger" data-i18n="btn_logout">🚪 Выйти</a>
        {% endif %}
    </div>
>>>>>>> REPLACE
```