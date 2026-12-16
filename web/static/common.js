// web/static/common.js
const VALID_TABS = ['torrents', 'merger', 'summary', 'analytics', 'automation', 'tools'];
let CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content || '';

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

async function refreshCsrfToken() {
    try {
        const res = await fetch('/api/csrf', { method: 'GET', credentials: 'same-origin' });
        if (res.status === 401) {
            window.location.href = '/login';
            return false;
        }
        if (!res.ok) return false;
        const data = await res.json();
        if (data && data.csrf_token) {
            CSRF_TOKEN = data.csrf_token;
            const meta = document.querySelector('meta[name="csrf-token"]');
            if (meta) meta.setAttribute('content', CSRF_TOKEN);
            return true;
        }
    } catch (_) {}
    return false;
}

async function api(url, method = 'GET', body = null, _csrfRetried = false) {
    const upperMethod = String(method || 'GET').toUpperCase();
    const opts = { method: upperMethod, headers: {}, credentials: 'same-origin' };
    if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(upperMethod)) {
        opts.headers['X-CSRF-Token'] = CSRF_TOKEN;
        if (body !== null) {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(body);
        }
    }
    try {
        const res = await fetch(url, opts);
        if (res.status === 401) {
            console.error(`[tbr API] 401 Unauthorized: ${upperMethod} ${url}`);
            window.location.href = '/login';
            throw new Error('Auth required');
        }
        if (res.status === 403 && !_csrfRetried && upperMethod !== 'GET') {
            let errJson = null;
            try { errJson = await res.clone().json(); } catch (_) {}
            if (String(errJson?.error || '').includes('CSRF')) {
                const ok = await refreshCsrfToken();
                if (ok) return api(url, upperMethod, body, true);
            }
        }
        if (!res.ok) {
            let detail = '';
            try { detail = await res.clone().text(); } catch (_) {}
            console.error(`[tbr API] HTTP ${res.status} (${upperMethod} ${url}):`, detail.slice(0, 300));
        }
        return res;
    } catch (err) {
        console.error(`[tbr API] Network error (${upperMethod} ${url}):`, err);
        throw err;
    }
}

function getUnitSystem() {
    const ui = typeof getUiSettings === 'function' ? getUiSettings() : {};
    return String(ui.unit_system || localStorage.getItem('tbr_unit_system') || '1024');
}

function formatBytesJS(bytes, isSpeed = false) {
    if (bytes === null || bytes === undefined || isNaN(bytes)) return isSpeed ? '0 B/s' : '0 B';
    const num = parseFloat(bytes);
    if (num <= 0) return isSpeed ? '0 B/s' : '0 B';

    const isDec = (getUnitSystem() === '1000');
    const base = isDec ? 1000.0 : 1024.0;
    const units = isDec
        ? (isSpeed ? ['B/s', 'KB/s', 'MB/s', 'GB/s', 'TB/s', 'PB/s'] : ['B', 'KB', 'MB', 'GB', 'TB', 'PB'])
        : (isSpeed ? ['B/s', 'KiB/s', 'MiB/s', 'GiB/s', 'TiB/s', 'PiB/s'] : ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']);

    let val = num;
    let u = 0;
    while (val >= base && u < units.length - 1) {
        val /= base;
        u++;
    }
    return `${val.toFixed(2)} ${units[u]}`;
}

function toggleUnitSystem() {
    const cur = getUnitSystem();
    const next = cur === '1024' ? '1000' : '1024';
    applyUnitSystem(next);
}

function syncUnitToggleBtn(unitSys) {
    const clean = (unitSys === '1000') ? '1000' : '1024';
    localStorage.setItem('tbr_unit_system', clean);
    const btn = document.getElementById('unit-toggle-btn');
    if (btn) btn.textContent = clean === '1000' ? '📏 1000 (KB)' : '📐 1024 (KiB)';
    return clean;
}

function applyUnitSystem(unitSys, persist = true) {
    const clean = syncUnitToggleBtn(unitSys);
    if (persist && typeof getUiSettings === 'function') {
        const ui = getUiSettings();
        ui.unit_system = clean;
        if (typeof persistUiSettings === 'function') {
            persistUiSettings(ui);
        }
    }

    // Мгновенно обновляем активные элементы на экране без перезагрузки
    if (typeof renderSummaryMeta === 'function' && typeof lastSummaryMeta !== 'undefined') renderSummaryMeta();
    if (typeof applySummarySortAndRender === 'function' && typeof filteredSummaryItems !== 'undefined') applySummarySortAndRender();
    if (typeof filterTorrents === 'function' && typeof visibleTorrents !== 'undefined') filterTorrents();
    if (typeof updateStepperDisplay === 'function') updateStepperDisplay();
    if (typeof updateMergerCalcPreview === 'function') updateMergerCalcPreview();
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
    } else if (active === 'tools') {
        if (typeof loadRainmeterTab === 'function') loadRainmeterTab();
        if (typeof loadToolsTab === 'function') loadToolsTab();
        if (typeof loadSafetyToolsTab === 'function') loadSafetyToolsTab();
        if (typeof loadNetOpsTab === 'function') loadNetOpsTab();
    } else if (active === 'merger') loadTorrents(true);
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
    syncUnitToggleBtn(getUnitSystem());
    await loadMeAndApplyRole();
    applyUnitSystem(getUnitSystem(), false);
    syncTabWithHash();
    if (typeof initSystemStatusAndUpdates === 'function') initSystemStatusAndUpdates();
    if (typeof initTimersUi === 'function') initTimersUi();
    setInterval(checkQbStatus, 5000);
});
