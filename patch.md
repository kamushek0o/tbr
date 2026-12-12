Отличная и своевременная доработка! Теперь пользователь сам выбирает, как системе оценивать свободную память — честно по Диспетчеру задач Windows («Доступная», `available = free + standby`, чтобы тюнер не паниковал на пустом месте из-за дискового кэша) или строго по «Чистой» (`free`).

### План
1. **Конфиг и телеметрия бэкенда (`utils/config.py`, `core/tuner/tuner_telemetry.py`):**
   - Добавляем параметр `RAM_Metric_Mode` (`available` по умолчанию или `free`).
   - В телеметрии отдаём обе метрики: `ram_avail_pct`, `ram_free_pct`, гигабайты (`ram_used_gb`, `ram_cached_gb`, `ram_avail_gb`, `ram_total_gb`), а в `ram_free` подставляем выбранную пользователем — поэтому авто-тюнер #58 сразу опирается на неё.
2. **Настройки бэкенда и эндпоинты (`web/routes/settings_bp.py`, `web/routes/tuner_bp.py`):**
   - Прокидываем `ram_metric_mode` в сохранение и чтение настроек тюнера/системы.
3. **Фронтенд и подсказка (`web/templates/partials/tab_tuner.html`, `web/static/tuner_ui.js`, `web/static/tuner_rules_ui.js`):**
   - В карточке «Запас памяти (RAM)» выводим подпись выбранного режима и подробный `title`: `Используется: X ГБ | Кэш: Y ГБ | Доступно: Z ГБ`.
   - Добавляем переключатель режима прямо в настройки тюнера рядом с общими параметрами.

---

#### `utils/config.py`
```python
<<<<<<< SEARCH
            'Max_Channel_Mbps': '1000'
=======
            'Max_Channel_Mbps': '1000',
            'RAM_Metric_Mode': 'available'
>>>>>>> REPLACE
```

#### `core/tuner/tuner_telemetry.py`
```python
<<<<<<< SEARCH
        disk_raw, disk_label = self._measure_disk_busy(dt_ms, live, target_disk)
        cpu_ext_raw, ram_free_raw, net_ext_raw = 0.0, 100.0, 0.0

        if HAS_PSUTIL:
            try:
                tot_cpu = psutil.cpu_percent(interval=None)
                cores = max(1, psutil.cpu_count(logical=True) or 1)
                qb_p = self._get_qb_process()
                qb_cpu_norm = (qb_p.cpu_percent(interval=None) / cores) if qb_p else 0.0
                cpu_ext_raw = max(0.0, tot_cpu - qb_cpu_norm)
            except Exception:
                pass
            try:
                vm = psutil.virtual_memory()
                ram_free_raw = (vm.available / max(1, vm.total)) * 100.0
            except Exception:
                pass
=======
        disk_raw, disk_label = self._measure_disk_busy(dt_ms, live, target_disk)
        cpu_ext_raw, ram_free_raw, net_ext_raw = 0.0, 100.0, 0.0
        ram_avail_raw = 100.0
        used_gb, cached_gb, avail_gb, tot_gb = 0.0, 0.0, 0.0, 0.0

        if HAS_PSUTIL:
            try:
                tot_cpu = psutil.cpu_percent(interval=None)
                cores = max(1, psutil.cpu_count(logical=True) or 1)
                qb_p = self._get_qb_process()
                qb_cpu_norm = (qb_p.cpu_percent(interval=None) / cores) if qb_p else 0.0
                cpu_ext_raw = max(0.0, tot_cpu - qb_cpu_norm)
            except Exception:
                pass
            try:
                vm = psutil.virtual_memory()
                tot_b = max(1, vm.total)
                ram_avail_raw = (vm.available / tot_b) * 100.0
                ram_pure_free_raw = (getattr(vm, 'free', vm.available) / tot_b) * 100.0
                
                metric_mode = cfg.get('RAM_Metric_Mode', 'available').strip().lower()
                ram_free_raw = ram_pure_free_raw if metric_mode == 'free' else ram_avail_raw
                
                tot_gb = round(vm.total / (1024 ** 3), 1)
                used_gb = round(vm.used / (1024 ** 3), 1)
                avail_gb = round(vm.available / (1024 ** 3), 1)
                cached_b = getattr(vm, 'cached', 0) or max(0, vm.available - getattr(vm, 'free', 0))
                cached_gb = round(cached_b / (1024 ** 3), 1)
            except Exception:
                pass
>>>>>>> REPLACE
<<<<<<< SEARCH
        return {
            'psutil_available': HAS_PSUTIL,
            'disk_busy': round(ema_disk, 1), 'monitored_disk_label': disk_label,
            'cpu_ext': round(ema_cpu, 1), 'ram_free': round(ema_ram, 1),
            'net_ext_bps': int(ema_net_ext), 'net_ext_pct': round(net_ext_pct, 1),
            'qb_up_bps': int(ema_qb_up), 'channel_pct': round(chan_pct, 1),
            'active_up_peers': active_up_peers, 'slots_fill_pct': round(slots_fill_pct, 1),
            'max_channel_bps': int(max_chan_bps)
        }
=======
        ram_mode = cfg.get('RAM_Metric_Mode', 'available').strip().lower()
        return {
            'psutil_available': HAS_PSUTIL,
            'disk_busy': round(ema_disk, 1), 'monitored_disk_label': disk_label,
            'cpu_ext': round(ema_cpu, 1),
            'ram_free': round(ema_ram, 1),
            'ram_mode': ram_mode,
            'ram_mode_label': 'Доступно' if ram_mode == 'available' else 'Чистая',
            'ram_used_gb': used_gb,
            'ram_cached_gb': cached_gb,
            'ram_avail_gb': avail_gb,
            'ram_total_gb': tot_gb,
            'ram_tooltip': f"Используется: {used_gb} ГБ | Кэш: {cached_gb} ГБ | Доступно: {avail_gb} ГБ (всего {tot_gb} ГБ)",
            'net_ext_bps': int(ema_net_ext), 'net_ext_pct': round(net_ext_pct, 1),
            'qb_up_bps': int(ema_qb_up), 'channel_pct': round(chan_pct, 1),
            'active_up_peers': active_up_peers, 'slots_fill_pct': round(slots_fill_pct, 1),
            'max_channel_bps': int(max_chan_bps)
        }
>>>>>>> REPLACE
```

#### `web/routes/tuner_bp.py`
```python
<<<<<<< SEARCH
    if d.get('override_policy') in ('2h', 'until_window', 'until_rule'):
        upd['manual_override_policy'] = d['override_policy']
    update_tuner_state(**upd)
    return jsonify({'success': True})
=======
    if d.get('override_policy') in ('2h', 'until_window', 'until_rule'):
        upd['manual_override_policy'] = d['override_policy']
    if 'ram_metric_mode' in d:
        m = str(d['ram_metric_mode']).strip().lower()
        if m in ('available', 'free'):
            cfg.set('RAM_Metric_Mode', m)
            cfg.save()
    update_tuner_state(**upd)
    return jsonify({'success': True})
>>>>>>> REPLACE
```

#### `web/templates/partials/tab_tuner.html`
```html
<<<<<<< SEARCH
        <div class="tuner-stat-card"><div class="lbl-xs muted-text no-wrap">Запас памяти (RAM)</div><div id="tel-ram" class="val-sm">—</div></div>
=======
        <div class="tuner-stat-card pointer" id="tel-ram-card" title="Загрузка памяти...">
            <div class="lbl-xs muted-text no-wrap" id="tel-ram-lbl">Запас памяти (RAM)</div>
            <div id="tel-ram" class="val-sm">—</div>
        </div>
>>>>>>> REPLACE
<<<<<<< SEARCH
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Если я переключил вручную:</span>
                    <select id="tr-ov-policy" class="form-control">
                        <option value="2h">Уступать 2 часа</option>
                        <option value="until_window">До конца текущего окна</option>
                        <option value="until_rule">Пока не сработает правило</option>
                    </select>
                </div>
            </div>
=======
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Если я переключил вручную:</span>
                    <select id="tr-ov-policy" class="form-control">
                        <option value="2h">Уступать 2 часа</option>
                        <option value="until_window">До конца текущего окна</option>
                        <option value="until_rule">Пока не сработает правило</option>
                    </select>
                </div>
                <div class="tuner-field grow-1">
                    <span class="lbl-micro">Метрика RAM для тюнера:</span>
                    <select id="tr-ram-metric-mode" class="form-control">
                        <option value="available">Доступно (Free + Standby кэш, реком.)</option>
                        <option value="free">Чистая свободная (только Free)</option>
                    </select>
                </div>
            </div>
>>>>>>> REPLACE
```

#### `web/static/tuner_ui.js`
```javascript
<<<<<<< SEARCH
            const pSec = document.getElementById('tr-poll-sec'); if (pSec) pSec.value = _tunerState.poll_interval_sec || 3;
            const dSel = document.getElementById('tr-def-profile'); if (dSel) dSel.value = _tunerState.default_profile_id || 'performance';
            const ovSel = document.getElementById('tr-ov-policy'); if (ovSel) ovSel.value = _tunerState.manual_override_policy || '2h';
        }
=======
            const pSec = document.getElementById('tr-poll-sec'); if (pSec) pSec.value = _tunerState.poll_interval_sec || 3;
            const dSel = document.getElementById('tr-def-profile'); if (dSel) dSel.value = _tunerState.default_profile_id || 'performance';
            const ovSel = document.getElementById('tr-ov-policy'); if (ovSel) ovSel.value = _tunerState.manual_override_policy || '2h';
            const rModeSel = document.getElementById('tr-ram-metric-mode'); if (rModeSel) rModeSel.value = tel.ram_mode || 'available';
        }
>>>>>>> REPLACE
<<<<<<< SEARCH
        setTxt('tel-disk', tel.psutil_available === false ? 'нет psutil' : `${tel.disk_busy ?? 0}%`);
        setTxt('tel-cpu', `${tel.cpu_ext ?? 0}%`);
        setTxt('tel-ram', `${tel.ram_free ?? 0}%`);
        setTxt('tel-chan', `${tel.channel_pct ?? 0}%`);
=======
        setTxt('tel-disk', tel.psutil_available === false ? 'нет psutil' : `${tel.disk_busy ?? 0}%`);
        setTxt('tel-cpu', `${tel.cpu_ext ?? 0}%`);
        setTxt('tel-ram', `${tel.ram_free ?? 0}%`);
        if (tel.ram_mode_label) {
            setTxt('tel-ram-lbl', `Запас памяти (${tel.ram_mode_label})`);
        }
        const ramCard = document.getElementById('tel-ram-card');
        if (ramCard && tel.ram_tooltip) {
            ramCard.title = tel.ram_tooltip;
        }
        setTxt('tel-chan', `${tel.channel_pct ?? 0}%`);
>>>>>>> REPLACE
<<<<<<< SEARCH
async function saveTunerGlobalSettings() {
    const res = await api('/api/tuner/settings', 'POST', {
        poll_interval_sec: parseInt(document.getElementById('tr-poll-sec')?.value) || 3,
        default_profile_id: document.getElementById('tr-def-profile')?.value || 'performance',
        override_policy: document.getElementById('tr-ov-policy')?.value || '2h'
    });
=======
async function saveTunerGlobalSettings() {
    const res = await api('/api/tuner/settings', 'POST', {
        poll_interval_sec: parseInt(document.getElementById('tr-poll-sec')?.value) || 3,
        default_profile_id: document.getElementById('tr-def-profile')?.value || 'performance',
        override_policy: document.getElementById('tr-ov-policy')?.value || '2h',
        ram_metric_mode: document.getElementById('tr-ram-metric-mode')?.value || 'available'
    });
>>>>>>> REPLACE
```

---

### Ченджлог для `RELEASE_NOTES.md`

```markdown
# ⚡ tbr PRO v4.4.3 — "Configurable RAM Metric & Memory Tooltips"

### 🚀 What's New / English

A memory telemetry enhancement giving seedboxers full control over how free RAM is measured across the Auto-Tuner and dashboard widgets.

- **Configurable RAM Measurement Mode:** Added a toggle between **"Available (Free + Standby Cache, Recommended)"** and **"Pure Free (Zeroed pages only)"** in the Auto-Tuner settings.
  - By default, `psutil.virtual_memory().available` is used, matching the Windows Task Manager "Available" metric so background file caching doesn't prematurely squeeze active upload slots.
  - Alternatively, choose strict `free` if you run high-memory workloads requiring guaranteed zeroed physical pages.
- **Detailed Memory Tooltips:** Hovering over the RAM metric card in the Auto-Tuner now displays a real-time tooltip: `Used: X GB | Cache: Y GB | Available: Z GB (Total: W GB)`.

---

### 🚀 Что нового / Русский

Доработка мониторинга оперативной памяти с гибким выбором метрики для Авто-тюнера и виджетов.

- **Выбор метрики свободной памяти:** В настройках Авто-тюнера добавлен переключатель между **«Доступная (Free + Standby кэш, рекомендуется)»** и **«Чистая свободная (только Free)»**.
  - По умолчанию используется `psutil.virtual_memory().available` (соответствует строке «Доступно» в Диспетчере задач Windows): системный кэш чтения больше не триггерит ложные падения слотов отдачи.
  - При необходимости можно переключить на строгий учёт неразмеченной памяти (`free`).
- **Расширенная подсказка по памяти:** При наведении мыши на карточку запаса памяти в Авто-тюнере всплывает подсказка: `Используется: X ГБ | Кэш: Y ГБ | Доступно: Z ГБ (всего W ГБ)`.
```