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
