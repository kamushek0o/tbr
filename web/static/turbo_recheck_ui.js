// web/static/turbo_recheck_ui.js
async function loadTurboRecheckStatus() {
    try {
        const res = await api('/api/turbo_recheck/status');
        if (!res.ok) return;
        const d = await res.json();

        const badge = document.getElementById('turbo-recheck-status-badge');
        const hBadge = document.getElementById('turbo-recheck-header-badge');
        const rBtn = document.getElementById('btn-turbo-emergency-restore');

        if (!(document.activeElement && document.activeElement.closest('#tab-automation'))) {
            const chk = document.getElementById('turbo-recheck-en');
            if (chk) chk.checked = Boolean(d.enabled);
            const sc = document.getElementById('turbo-recheck-scope');
            if (sc) sc.value = d.scope_mode || 'ALL';
            const cd = document.getElementById('turbo-recheck-cooldown');
            if (cd) cd.value = d.cooldown_sec ?? 10;
            const pChk = document.getElementById('turbo-pause-checked-en');
            if (pChk) pChk.checked = Boolean(d.pause_checked_on_finish);
        }

        if (d.is_active) {
            const driveTxt = d.target_drive ? ` на ${d.target_drive}` : '';
            const txt = `⚡ Активен (пауза: ${d.paused_count}${driveTxt})`;
            if (badge) { badge.className = 'badge badge-stall'; badge.textContent = txt; }
            if (hBadge) { hBadge.textContent = txt; hBadge.classList.remove('hidden'); }
            if (rBtn) rBtn.classList.remove('hidden');
        } else {
            if (badge) {
                badge.className = d.enabled ? 'badge badge-up' : 'badge badge-pause';
                badge.textContent = d.enabled ? 'Готов к перехвату' : 'Выключен';
            }
            if (hBadge) hBadge.classList.add('hidden');
            if (rBtn) rBtn.classList.add('hidden');
        }
    } catch (e) {
        console.error('[TurboRecheck] loadStatus:', e);
    }
}

async function saveTurboRecheckSettings() {
    try {
        const payload = {
            enabled: document.getElementById('turbo-recheck-en')?.checked || false,
            scope_mode: document.getElementById('turbo-recheck-scope')?.value || 'ALL',
            cooldown_sec: parseInt(document.getElementById('turbo-recheck-cooldown')?.value) || 10,
            pause_checked_on_finish: document.getElementById('turbo-pause-checked-en')?.checked || false
        };
        const res = await api('/api/turbo_recheck/settings', 'POST', payload);
        const d = await res.json();
        if (!res.ok || !d.success) return alert(d.error || 'Ошибка сохранения');
        loadTurboRecheckStatus();
    } catch (e) {
        console.error('[TurboRecheck] saveSettings:', e);
    }
}

async function emergencyRestoreTurboRecheck() {
    if (!confirm('Принудительно вернуть в работу все раздачи из слепка Турбо-Речека прямо сейчас?')) return;
    try {
        const res = await api('/api/turbo_recheck/emergency_restore', 'POST');
        const d = await res.json();
        alert(d.message || (d.success ? 'Готово' : 'Ошибка'));
        loadTurboRecheckStatus();
        if (typeof loadTorrents === 'function') loadTorrents(true);
    } catch (e) {
        console.error('[TurboRecheck] emergencyRestore:', e);
    }
}

setInterval(() => {
    if (!document.hidden) loadTurboRecheckStatus();
}, 4000);
