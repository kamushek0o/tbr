// web/static/inbox_views_ui.js
function openPreflightModal() {
    document.getElementById('pf-url').value = '';
    document.getElementById('pf-file').value = '';
    document.getElementById('pf-save-path').value = '';
    document.getElementById('pf-tags').value = '';
    document.getElementById('pf-paused').checked = false;
    document.getElementById('pf-result-box').innerHTML = '<span class="muted-text">Вставьте magnet/ссылку или выберите .torrent и нажмите «Проверить».</span>';
    document.getElementById('preflight-modal').style.display = 'flex';
}

async function runPreflightCheck() {
    const box = document.getElementById('pf-result-box');
    const fileInp = document.getElementById('pf-file');
    const url = document.getElementById('pf-url').value.trim();
    const savePath = document.getElementById('pf-save-path').value.trim();
    box.innerHTML = '⏳ Проверка места и поиск дублей...';

    let res;
    if (fileInp.files.length) {
        const fd = new FormData();
        fd.append('file', fileInp.files[0]);
        fd.append('save_path', savePath);
        res = await fetch('/api/inbox/preflight', { method: 'POST', headers: { 'X-CSRF-Token': CSRF_TOKEN }, body: fd });
    } else {
        res = await api('/api/inbox/preflight', 'POST', { url, save_path: savePath });
    }
    const d = await res.json();
    if (!d.success) { box.innerHTML = `<span style="color:var(--danger);">❌ ${escapeHtml(d.error || 'Ошибка')}</span>`; return; }

    const simHtml = (d.similar || []).length
        ? `<div class="mt-10" style="color:var(--warning);"><b>⚠️ Похожие раздачи в клиенте:</b><br>${d.similar.map(s => `• ${escapeHtml(s.name)} (${s.similarity}%)`).join('<br>')}</div>`
        : '<div class="lbl-xs accent-txt mt-10">✅ Дубликатов в библиотеке не найдено</div>';
    const warnHtml = d.warning ? `<div class="lbl-xs orange-txt mt-10">ℹ️ ${escapeHtml(d.warning)}</div>` : '';
    box.innerHTML = `
        <div><b>${escapeHtml(d.name)}</b> (${escapeHtml(d.size_fmt)})</div>
        <div class="lbl-xs muted-text mt-10">Свободно на диске: <b>${escapeHtml(d.disk_free_fmt)}</b> • В очереди: <b>${escapeHtml(d.queue_left_fmt)}</b> • Реально свободно: <b class="${d.space_ok ? 'accent-txt' : 'orange-txt'}">${escapeHtml(d.real_free_fmt)}</b></div>
        ${warnHtml}${simHtml}
    `;
}

async function submitPreflightAdd() {
    const fileInp = document.getElementById('pf-file');
    const url = document.getElementById('pf-url').value.trim();
    const savePath = document.getElementById('pf-save-path').value.trim();
    const tags = document.getElementById('pf-tags').value.trim();
    const paused = document.getElementById('pf-paused').checked;

    let res;
    if (fileInp.files.length) {
        const fd = new FormData();
        fd.append('file', fileInp.files[0]);
        fd.append('save_path', savePath);
        fd.append('tags', tags);
        fd.append('paused', paused ? '1' : '0');
        res = await fetch('/api/inbox/add', { method: 'POST', headers: { 'X-CSRF-Token': CSRF_TOKEN }, body: fd });
    } else {
        res = await api('/api/inbox/add', 'POST', { url, save_path: savePath, tags, paused });
    }
    const d = await res.json();
    alert(d.message || d.error);
    if (d.success) {
        document.getElementById('preflight-modal').style.display = 'none';
        if (typeof loadTorrents === 'function') loadTorrents(true);
    }
}

async function toggleSelectedSniper() {
    if (typeof selectedHash === 'undefined' || !selectedHash) return alert(t('err_select_torrent'));
    const res = await api('/api/snipers', 'POST', { hash: selectedHash, idle_hours: 4 });
    const d = await res.json();
    if (d.success) alert(d.active ? '🎯 Маячок включён! Пришлёт пуш по завершении, зависании (>4ч) или нехватке места.' : '🔕 Маячок снят.');
}

async function loadSavedViews() {
    const bar = document.getElementById('saved-views-bar');
    if (!bar) return;
    try {
        const res = await api('/api/views');
        if (!res.ok) return;
        const views = (await res.json()).views || [];
        bar.innerHTML = '';
        views.forEach(v => {
            const sp = document.createElement('span');
            sp.className = 'badge badge-dl pointer';
            sp.style.gap = '5px';
            sp.textContent = `🔖 ${v.name}`;
            sp.addEventListener('click', () => applySavedView(v.filters));
            if (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin') {
                const del = document.createElement('b');
                del.textContent = '✕';
                del.addEventListener('click', (e) => {
                    e.stopPropagation();
                    deleteSavedView(v.id);
                });
                sp.appendChild(del);
            }
            bar.appendChild(sp);
        });
        if (typeof CURRENT_ROLE === 'undefined' || CURRENT_ROLE === 'admin') {
            const btn = document.createElement('button');
            btn.className = 'btn btn-secondary btn-xs';
            btn.textContent = '+ Вид';
            btn.addEventListener('click', saveCurrentView);
            bar.appendChild(btn);
        }
    } catch (e) {}
}

function applySavedView(flt) {
    if (!flt) return;
    if (document.getElementById('search-box')) document.getElementById('search-box').value = flt.q || '';
    if (document.getElementById('filter-tag-select')) document.getElementById('filter-tag-select').value = flt.tag || '';
    if (document.getElementById('filter-tracker-select')) document.getElementById('filter-tracker-select').value = flt.tracker || '';
    if (document.getElementById('filter-tracker-err-select')) document.getElementById('filter-tracker-err-select').value = flt.err || '';
    if (typeof filterTorrents === 'function') filterTorrents();
}

async function saveCurrentView() {
    const name = prompt('Название быстрого вида (например: Ошибки или Игры):');
    if (!name || !name.trim()) return;
    const filters = {
        q: document.getElementById('search-box')?.value || '',
        tag: document.getElementById('filter-tag-select')?.value || '',
        tracker: document.getElementById('filter-tracker-select')?.value || '',
        err: document.getElementById('filter-tracker-err-select')?.value || ''
    };
    await api('/api/views', 'POST', { name: name.trim(), filters });
    loadSavedViews();
}

async function deleteSavedView(id) {
    await api('/api/views/delete', 'POST', { id });
    loadSavedViews();
}

document.addEventListener('DOMContentLoaded', () => {
    setTimeout(loadSavedViews, 600);
});
