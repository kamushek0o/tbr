// web/static/rainmeter_ui.js
let _rmLastInstallerPath = '';
let _rmLiveSnap = null;
let _rmFontsCatalog = [];
let _rmPresetsList = [];
let _rmPrevFetchTimer = null, _rmPrevKey = '', _rmLoadedMeta = {};
const _rmHexRgb = (h, fb) => { const m = String(h || '').trim().match(/^#?([0-9a-f]{6})$/i); return m ? { r: parseInt(m[1].slice(0, 2), 16), g: parseInt(m[1].slice(2, 4), 16), b: parseInt(m[1].slice(4, 6), 16) } : fb; };

const RM_BLOCK_META = {
    header: '👑 Заголовок и статус qB',
    speed_hist: '⚡ 1. Скорость и живой график',
    bars_24h: '📅 2. Столбики 24ч',
    gauges: '📊 3. Канал и диск',
    tuner: '🎛️ Тюнер слотов',
    top_n: '🏆 4. Топ-N + Остальные'
};

async function loadRainmeterTab() {
    if (typeof CURRENT_ROLE !== 'undefined' && CURRENT_ROLE !== 'admin') return;
    try {
        const [stRes, snapRes] = await Promise.all([api('/api/rainmeter/status'), api('/api/widget/desktop')]);
        if (snapRes.ok) _rmLiveSnap = await snapRes.json();
        if (!stRes.ok) return;
        const d = await stRes.json();
        _rmFontsCatalog = d.fonts || [];
        _rmPresetsList = d.presets || [];
        _populateRmFontsSelect();
        _renderRmPresetsDropdown();
        _applyRmEnvStatus(d.env || {});
        _applyRmCfgToForm(d.config || {});
        if (d.viewer_profile_name) {
            const vb = document.getElementById('rm-viewer-badge');
            if (vb) vb.textContent = `🔒 Токен: ${d.viewer_profile_name} (Viewer)`;
        }
        renderRainmeterPreview();
    } catch (e) { console.error('[Rainmeter] loadRainmeterTab:', e); }
}

function _populateRmFontsSelect() {
    const sel = document.getElementById('rm-font');
    if (!sel || !_rmFontsCatalog.length) return;
    const cur = sel.value;
    sel.innerHTML = _rmFontsCatalog.map(f => `<option value="${escapeHtml(f.name)}">${escapeHtml(f.label)}</option>`).join('');
    if (cur) sel.value = cur;
}

function _renderRmPresetsDropdown() {
    const sel = document.getElementById('rm-presets-select');
    if (!sel) return;
    sel.innerHTML = '<option value="">-- Пресеты виджета --</option>' +
        _rmPresetsList.map(p => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join('');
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
        box.innerHTML = `✅ <b>Rainmeter:</b> <code>${escapeHtml(env.rainmeter_exe)}</code><br><span class="lbl-xs muted-text">SkinPath: ${escapeHtml(env.skins_dir)} • Скин tbrPRO: <b>${env.skin_installed ? 'Установлен' : 'Не установлен'}</b> • Шрифты: <b>${env.fonts_ok ? 'OK' : 'Будут скопированы'}</b></span>`;
    } else {
        badge.className = 'badge badge-err'; badge.textContent = '🔴 Rainmeter не установлен';
        box.innerHTML = `⚠️ <b>Rainmeter не установлен на ПК.</b> Нажмите <b>«Проверить шрифты и окружение»</b> или скачайте инсталлятор.`;
    }
}

function _applyRmCfgToForm(c) {
    const sv = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.value = v; };
    const sc = (id, v) => { const e = document.getElementById(id); if (e && v !== undefined) e.checked = Boolean(v); };

    sv('rm-width', c.skin_width ?? 350); sv('rm-columns', c.columns ?? 1); sv('rm-font', c.font_name || 'Segoe UI');
    sv('rm-fs-title', c.font_title_size ?? 12); sv('rm-fs-val', c.font_val_size ?? 11); sv('rm-fs-small', c.font_small_size ?? 9);
    sc('rm-bg-grad-en', c.bg_gradient); sv('rm-bg-angle', c.bg_angle ?? 180);
    sv('rm-bg-color', c.bg_color || '#1A1A20'); sv('rm-bg-color2', c.bg_color2 || '#0D0D12');
    sv('rm-txt-color', c.text_color || '#FFFFFF'); sv('rm-acc-color', c.accent_color || '#2ECC71');
    sv('rm-opacity', c.bg_opacity ?? 88); sc('rm-frosted', c.frosted_glass !== false);
    sv('rm-speed-unit', c.speed_unit || 'mib'); sv('rm-speed-prec', c.speed_precision ?? 2);
    sv('rm-graph-h', c.graph_height ?? 56); sv('rm-graph-up-col', c.graph_up_color || '#2ECC71');
    sv('rm-graph-dl-col', c.graph_dl_color || '#3498DB'); sv('rm-graph-op', c.graph_opacity ?? 75);
    sc('rm-graph-grid', c.graph_grid !== false); sc('rm-show-graph', c.show_graph !== false);
    sc('rm-show-24h', c.show_24h_bars !== false); sv('rm-scale-24h', c.scale_24h || 'lin');
    sv('rm-24h-h', c.graph_24h_height ?? 40); sv('rm-24h-col', c.graph_24h_color || '#9B59B6');
    sc('rm-show-chan', c.show_channel_bar !== false); sc('rm-show-disk', c.show_disk !== false);
    sv('rm-bar-th', c.bar_thickness ?? 5); sv('rm-chan-col', c.channel_bar_color || '#2ECC71'); sv('rm-disk-col', c.disk_bar_color || '#E67E22');
    sc('rm-show-top5', c.show_top5 !== false); sv('rm-scale-top', c.scale_top || 'lin');
    sv('rm-top-n', c.top_n ?? 5); sv('rm-top-group', c.top_group_by || 'torrents'); sv('rm-top-period', c.top_period || 'all');
    sv('rm-top-col', c.top_bar_color || '#F39C12'); sv('rm-top-th', c.top_bar_thickness ?? 3); sc('rm-show-other', c.show_other !== false);
    sv('rm-radius', c.border_radius ?? 12); sv('rm-padding', c.padding ?? 12);
    sv('rm-bdr-color', c.border_color || '#FFFFFF'); sv('rm-bdr-width', c.border_width ?? 1);
    sv('rm-poll-sec', c.poll_sec ?? 2); sv('rm-server-url', c.server_url || '');

    _rmLoadedMeta = { layout: c.layout || 'radar', border_opacity: c.border_opacity ?? 18, graph_mode: c.graph_mode || 'up_dl', show_speed: c.show_speed !== false, show_qb_status: c.show_qb_status !== false, show_tuner: c.show_tuner !== false };
    _rmPrevKey = `${c.top_period || 'all'}_${c.top_group_by || 'torrents'}_${c.scale_24h || 'lin'}_${c.scale_top || 'lin'}`;
    _renderBlockOrderUi(c.block_order || ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n']);
    onRmCfgChange();
}

function _renderBlockOrderUi(order) {
    const box = document.getElementById('rm-blocks-order-list');
    if (!box) return;
    box.innerHTML = order.map((bId, idx) => `
        <div class="row-between" style="background:var(--bg-panel); padding:4px 8px; border-radius:5px; border:1px solid var(--border);" data-block="${bId}">
            <span class="lbl-xs">${idx + 1}. ${escapeHtml(RM_BLOCK_META[bId] || bId)}</span>
            <div class="row-gap" style="gap:2px;">
                <button type="button" class="btn btn-secondary btn-xs" ${idx === 0 ? 'disabled' : ''} onclick="moveRmBlock('${bId}', -1)">↑</button>
                <button type="button" class="btn btn-secondary btn-xs" ${idx === order.length - 1 ? 'disabled' : ''} onclick="moveRmBlock('${bId}', 1)">↓</button>
            </div>
        </div>
    `).join('');
}

function moveRmBlock(bId, delta) {
    const cur = _collectRmCfg().block_order || [];
    const idx = cur.indexOf(bId), nextIdx = idx + delta;
    if (idx < 0 || nextIdx < 0 || nextIdx >= cur.length) return;
    cur.splice(idx, 1); cur.splice(nextIdx, 0, bId);
    _renderBlockOrderUi(cur);
    onRmCfgChange();
}

function _collectRmCfg() {
    const gv = id => document.getElementById(id)?.value, gc = id => Boolean(document.getElementById(id)?.checked);
    const gi = (id, def) => { const n = parseInt(gv(id), 10); return Number.isFinite(n) ? n : def; };
    const order = [...document.querySelectorAll('#rm-blocks-order-list [data-block]')].map(el => el.dataset.block);
    return {
        layout: _rmLoadedMeta.layout || 'radar', graph_mode: _rmLoadedMeta.graph_mode || 'up_dl',
        show_speed: _rmLoadedMeta.show_speed ?? true, show_qb_status: _rmLoadedMeta.show_qb_status ?? true, show_tuner: _rmLoadedMeta.show_tuner ?? true,
        columns: gi('rm-columns', 1), skin_width: gi('rm-width', 350), font_name: gv('rm-font') || 'Segoe UI',
        font_title_size: gi('rm-fs-title', 12), font_val_size: gi('rm-fs-val', 11), font_small_size: gi('rm-fs-small', 9),
        bg_gradient: gc('rm-bg-grad-en'), bg_angle: gi('rm-bg-angle', 180),
        bg_color: gv('rm-bg-color') || '#1A1A20', bg_color2: gv('rm-bg-color2') || '#0D0D12',
        text_color: gv('rm-txt-color') || '#FFFFFF', accent_color: gv('rm-acc-color') || '#2ECC71',
        bg_opacity: gi('rm-opacity', 88), frosted_glass: gc('rm-frosted'),
        speed_unit: gv('rm-speed-unit') || 'mib', speed_precision: gi('rm-speed-prec', 2),
        graph_height: gi('rm-graph-h', 56), graph_up_color: gv('rm-graph-up-col') || '#2ECC71',
        graph_dl_color: gv('rm-graph-dl-col') || '#3498DB', graph_opacity: gi('rm-graph-op', 75),
        graph_grid: gc('rm-graph-grid'), show_graph: gc('rm-show-graph'),
        show_24h_bars: gc('rm-show-24h'), scale_24h: gv('rm-scale-24h') || 'lin',
        graph_24h_height: gi('rm-24h-h', 40), graph_24h_color: gv('rm-24h-col') || '#9B59B6',
        show_channel_bar: gc('rm-show-chan'), show_disk: gc('rm-show-disk'), bar_thickness: gi('rm-bar-th', 5),
        channel_bar_color: gv('rm-chan-col') || '#2ECC71', disk_bar_color: gv('rm-disk-col') || '#E67E22',
        show_top5: gc('rm-show-top5'), scale_top: gv('rm-scale-top') || 'lin', top_n: gi('rm-top-n', 5),
        top_group_by: gv('rm-top-group') || 'torrents', top_period: gv('rm-top-period') || 'all',
        top_bar_color: gv('rm-top-col') || '#F39C12', top_bar_thickness: gi('rm-top-th', 3), show_other: gc('rm-show-other'),
        block_order: order.length ? order : ['header', 'speed_hist', 'bars_24h', 'gauges', 'tuner', 'top_n'],
        border_radius: gi('rm-radius', 12), padding: gi('rm-padding', 12),
        border_color: gv('rm-bdr-color') || '#FFFFFF', border_width: gi('rm-bdr-width', 1),
        border_opacity: _rmLoadedMeta.border_opacity ?? 18, poll_sec: gi('rm-poll-sec', 2), server_url: (gv('rm-server-url') || '').trim()
    };
}

function onRmCfgChange() {
    const setLbl = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    setLbl('rm-width-lbl', `${document.getElementById('rm-width')?.value ?? 350} px`);
    setLbl('rm-fs-title-lbl', `${document.getElementById('rm-fs-title')?.value ?? 12} px`);
    setLbl('rm-fs-val-lbl', `${document.getElementById('rm-fs-val')?.value ?? 11} px`);
    setLbl('rm-fs-small-lbl', `${document.getElementById('rm-fs-small')?.value ?? 9} px`);
    setLbl('rm-bg-angle-lbl', `${document.getElementById('rm-bg-angle')?.value ?? 180}°`);
    setLbl('rm-opacity-lbl', `${document.getElementById('rm-opacity')?.value ?? 88}%`);
    setLbl('rm-graph-h-lbl', `${document.getElementById('rm-graph-h')?.value ?? 56} px`);
    setLbl('rm-graph-op-lbl', `${document.getElementById('rm-graph-op')?.value ?? 75}%`);
    setLbl('rm-24h-h-lbl', `${document.getElementById('rm-24h-h')?.value ?? 40} px`);
    setLbl('rm-bar-th-lbl', `${document.getElementById('rm-bar-th')?.value ?? 5} px`);
    setLbl('rm-top-n-lbl', `${document.getElementById('rm-top-n')?.value ?? 5}`);
    setLbl('rm-top-th-lbl', `${document.getElementById('rm-top-th')?.value ?? 3} px`);
    renderRainmeterPreview();
    _syncLivePreviewPeriodIfChanged();
}

function _syncLivePreviewPeriodIfChanged() {
    const per = document.getElementById('rm-top-period')?.value || 'all';
    const grp = document.getElementById('rm-top-group')?.value || 'torrents';
    const s24 = document.getElementById('rm-scale-24h')?.value || 'lin';
    const stop = document.getElementById('rm-scale-top')?.value || 'lin';
    const key = `${per}_${grp}_${s24}_${stop}`;
    if (!_rmLiveSnap || key === _rmPrevKey) return;
    _rmPrevKey = key;
    clearTimeout(_rmPrevFetchTimer);
    _rmPrevFetchTimer = setTimeout(async () => {
        try {
            const res = await api(`/api/widget/desktop?top_period=${encodeURIComponent(per)}&top_group_by=${encodeURIComponent(grp)}&scale_24h=${encodeURIComponent(s24)}&scale_top=${encodeURIComponent(stop)}`);
            if (res.ok) { _rmLiveSnap = await res.json(); renderRainmeterPreview(); }
        } catch (e) { console.error('[Rainmeter] preview sync:', e); }
    }, 180);
}

function applyRmThemePreset(name) {
    const sc = { dark: { bg: '#1A1A20', bg2: '#0D0D12', txt: '#FFFFFF', acc: '#2ECC71' }, light: { bg: '#F0F2F5', bg2: '#E4E6EB', txt: '#111827', acc: '#10B981' }, oled: { bg: '#000000', bg2: '#08080A', txt: '#F5F5F5', acc: '#2ECC71' } }[name] || { bg: '#1A1A20', bg2: '#0D0D12', txt: '#FFFFFF', acc: '#2ECC71' };
    document.getElementById('rm-bg-color').value = sc.bg; document.getElementById('rm-bg-color2').value = sc.bg2;
    document.getElementById('rm-txt-color').value = sc.txt; document.getElementById('rm-acc-color').value = sc.acc;
    onRmCfgChange();
}

function syncRmThemeMode() {
    const cs = getComputedStyle(document.documentElement), normHex = v => (/^#[0-9a-f]{6}$/i.test(v.trim()) ? v.trim() : null);
    const bg = normHex(cs.getPropertyValue('--bg-panel')), tx = normHex(cs.getPropertyValue('--text')), ac = normHex(cs.getPropertyValue('--accent'));
    if (bg) document.getElementById('rm-bg-color').value = bg;
    if (tx) document.getElementById('rm-txt-color').value = tx;
    if (ac) document.getElementById('rm-acc-color').value = ac;
    onRmCfgChange();
}

function renderRainmeterPreview() {
    const box = document.getElementById('rm-preview-box');
    if (!box) return;
    const c = _collectRmCfg();
    const s = _rmLiveSnap || { qb_status: 'online', up_mib: 42.54, dl_mib: 3.12, up_mbs: 44.6, dl_mbs: 3.27, up_mbps: 356.5, dl_mbps: 26.0, channel_pct: 72, disk_path: 'F:', disk_free_gb: 480.2, disk_used_pct: 64, tuner_mode_name: 'Производительность', tuner_slots: 48, top_total_gb: 420.5, other_gb: 112.0, other_pct: 26.6, other_norm: 45.0 };
    for (let i = 1; i <= 10; i++) if (!s[`top${i}_name`]) { s[`top${i}_name`] = `Torrent #${i}`; s[`top${i}_gb`] = (120 / i).toFixed(1); s[`top${i}_pct`] = (28 / i).toFixed(1); s[`top${i}_norm`] = (100 / i).toFixed(1); }

    const unitLbl = { mbps: 'Mbit/s', mbs: 'MB/s' }[c.speed_unit] || 'MiB/s';
    const upVal = Number((c.speed_unit === 'mbps' ? s.up_mbps : (c.speed_unit === 'mbs' ? s.up_mbs : s.up_mib)) || 0).toFixed(c.speed_precision);
    const dlVal = Number((c.speed_unit === 'mbps' ? s.dl_mbps : (c.speed_unit === 'mbs' ? s.dl_mbs : s.dl_mib)) || 0).toFixed(c.speed_precision);

    box.style.width = `${c.skin_width}px`; box.style.padding = `${c.padding}px`; box.style.borderRadius = `${c.border_radius}px`;
    box.style.color = c.text_color; box.style.fontFamily = `'${c.font_name}', sans-serif`;
    box.style.backdropFilter = c.frosted_glass ? 'blur(14px) saturate(140%)' : 'none';
    const bRgb = _rmHexRgb(c.border_color, { r: 255, g: 255, b: 255 }), op = (c.bg_opacity / 100).toFixed(2);
    box.style.border = `${c.border_width}px solid rgba(${bRgb.r},${bRgb.g},${bRgb.b},${(c.border_opacity / 100).toFixed(2)})`;
    const rgb1 = _rmHexRgb(c.bg_color, { r: 26, g: 26, b: 32 }), rgb2 = _rmHexRgb(c.bg_color2, { r: 13, g: 13, b: 18 });
    box.style.background = c.bg_gradient ? `linear-gradient(${c.bg_angle}deg, rgba(${rgb1.r},${rgb1.g},${rgb1.b},${op}) 0%, rgba(${rgb2.r},${rgb2.g},${rgb2.b},${op}) 100%)` : `rgba(${rgb1.r},${rgb1.g},${rgb1.b},${op})`;

    const clampPct = v => Math.min(100, Math.max(0, Number(v) || 0)), gh = c.graph_height;
    const gridSvg = c.graph_grid ? [0.25, 0.5, 0.75].map(k => `<line x1="0" y1="${gh * k}" x2="260" y2="${gh * k}" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>`).join('') : '';
    const grpLbl = { trackers: 'по трекерам', tags: 'по тегам' }[c.top_group_by] || 'по раздачам', perLbl = { '1d': 'за день', '7d': 'за 7д', '30d': 'за 30д' }[c.top_period] || 'всего';
    const blocks = {
        header: `<div class="row-between" style="margin-bottom:8px;"><b style="color:${c.accent_color}; font-size:${c.font_title_size}px;">⚡ tbr PRO</b><span style="font-size:${c.font_small_size}px; opacity:0.75;">🟢 OK</span></div>`,
        speed_hist: `<div style="margin-bottom:8px;"><div class="row-between" style="margin-bottom:5px;"><b style="color:${c.graph_up_color}; font-size:${c.font_val_size}px;">UP: ${upVal} ${unitLbl}</b><span style="color:${c.graph_dl_color}; font-size:${c.font_val_size}px;">DL: ${dlVal} ${unitLbl}</span></div>` + (c.show_graph ? `<svg viewBox="0 0 260 ${gh}" preserveAspectRatio="none" style="width:100%; height:${gh}px; background:rgba(0,0,0,0.3); border-radius:4px;">${gridSvg}<polygon points="0,${gh} 35,${gh * 0.68} 70,${gh * 0.45} 105,${gh * 0.57} 140,${gh * 0.22} 175,${gh * 0.36} 210,${gh * 0.18} 260,${gh * 0.28} 260,${gh}" fill="${c.graph_up_color}" fill-opacity="${(c.graph_opacity / 100).toFixed(2)}"/><polyline fill="none" stroke="${c.graph_dl_color}" stroke-width="1.5" opacity="0.85" points="0,${gh * 0.88} 70,${gh * 0.78} 140,${gh * 0.82} 210,${gh * 0.70} 260,${gh * 0.76}"/><polyline fill="none" stroke="${c.graph_up_color}" stroke-width="2" points="0,${gh * 0.7} 35,${gh * 0.68} 70,${gh * 0.45} 105,${gh * 0.57} 140,${gh * 0.22} 175,${gh * 0.36} 210,${gh * 0.18} 260,${gh * 0.28}"/></svg>` : '') + `</div>`,
        bars_24h: c.show_24h_bars ? `<div style="margin-bottom:8px;"><div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:4px;">Отдача за 24ч (${c.scale_24h})</div><div style="display:flex; gap:2px; height:${c.graph_24h_height}px;">${Array.from({ length: 24 }, (_, i) => `<div style="flex:1; height:100%; display:flex; align-items:flex-end; background:rgba(255,255,255,0.06);"><div style="width:100%; height:${Math.max(4, clampPct(s[`h${i}`] ?? (20 + (i * 17) % 75)))}%; background:${c.graph_24h_color};"></div></div>`).join('')}</div></div>` : '',
        gauges: `<div style="margin-bottom:8px;">` + (c.show_channel_bar ? `<div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:3px;">Канал: ${s.channel_pct}%</div><div style="height:${c.bar_thickness}px; background:rgba(255,255,255,0.15); border-radius:2px; margin-bottom:7px;"><div style="height:100%; width:${clampPct(s.channel_pct)}%; background:${c.channel_bar_color};"></div></div>` : '') + (c.show_disk ? `<div style="font-size:${c.font_small_size}px; color:${c.disk_bar_color}; margin-bottom:3px;">Диск ${escapeHtml(s.disk_path)} ${s.disk_free_gb} GiB (${s.disk_used_pct}%)</div><div style="height:${c.bar_thickness}px; background:rgba(255,255,255,0.15); border-radius:2px; margin-bottom:7px;"><div style="height:100%; width:${clampPct(s.disk_used_pct)}%; background:${c.disk_bar_color};"></div></div>` : '') + `</div>`,
        tuner: `<div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:8px;">Тюнер: ${escapeHtml(s.tuner_mode_name)} (${s.tuner_slots} слотов)</div>`,
        top_n: c.show_top5 ? `<div style="margin-bottom:6px;"><div style="font-size:${c.font_small_size}px; color:${c.accent_color}; font-weight:700; margin-bottom:6px;">Топ-${c.top_n} (${grpLbl}, ${perLbl} ${s.top_total_gb ?? 0} GiB)</div>` + Array.from({ length: c.top_n }, (_, i) => { const idx = i + 1, nm = s[`top${idx}_name`] || '-', gb = s[`top${idx}_gb`] ?? 0, pct = s[`top${idx}_pct`] ?? 0, norm = clampPct(s[`top${idx}_norm`] ?? pct); return `<div style="margin-bottom:7px;"><div style="font-size:${c.font_small_size}px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-bottom:2px;">${idx}. ${escapeHtml(nm)} — ${gb}G (${pct}%)</div><div style="height:${c.top_bar_thickness}px; background:rgba(255,255,255,0.12); border-radius:1px;"><div style="height:100%; width:${norm}%; background:${c.top_bar_color};"></div></div></div>`; }).join('') + (c.show_other ? `<div style="margin-top:4px;"><div style="font-size:${c.font_small_size}px; opacity:0.75; margin-bottom:2px;">Остальные — ${s.other_gb ?? 0}G (${s.other_pct ?? 0}%)</div><div style="height:${c.top_bar_thickness}px; background:rgba(255,255,255,0.12); border-radius:1px;"><div style="height:100%; width:${clampPct(s.other_norm ?? 0)}%; background:#95a5a6;"></div></div></div>` : '') + `</div>` : ''
    };
    if (c.columns === 1) box.innerHTML = (c.block_order || []).map(k => blocks[k] || '').join('');
    else { const half = Math.ceil((c.block_order || []).length / 2); box.innerHTML = `<div style="display:grid; grid-template-columns:1fr 1fr; gap:${c.padding}px;"><div>${(c.block_order || []).slice(0, half).map(k => blocks[k] || '').join('')}</div><div>${(c.block_order || []).slice(half).map(k => blocks[k] || '').join('')}</div></div>`; }
}

async function saveRainmeterCfg() {
    try { const r = await api('/api/rainmeter/config', 'POST', _collectRmCfg()), d = await r.json().catch(() => ({})); if (r.ok) { alert('✅ Настройки сохранены'); loadRainmeterTab(); } else alert(d.error || 'Ошибка сохранения'); }
    catch (e) { console.error('[Rainmeter] saveRainmeterCfg:', e); alert('Ошибка сети при сохранении'); }
}

async function prepareRainmeterParts() {
    const box = document.getElementById('rm-env-status-box'); if (box) box.innerHTML = '⏳ Проверка Rainmeter, скачивание шрифтов...';
    try { const r = await api('/api/rainmeter/prepare', 'POST', { font_name: document.getElementById('rm-font')?.value || 'Segoe UI' }), d = await r.json(); if (d.env) _applyRmEnvStatus(d.env); if (d.downloaded?.path) { _rmLastInstallerPath = d.downloaded.path; document.getElementById('rm-btn-launch-inst')?.classList.remove('hidden'); } alert(d.success ? '✅ Все шрифты и окружение готовы!' : (d.error || 'Ошибка')); }
    catch (e) { console.error('[Rainmeter] prepare:', e); alert('Ошибка проверки окружения'); }
}

async function launchRainmeterExe() {
    if (!_rmLastInstallerPath) return;
    try { const r = await api('/api/rainmeter/launch_installer', 'POST', { path: _rmLastInstallerPath }); alert((await r.json()).message || 'Готово'); }
    catch (e) { console.error('[Rainmeter] launch:', e); alert('Не удалось запустить установщик'); }
}

async function installRainmeterLocal() {
    try { const r = await api('/api/rainmeter/install', 'POST', _collectRmCfg()), d = await r.json(); if (d.env) _applyRmEnvStatus(d.env); alert(d.message || d.error || 'Готово'); }
    catch (e) { console.error('[Rainmeter] install:', e); alert('Ошибка установки скина'); }
}

async function downloadRmskinPkg() {
    try { const r = await api('/api/rainmeter/config', 'POST', _collectRmCfg()); if (r.ok) window.location.href = '/api/rainmeter/download_rmskin'; else alert((await r.json().catch(() => ({}))).error || 'Ошибка сохранения'); }
    catch (e) { console.error('[Rainmeter] download:', e); alert('Ошибка генерации .rmskin'); }
}

async function saveNewRmPreset() {
    const name = prompt('Название нового пресета виджета:'); if (!name || !name.trim()) return;
    try { const r = await api('/api/rainmeter/presets', 'POST', { name: name.trim(), config: _collectRmCfg() }), d = await r.json(); if (d.success) { _rmPresetsList = d.presets || []; _renderRmPresetsDropdown(); alert('✅ Пресет сохранён в БД!'); } else alert(d.error || 'Ошибка'); }
    catch (e) { console.error('[Rainmeter] savePreset:', e); alert('Ошибка сохранения пресета'); }
}

async function loadChosenRmPreset(pId) {
    if (!pId) return;
    try { const r = await api('/api/rainmeter/presets/load', 'POST', { id: parseInt(pId, 10) }), d = await r.json(); if (d.success && d.config) { _applyRmCfgToForm(d.config); _rmPrevKey = ''; _syncLivePreviewPeriodIfChanged(); alert('✅ Пресет загружен в конструктор'); } else alert(d.error || 'Ошибка загрузки'); }
    catch (e) { console.error('[Rainmeter] loadPreset:', e); alert('Ошибка загрузки пресета'); }
}

async function deleteChosenRmPreset() {
    const pId = document.getElementById('rm-presets-select')?.value;
    if (!pId || !confirm('Удалить выбранный пресет?')) return;
    try { const r = await api('/api/rainmeter/presets/delete', 'POST', { id: parseInt(pId, 10) }), d = await r.json(); if (d.success) { _rmPresetsList = d.presets || []; _renderRmPresetsDropdown(); } else alert(d.error || 'Ошибка'); }
    catch (e) { console.error('[Rainmeter] deletePreset:', e); alert('Ошибка удаления пресета'); }
}
