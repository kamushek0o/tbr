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
        const isAdm = Boolean(mem.is_admin);
        const warnBox = document.getElementById('wc-admin-warn');
        warnBox?.classList.toggle('hidden', hasPriv);
        if (!hasPriv && isAdm && warnBox) {
            const msgEl = warnBox.querySelector('span');
            if (msgEl) msgEl.innerHTML = `⚠️ Процесс уже Администратор, но не выдана привилегия <code>SeProfileSingleProcessPrivilege</code> (${escapeHtml(mem.priv_error || 'err')}).`;
            document.getElementById('wc-btn-elevate')?.classList.add('hidden');
        } else {
            document.getElementById('wc-btn-elevate')?.classList.remove('hidden');
        }
        document.getElementById('wc-btn-clean-now').disabled = !hasPriv;
        if (badge) {
            badge.className = hasPriv ? 'badge badge-up' : 'badge badge-stall';
            badge.textContent = hasPriv ? '🟢 Права Администратора OK' : (isAdm ? '⚠️ Админ без SeProfile' : '⚠️ Нет прав Админа');
        }

        document.getElementById('wc-free-val').textContent = mem.exact_lists ? `${_fmtMbOrGb(mem.free_mb)} (${mem.free_pct}%)` : `~${_fmtMbOrGb(mem.free_mb)} (avail)`;
        const avEl = document.getElementById('wc-avail-val');
        if (avEl) avEl.textContent = `${_fmtMbOrGb(mem.avail_mb)} (${mem.avail_pct ?? 0}%)`;
        document.getElementById('wc-standby-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.standby_mb) : 'нужны права Адм.';
        document.getElementById('wc-mod-val').textContent = mem.exact_lists ? _fmtMbOrGb(mem.modified_mb) : 'нужны права Адм.';
        const pgEl = document.getElementById('wc-paged-val');
        if (pgEl) pgEl.textContent = mem.paged_pool_mb ? _fmtMbOrGb(mem.paged_pool_mb) : '—';
        document.getElementById('wc-24h-val').textContent = _fmtMbOrGb(d.freed_24h_mb || 0);
        document.getElementById('wc-last-val').textContent = d.last_clean_fmt || '—';
        document.getElementById('wc-loop-warn')?.classList.toggle('hidden', !d.unachievable_warn);

        const advBox = document.getElementById('wc-qb-advisor');
        if (advBox) {
            if (!adv.qb_online) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> клиент сейчас не отвечает.';
            else if (!adv.supported) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> параметр <code>memory_working_set_limit</code> не поддерживается этой версией qB.';
            else if (adv.limit_mib === 0) advBox.innerHTML = '💡 <b>Советник qBittorrent:</b> лимит рабочего набора (<code>memory_working_set_limit</code>) сейчас <b>0 (без ограничений)</b>. Аппетиты <code>mmap</code> можно дополнительно ограничить в настройках qB.';
            else advBox.innerHTML = `✅ <b>Советник qBittorrent:</b> задано ограничение <code>memory_working_set_limit = ${adv.limit_mib} MiB</code>.`;
        }

        if (!document.activeElement?.matches('#win-cache-card input, #win-cache-card select')) {
            document.getElementById('wc-auto-en').checked = Boolean(st.auto_enabled);
            document.getElementById('wc-min-free').value = st.min_free_pct ?? 12;
            document.getElementById('wc-min-sb').value = st.min_standby_mb ?? 1024;
            document.getElementById('wc-cooldown').value = st.cooldown_sec ?? 300;
            document.getElementById('wc-flush-mod').checked = Boolean(st.flush_modified);
            const fpChk = document.getElementById('wc-flush-paged');
            if (fpChk) fpChk.checked = Boolean(st.flush_paged_pool);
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
        setTimeout(() => {
            const poll = setInterval(async () => {
                try {
                    const r = await fetch('/api/version');
                    if (r.ok) { clearInterval(poll); window.location.reload(); }
                } catch (_) {}
            }, 1200);
        }, 2200);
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
            flush_modified: document.getElementById('wc-flush-mod').checked,
            flush_paged_pool: document.getElementById('wc-flush-paged')?.checked || false
        };
        const res = await api('/api/win_cache/settings', 'POST', payload);
        const d = await res.json();
        if (!res.ok || !d.success) return alert(d.error || 'Ошибка сохранения');
        alert('✅ Настройки контроллера кэша сохранены');
        loadWinCacheStatus();
    } catch (e) { console.error('[WinCache] saveWinCacheSettings:', e); }
}

async function cleanWinCacheNow() {
    const flushMod = document.getElementById('wc-flush-mod').checked;
    const flushPaged = document.getElementById('wc-flush-paged')?.checked || false;
    const btn = document.getElementById('wc-btn-clean-now');
    if (btn) btn.disabled = true;
    try {
        const res = await api('/api/win_cache/clean', 'POST', { flush_modified: flushMod, flush_paged_pool: flushPaged });
        const d = await res.json();
        alert(d.success ? `✅ ${d.message}` : `❌ ${d.message || d.error}`);
        await loadWinCacheStatus();
    } catch (e) { console.error('[WinCache] cleanWinCacheNow:', e); await loadWinCacheStatus(); }
}

setInterval(() => {
    const tab = document.getElementById('tab-automation');
    if (tab && tab.classList.contains('active') && !document.hidden && (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin')) loadWinCacheStatus();
}, 10000);
