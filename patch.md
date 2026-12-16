На скрине движок браузера (Firefox Mobile) словил `SyntaxError` на `await res.json()` — это значит, что `POST /api/smart_calc/target_time` вернул **пустое тело ответа** (или обрыв от VPN/прокси, или какой-то статус без JSON), а у нас в `runTargetTimeForecast()` парсинг `res.json()` стоял **до** проверки `!res.ok` и проверки на пустой текст.

Плюс на скрине видно, что соседние блоки («Трекеры», «Квота», «История раздач») тоже замерли на «Загрузка...» — похоже, что-то на сервере или на уровне прокси/VPN в этот момент отвалилось по таймауту или резануло ответ.

### План
1. Добавляем в `web/static/smart_calc.js` безопасный парсер `_safeReadJson(res)` через `res.text()` + `try/catch`.
2. Переводим `runSmartCalc()` и `runTargetTimeForecast()` на него, чтобы при пустом теле или HTML-странице от прокси вместо краша `JSON.parse` сразу показывался реальный HTTP-статус и причина.

#### `web/static/smart_calc.js`
```javascript
// web/static/smart_calc.js
let lastForecastData = null;
let lastTargetTimeData = null;
let _stDate = null;
let _stHour = 12, _stMin = 0, _stTimer = null, _stReqId = 0;
function debouncedTargetTimeForecast() { clearTimeout(_stTimer); _stTimer = setTimeout(runTargetTimeForecast, 350); }

async function _safeReadJson(res) {
    const txt = await res.text();
    if (!txt || !txt.trim()) return { _empty: true };
    try { return JSON.parse(txt); }
    catch (e) { return { _parseErr: true, _raw: txt.trim().slice(0, 120) }; }
}

function populateAnalyticsSelectors() {
    const fill = (selId) => {
        const sel = document.getElementById(selId);
        if (!sel) return;
        const cur = sel.value;
        sel.innerHTML = '';
        const frag = document.createDocumentFragment();
        const def = document.createElement('option');
        def.value = 'all'; def.textContent = t('whole_seedbox');
        frag.appendChild(def);
        rawSummaryItems.forEach(item => {
            const opt = document.createElement('option');
            opt.value = item.hash_id; opt.textContent = `📦 ${item.name}`;
            frag.appendChild(opt);
        });
        sel.appendChild(frag);
        if (cur) sel.value = cur;
    };
    fill('smart-calc-target-type');
    fill('history-torrent-select');
}

function onSmartCalcTargetChange() {
    const val = document.getElementById('smart-calc-target-type').value;
    document.getElementById('smart-calc-goal-label').textContent = val === 'all' ? t('goal_lbl_all') : t('goal_lbl_one');
    document.getElementById('smart-calc-goal').placeholder = val === 'all' ? t('goal_ph_all') : t('goal_ph_one');
}

async function runSmartCalc() {
    const term = document.getElementById('smart-calc-terminal');
    const targetVal = document.getElementById('smart-calc-target-type').value;
    const isAll = (targetVal === 'all');
    const goal = document.getElementById('smart-calc-goal').value.trim();
    const speed = document.getElementById('smart-calc-speed').value.trim();
    if (!goal) { term.textContent = t('err_no_goal'); return; }
    term.textContent = t('calc_running');
    let d;
    try {
        const res = await api('/api/smart_calc', 'POST', { target_type: isAll ? 'all' : 'torrent', hash: isAll ? '' : targetVal, target: goal, speed });
        d = await _safeReadJson(res);
        if (!res.ok) { term.textContent = d.error ? t('err_prefix', { msg: d.error }) : t('http_err', { status: res.status }); return; }
        if (d._empty || d._parseErr) { term.textContent = `❌ Пустой/некорректный ответ (HTTP ${res.status})`; return; }
    } catch (err) { term.textContent = t('net_err', { msg: err.message }); return; }

    const btnTable = document.getElementById('btn-toggle-forecast-table');
    const btnCsv = document.getElementById('btn-export-forecast-csv');
    const wrapTable = document.getElementById('smart-res-table-wrap');
    if (!d.success) {
        btnTable.classList.add('hidden'); btnCsv.classList.add('hidden'); wrapTable.classList.add('hidden');
        term.textContent = d.need_manual ? `=================================================================\n${t('need_manual_msg', { avail: d.days_available, req: d.req_days })}\n=================================================================` : t('err_prefix', { msg: d.error });
        return;
    }

    lastForecastData = d;
    btnCsv.classList.remove('hidden');
    if (d.achieved) { btnTable.classList.add('hidden'); term.textContent = t('goal_achieved', { name: d.name, cur: formatBytesJS(d.current_up_bytes || 0), tgt: d.target_bytes ? formatBytesJS(d.target_bytes) : d.target_fmt }); return; }

    btnTable.classList.remove('hidden');
    const modeTxt = d.is_manual ? t('mode_manual') : t('mode_smart', { w: d.weights_desc });
    const upFmt = d.current_up_bytes !== undefined ? formatBytesJS(d.current_up_bytes) : d.current_up_fmt;
    const tgtFmt = d.target_bytes !== undefined ? formatBytesJS(d.target_bytes) : d.target_fmt;
    const remFmt = d.remaining_bytes !== undefined ? formatBytesJS(d.remaining_bytes) : d.remaining_fmt;
    const f24Fmt = d.forecast_24h_vol_bytes !== undefined ? formatBytesJS(d.forecast_24h_vol_bytes) : d.forecast_24h_vol_fmt;
    let out = `=================================================================\n${t('res_header')}\n${t('obj_lbl')}        ${d.name}\n${t('up_now_lbl')} ${upFmt}  -->  ${t('goal_lbl')} ${tgtFmt}\n${t('rem_lbl')}      ${remFmt}\n`;
    if (!d.is_seedbox) out += `${t('ratio_lbl', { cur: d.ratio_current, nxt: d.ratio_after_24h })}\n`;
    out += `-----------------------------------------------------------------\n${t('mode_lbl')} ${modeTxt}\n${t('f24_lbl')} +${f24Fmt}\n${t('eta_lbl')}   ${d.eta_str}\n=================================================================`;
    term.textContent = out;

    const tbody = document.getElementById('smart-res-tbody');
    tbody.innerHTML = '';
    const frag = document.createDocumentFragment();
    (d.forecast_rows || []).forEach(r => {
        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${escapeHtml(r.date)}</td><td><strong>${escapeHtml(r.hour)}</strong></td><td class="purple-txt" style="font-weight:700;">+${escapeHtml(formatBytesJS(r.volume_bytes))}/ч</td><td class="blue-txt" style="font-weight:600;">${escapeHtml(r.speed_fmt)}</td><td class="muted-text" style="font-size:11px;">${escapeHtml(r.basis)}</td>`;
        frag.appendChild(tr);
    });
    tbody.appendChild(frag);
}

function toggleForecastTable() {
    const isHidden = document.getElementById('smart-res-table-wrap').classList.toggle('hidden');
    document.getElementById('btn-toggle-forecast-table').textContent = isHidden ? t('btn_hourly_show') : t('btn_hourly_hide');
}

async function exportForecastCSV() {
    if (!lastForecastData) return;
    const res = await api('/api/smart_calc/export', 'POST', { forecast_data: lastForecastData });
    if (!res.ok) return alert(t('export_err'));
    const blob = await res.blob();
    const a = document.createElement('a');
    a.href = window.URL.createObjectURL(blob);
    a.download = `forecast_24h_${new Date().toLocaleString('sv-SE').replace(/[- :]/g, '_')}.csv`;
    a.click();
}

/* === 3-ШАГОВЫЙ UI-СТЕППЕР ВЫБОРА ВРЕМЕНИ (ДО 5 МИНУТ) === */

function toggleTimeStepperPanel() {
    const panel = document.getElementById('time-stepper-panel');
    if (!panel) return;
    const isHidden = panel.classList.toggle('hidden');
    if (!isHidden) {
        initTimeStepperDefaults();
    }
}

function initTimeStepperDefaults() {
    const now = new Date();
    let m = (Math.floor(now.getMinutes() / 5) + 1) * 5, h = now.getHours();
    if (m >= 60) { m = 0; h = (h + 1) % 24; }

    _stDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    if (h < now.getHours()) _stDate.setDate(_stDate.getDate() + 1);
    _stHour = h;
    _stMin = m;

    const dtInp = document.getElementById('st-date-picker');
    if (dtInp) {
        const ymd = _formatYmd(now);
        dtInp.min = ymd;
        dtInp.value = _formatYmd(_stDate);
    }
    renderStepperGrids();
    runTargetTimeForecast();
}

function _formatYmd(d) {
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${d.getFullYear()}-${m}-${day}`;
}

function setStepperDayOffset(days) {
    const now = new Date();
    _stDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days);
    const dtInp = document.getElementById('st-date-picker');
    if (dtInp) dtInp.value = _formatYmd(_stDate);
    renderStepperGrids();
    runTargetTimeForecast();
}

function onStepperDatePickerChange() {
    const raw = document.getElementById('st-date-picker').value;
    if (!raw) return;
    const parts = raw.split('-');
    _stDate = new Date(parseInt(parts[0]), parseInt(parts[1]) - 1, parseInt(parts[2]));
    renderStepperGrids();
    runTargetTimeForecast();
}

function applyStepperQuickOffset(type) {
    const now = new Date();
    let tgt = new Date(now.getTime());
    if (type === '1h') tgt = new Date(now.getTime() + 3600 * 1000);
    else if (type === '6h') tgt = new Date(now.getTime() + 6 * 3600 * 1000);
    else if (type === '24h') tgt = new Date(now.getTime() + 24 * 3600 * 1000);
    else if (type === '3d') tgt = new Date(now.getTime() + 3 * 86400 * 1000);
    else if (type === 'month_end') {
        tgt = new Date(now.getFullYear(), now.getMonth() + 1, 0, 23, 55, 0);
        if (tgt.getTime() <= now.getTime() + 60000) tgt = new Date(now.getFullYear(), now.getMonth() + 2, 0, 23, 55, 0);
    }
    _stDate = new Date(tgt.getFullYear(), tgt.getMonth(), tgt.getDate());
    _stHour = tgt.getHours();
    _stMin = Math.floor(tgt.getMinutes() / 5) * 5;

    const dtInp = document.getElementById('st-date-picker');
    if (dtInp) dtInp.value = _formatYmd(_stDate);
    renderStepperGrids();
    runTargetTimeForecast();
}

function renderStepperGrids() {
    const now = new Date();
    const isToday = (_stDate.toDateString() === now.toDateString());
    const curH = now.getHours();
    const curM = now.getMinutes();

    // Сетка 4x6 часов (00..23)
    const hBox = document.getElementById('st-hours-grid');
    if (hBox) {
        hBox.innerHTML = '';
        for (let h = 0; h < 24; h++) {
            const disabled = isToday && (h < curH);
            const selected = (h === _stHour);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `btn btn-xs ${selected ? '' : 'btn-secondary'}`;
            btn.style.cssText = 'padding:5px 2px; font-size:11px; text-align:center; font-weight:700;';
            btn.textContent = String(h).padStart(2, '0');
            btn.disabled = disabled;
            if (disabled) btn.style.opacity = '0.25';
            btn.onclick = () => { _stHour = h; renderStepperGrids(); runTargetTimeForecast(); };
            hBox.appendChild(btn);
        }
    }

    // Сетка 3x4 минут (12 пятиминуток)
    const mBox = document.getElementById('st-mins-grid');
    if (mBox) {
        mBox.innerHTML = '';
        const mins = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55];
        mins.forEach(m => {
            const disabled = isToday && (_stHour === curH) && (m <= curM);
            const selected = (m === _stMin);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `btn btn-xs ${selected ? '' : 'btn-secondary'}`;
            btn.style.cssText = 'padding:6px 2px; font-size:11px; text-align:center; font-weight:700;';
            btn.textContent = `:${String(m).padStart(2, '0')}`;
            btn.disabled = disabled;
            if (disabled) btn.style.opacity = '0.25';
            btn.onclick = () => { _stMin = m; renderStepperGrids(); runTargetTimeForecast(); };
            mBox.appendChild(btn);
        });
    }

    updateStepperDisplay();
}

function updateStepperDisplay() {
    const d = lastTargetTimeData;
    const badge = document.getElementById('st-target-badge');
    const resultBox = document.getElementById('st-result-card');
    if (!badge || !_stDate) return;

    const tgtDate = new Date(_stDate.getFullYear(), _stDate.getMonth(), _stDate.getDate(), _stHour, _stMin, 0);
    badge.textContent = `🎯 ${tgtDate.toLocaleDateString()} в ${String(_stHour).padStart(2, '0')}:${String(_stMin).padStart(2, '0')}`;

    if (!d || !d.success || !resultBox) return;

    resultBox.innerHTML = `<div class="row-between mb-6"><span class="lbl-xs">Объект: <b>${escapeHtml(d.name)}</b></span><span class="badge badge-up" style="font-weight:700;">${escapeHtml(d.countdown_str)}</span></div>
        <div class="grid-cards mb-8" style="grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap:6px;">
            <div class="card" style="background:var(--bg-panel); padding:6px 8px;"><div class="lbl-micro">Ожидаемая отдача</div><div class="val-sm accent-txt">+${escapeHtml(formatBytesJS(d.forecast_bytes))}</div></div>
            <div class="card" style="background:var(--bg-panel); padding:6px 8px;"><div class="lbl-micro">Итого отдано</div><div class="val-sm blue-txt">${escapeHtml(formatBytesJS(d.final_up_bytes))}</div></div>
            ${!d.is_seedbox ? `<div class="card" style="background:var(--bg-panel); padding:6px 8px;"><div class="lbl-micro">Ratio к сроку</div><div class="val-sm purple-txt">${d.ratio_current}x → ~${d.ratio_after}x</div></div>` : ''}
            <div class="card" style="background:var(--bg-panel); padding:6px 8px;"><div class="lbl-micro">Остаток на ${escapeHtml(d.disk_path)}</div><div class="val-sm orange-txt">${escapeHtml(formatBytesJS(d.post_queue_free_bytes))}</div><div class="lbl-micro muted-text">(очередь: ${escapeHtml(formatBytesJS(d.queue_left_bytes))})</div></div>
        </div>`;
}

async function runTargetTimeForecast() {
    if (!_stDate) return;
    const panel = document.getElementById('time-stepper-panel');
    if (panel && panel.classList.contains('hidden')) return;
    const tgt = new Date(_stDate.getFullYear(), _stDate.getMonth(), _stDate.getDate(), _stHour, _stMin, 0);
    const ts = Math.floor(tgt.getTime() / 1000);
    const targetVal = document.getElementById('smart-calc-target-type')?.value || 'all';
    const speed = document.getElementById('smart-calc-speed')?.value.trim() || '';
    const resBox = document.getElementById('st-result-card');
    if (resBox) resBox.innerHTML = '<span class="lbl-xs muted-text">⏳ Интеграция почасовых весов...</span>';
    const reqId = ++_stReqId;
    try {
        const res = await api('/api/smart_calc/target_time', 'POST', {
            target_timestamp: ts,
            target_type: (targetVal === 'all') ? 'all' : 'torrent',
            hash: (targetVal === 'all') ? '' : targetVal,
            speed
        });
        if (reqId !== _stReqId) return;
        if (res.status === 401) { window.location.href = '/login'; return; }
        if (res.status === 404) { if (resBox) resBox.innerHTML = '<span class="lbl-xs orange-txt">⚠️ Перезапустите сервер tbr PRO!</span>'; return; }
        const d = await _safeReadJson(res);
        if (reqId !== _stReqId) return;
        if (d._empty || d._parseErr) {
            if (resBox) resBox.innerHTML = `<span class="lbl-xs orange-txt">⚠️ HTTP ${res.status || 'ERR'}: пустой ответ${d._raw ? ' (' + escapeHtml(d._raw) + ')' : ''}</span>`;
            return;
        }
        lastTargetTimeData = d;
        if (!res.ok || !d.success) { if (resBox) resBox.innerHTML = `<span class="lbl-xs orange-txt">⚠️ ${escapeHtml(d.error || 'HTTP ' + res.status)}</span>`; return; }
        updateStepperDisplay();
    } catch (e) { if (reqId === _stReqId && resBox) resBox.innerHTML = `<span class="lbl-xs orange-txt">❌ ${escapeHtml(e.message)}</span>`; }
}
```

Закинь патч, обнови страницу и ткни в степпер — если снова отвалится, вместо `JSON.parse` сразу увидим реальный HTTP-код (или закинь `web/static/common.js`, глянем, что `api()` возвращает при ошибках).