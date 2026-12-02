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
    const badge = document.getElementById('rm-env-badge'), box = document.getElementById('rm-env-status-box'), instBtn = document.getElementById('rm-btn-install');
    if (!badge || !box) return;
    if (!env.local_supported) {
        badge.className = 'badge badge-stall'; badge.textContent = 'Linux / Docker';
        if (instBtn) instBtn.disabled = true;
        box.innerHTML = `ℹ️ ${escapeHtml(env.message)} <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">rainmeter.net</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
        return;
    }
    if (instBtn) instBtn.disabled = false;
    if (env.rainmeter_installed) {
        badge.className = 'badge badge-up'; badge.textContent = env.rainmeter_running ? '🟢 Rainmeter запущен' : '🟡 Rainmeter установлен';
        box.innerHTML = `✅ <b>Rainmeter найден:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br><span class="lbl-xs muted-text">SkinPath: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>`;
    } else {
        badge.className = 'badge badge-err'; badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `⚠️ <b>Rainmeter не установлен.</b> Нажмите <b>«Проверить и скачать недостающие части»</b> или скачайте вручную: <a href="${escapeHtml(env.site_url)}" target="_blank" class="accent-txt">Сайт</a> • <a href="${escapeHtml(env.releases_url)}" target="_blank" class="blue-txt">GitHub Releases</a>`;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };
    sv('rm-layout', c.layout || 'radar'); sv('rm-speed-unit', c.speed_unit || 'mbs');
    sc('rm-show-speed', c.show_speed); sc('rm-show-graph', c.show_graph); sc('rm-show-24h', c.show_24h_bars !== false);
    sc('rm-show-chan', c.show_channel_bar); sc('rm-show-disk', c.show_disk);
    sc('rm-show-qb', c.show_qb_status); sc('rm-show-tuner', c.show_tuner); sc('rm-show-top5', c.show_top5 !== false);
    sv('rm-top-group', c.top_group_by || 'torrents'); sv('rm-top-col', c.top_bar_color || '#F39C12');
    sv('rm-graph-mode', c.graph_mode || 'up_dl'); sv('rm-graph-h', c.graph_height ?? 56);
    sv('rm-graph-up-col', c.graph_up_color || '#2ECC71'); sv('rm-graph-dl-col', c.graph_dl_color || '#3498DB');
    sv('rm-graph-op', c.graph_opacity ?? 75); sc('rm-graph-grid', c.graph_grid !== false);
    sv('rm-24h-h', c.graph_24h_height ?? 40); sv('rm-24h-col', c.graph_24h_color || '#9B59B6');
    sv('rm-theme-mode', c.theme_mode || 'custom'); sv('rm-bg-color', c.bg_color || '#1A1A20');
    sv('rm-txt-color', c.text_color || '#FFFFFF'); sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88); sc('rm-frosted', c.frosted_glass);
    sv('rm-radius', c.border_radius ?? 12); sv('rm-padding', c.padding ?? 12);
    sv('rm-font', c.font_name || 'Segoe UI'); sv('rm-font-size', c.font_size ?? 10);
    sv('rm-poll-sec', c.poll_sec ?? 2); sv('rm-disk-warn', c.disk_warn_gb ?? 20); sv('rm-server-url', c.server_url || '');
    if (c.theme_mode === 'sync') syncRmThemeMode();
    onRmCfgChange();
}

function onRmLayoutPresetChange() {
    const lay = document.getElementById('rm-layout')?.value;
    const sc = (id, val) => { const e = document.getElementById(id); if (e) e.checked = val; };
    if (lay === 'compact') { sc('rm-show-chan', false); sc('rm-show-qb', false); sc('rm-show-tuner', false); sc('rm-show-graph', false); sc('rm-show-24h', false); sc('rm-show-top5', false); }
    else if (lay === 'standard') { sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', true); sc('rm-show-24h', false); sc('rm-show-top5', false); }
    else { sc('rm-show-chan', true); sc('rm-show-qb', true); sc('rm-show-tuner', true); sc('rm-show-graph', true); sc('rm-show-24h', true); sc('rm-show-top5', true); }
    onRmCfgChange();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value, gc = id => Boolean(document.getElementById(id)?.checked);
    return {
        layout: gv('rm-layout') || 'radar', speed_unit: gv('rm-speed-unit') || 'mbs',
        show_speed: gc('rm-show-speed'), show_graph: gc('rm-show-graph'), show_24h_bars: gc('rm-show-24h'),
        show_channel_bar: gc('rm-show-chan'), show_disk: gc('rm-show-disk'), show_qb_status: gc('rm-show-qb'),
        show_tuner: gc('rm-show-tuner'), show_top5: gc('rm-show-top5'),
        top_group_by: gv('rm-top-group') || 'torrents', top_bar_color: gv('rm-top-col') || '#F39C12',
        graph_mode: gv('rm-graph-mode') || 'up_dl', graph_height: parseInt(gv('rm-graph-h')) || 56,
        graph_up_color: gv('rm-graph-up-col') || '#2ECC71', graph_dl_color: gv('rm-graph-dl-col') || '#3498DB',
        graph_opacity: parseInt(gv('rm-graph-op')) || 75, graph_grid: gc('rm-graph-grid'),
        graph_24h_height: parseInt(gv('rm-24h-h')) || 40, graph_24h_color: gv('rm-24h-col') || '#9B59B6',
        theme_mode: gv('rm-theme-mode') || 'custom', bg_color: gv('rm-bg-color') || '#1A1A20',
        text_color: gv('rm-txt-color') || '#FFFFFF', accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: parseInt(gv('rm-opacity')) || 0, frosted_glass: gc('rm-frosted'),
        border_radius: parseInt(gv('rm-radius')) || 0, padding: parseInt(gv('rm-padding')) || 12,
        font_name: gv('rm-font') || 'Segoe UI', font_size: parseInt(gv('rm-font-size')) || 10,
        poll_sec: parseInt(gv('rm-poll-sec')) || 2, disk_warn_gb: parseInt(gv('rm-disk-warn')) || 20,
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
    const setLbl = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setLbl('rm-opacity-lbl', `${document.getElementById('rm-opacity')?.value ?? 88}%`);
    setLbl('rm-graph-h-lbl', `${document.getElementById('rm-graph-h')?.value ?? 56} px`);
    setLbl('rm-graph-op-lbl', `${document.getElementById('rm-graph-op')?.value ?? 75}%`);
    setLbl('rm-24h-h-lbl', `${document.getElementById('rm-24h-h')?.value ?? 40} px`);
    renderRainmeterPreview();
}

function _buildDualGraphSvg(c) {
    const h = c.graph_height, fillOp = (c.graph_opacity / 100).toFixed(2);
    const grid = c.graph_grid
        ? `<line x1="0" y1="${h*0.25}" x2="260" y2="${h*0.25}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.5}" x2="260" y2="${h*0.5}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/><line x1="0" y1="${h*0.75}" x2="260" y2="${h*0.75}" stroke="rgba(255,255,255,0.14)" stroke-width="1"/>` : '';
    const upPts = `0,${h*0.78} 35,${h*0.65} 70,${h*0.42} 105,${h*0.55} 140,${h*0.22} 175,${h*0.34} 210,${h*0.18} 260,${h*0.28}`;
    const dlPts = `0,${h*0.88} 35,${h*0.82} 70,${h*0.75} 105,${h*0.62} 140,${h*0.70} 175,${h*0.52} 210,${h*0.60} 260,${h*0.66}`;
    let paths = `<polygon points="0,${h} ${upPts} 260,${h}" fill="${c.graph_up_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_up_color}" stroke-width="2" points="${upPts}"/>`;
    if (c.graph_mode === 'up_dl') paths += `<polygon points="0,${h} ${dlPts} 260,${h}" fill="${c.graph_dl_color}" fill-opacity="${fillOp}"/><polyline fill="none" stroke="${c.graph_dl_color}" stroke-width="2" points="${dlPts}"/>`;
    return `<svg viewBox="0 0 260 ${h}" preserveAspectRatio="none" style="width:100%; height:${h}px; background:rgba(0,0,0,0.3); border-radius:4px; margin:6px 0; display:block;">${grid}${paths}</svg>`;
}

function _build24hBarsHtml(c, s) {
    const h = c.graph_24h_height, bars = [];
    for (let i = 0; i < 24; i++) {
        const val = (s && s[`h${i}`] !== undefined) ? Math.max(4, s[`h${i}`]) : (20 + ((i * 19) % 75));
        bars.push(`<div style="flex:1; height:100%; display:flex; align-items:flex-end; background:rgba(255,255,255,0.06); border-radius:2px;"><div style="width:100%; height:${Math.min(100, val)}%; background:${c.graph_24h_color}; border-radius:2px;"></div></div>`);
    }
    return `<div style="font-size:${Math.max(8, c.font_size - 1)}px; opacity:0.75; margin-bottom:3px;">Отдача за 24 часа (пик ${s.h_max_gb ?? 14.2} GiB/ч)</div><div style="display:flex; gap:2px; height:${h}px; margin-bottom:6px;">${bars.join('')}</div>`;
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || {
        qb_status: 'online', up_mbs: 42.5, dl_mbs: 3.1, up_mbps: 356.5, dl_mbps: 26.0,
        channel_cap_mbps: 1000, channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64,
        tuner_mode_name: 'Производительность', tuner_slots: 48, alert_text: 'OK', h_max_gb: 14.2,
        top_total_gb: 420.5, top1_name: 'Ubuntu 24.04 LTS', top1_gb: 120.4, top1_pct: 28.6,
        top2_name: 'Debian 12 ISO', top2_gb: 84.1, top2_pct: 20.0, top3_name: 'Arch Linux', top3_gb: 52.0, top3_pct: 12.4,
        top4_name: 'Fedora 41', top4_gb: 31.0, top4_pct: 7.4, top5_name: 'Mint 22', top5_gb: 21.0, top5_pct: 5.0, other_gb: 112.0, other_pct: 26.6
    };
    const isMbps = c.speed_unit === 'mbps', unit = isMbps ? 'Mbit/s' : 'MiB/s';
    const upVal = isMbps ? s.up_mbps : s.up_mbs, dlVal = isMbps ? s.dl_mbps : s.dl_mbs;
    const rgb = typeof hexToRgb === 'function' ? hexToRgb(c.bg_color) : { r: 26, g: 26, b: 32 };
    box.style.width = `${c.layout === 'compact' ? 270 : (c.layout === 'standard' ? 315 : 350)}px`;
    box.style.padding = `${c.padding}px`; box.style.borderRadius = `${c.border_radius}px`;
    box.style.background = `rgba(${rgb.r},${rgb.g},${rgb.b},${(c.bg_opacity / 100).toFixed(2)})`;
    box.style.color = c.text_color; box.style.fontFamily = `'${c.font_name}', sans-serif`; box.style.fontSize = `${c.font_size + 2}px`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';

    let html = `<div class="row-between" style="margin-bottom:6px;"><b style="color:${c.accent_color};">⚡ tbr PRO</b>` +
        (c.show_qb_status && c.layout !== 'compact' ? `<span style="font-size:${c.font_size}px; opacity:0.75;">${s.qb_status === 'offline' ? '🔴 offline' : '🟢 ' + escapeHtml(s.alert_text)}</span>` : '') + `</div>`;
    if (c.show_speed) html += `<div class="row-between" style="margin-bottom:4px;"><b style="color:${c.graph_up_color};">UP: ${upVal} ${unit}</b><span style="color:${c.graph_dl_color};">DL: ${dlVal} ${unit}</span></div>`;
    if (c.show_graph) html += _buildDualGraphSvg(c);
    if (c.show_24h_bars) html += _build24hBarsHtml(c, s);
    if (c.show_channel_bar && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.78;">Канал: ${s.channel_pct}% (потолок ${s.channel_cap_mbps} Мбит/с)</div><div style="height:5px; background:rgba(255,255,255,0.15); border-radius:3px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.channel_pct)}%; background:${c.accent_color}; border-radius:3px;"></div></div>`;
    if (c.show_disk) {
        const warnD = s.disk_free_gb > 0 && s.disk_free_gb < c.disk_warn_gb;
        html += `<div style="font-size:${c.font_size}px; color:${warnD ? '#e74c3c' : '#e67e22'};">Диск ${escapeHtml(s.disk_path)} своб. ${s.disk_free_gb} GiB (${s.disk_used_pct}% занято)</div><div style="height:4px; background:rgba(255,255,255,0.12); border-radius:2px; margin:3px 0 6px;"><div style="height:100%; width:${Math.min(100, s.disk_used_pct)}%; background:${warnD ? '#e74c3c' : '#e67e22'}; border-radius:2px;"></div></div>`;
    }
    if (c.show_tuner && c.layout !== 'compact') html += `<div style="font-size:${c.font_size}px; opacity:0.75; margin-bottom:6px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`;
    if (c.show_top5) {
        const grpLbl = { trackers: 'по трекерам', tags: 'по тегам' }[c.top_group_by] || 'по раздачам';
        html += `<div style="font-size:${c.font_size}px; color:${c.accent_color}; font-weight:700; margin-bottom:4px;">Топ-5 (${grpLbl}, ${s.top_total_gb ?? 0} GiB)</div>`;
        for (let i = 1; i <= 5; i++) {
            const nm = s[`top${i}_name`] || '—', gb = s[`top${i}_gb`] || 0, pct = s[`top${i}_pct`] || 0;
            html += `<div style="font-size:${Math.max(8, c.font_size - 1)}px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${i}. ${escapeHtml(nm)} — ${gb} GiB (${pct}%)</div><div style="height:3px; background:rgba(255,255,255,0.12); margin:2px 0 4px;"><div style="height:100%; width:${Math.min(100, pct)}%; background:${c.top_bar_color};"></div></div>`;
        }
        html += `<div style="font-size:${Math.max(8, c.font_size - 1)}px; opacity:0.75;">Остальные — ${s.other_gb ?? 0} GiB (${s.other_pct ?? 0}%)</div><div style="height:3px; background:rgba(255,255,255,0.12); margin-top:2px;"><div style="height:100%; width:${Math.min(100, s.other_pct ?? 0)}%; background:#95a5a6;"></div></div>`;
    }
    box.innerHTML = html;
}

async function saveRainmeterCfg() {
    const res = await api('/api/rainmeter/config', 'POST', _collectRmCfg());
    if (res.ok) { alert('✅ Настройки конструктора Rainmeter сохранены'); loadRainmeterTab(); }
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box');
    if (box) box.innerHTML = '⏳ Проверка Rainmeter, шрифтов и загрузка недостающих компонентов...';
    const res = await api('/api/rainmeter/prepare', 'POST');
    const d = await res.json();
    if (d.env) _applyRmEnvStatus(d.env);
    if (d.downloaded?.path) { _rmLastInstallerPath = d.downloaded.path; document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden'); }
    if (!res.ok || !d.success) return alert(d.error || 'Ошибка подготовки Rainmeter');
    alert('✅ Проверка завершена:\n' + (d.actions || []).join('\n'));
}

async function launchRainmeterExe() {
    if (!_rmLastInstallerPath) return;
    const res = await api('/api/rainmeter/launch_installer', 'POST', { path: _rmLastInstallerPath });
    alert((await res.json()).message || 'Готово');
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
