# web/routes/hygiene_bp.py
import os
import json
import urllib.parse
from flask import Blueprint, request, jsonify, Response, g
from utils.config import cfg
from utils.helpers import BT_BACKUP_PATH
from core.qb.qb_api import detect_qbittorrent_port, get_live_torrent_info, delete_torrents
from core.ops.hygiene_trackers import scan_quarantine, scan_stalled_incompletes, scan_dead_weight
from core.ops.hygiene_disk import scan_bt_backup_garbage, scan_inner_content_junk, trash_paths_list
from core.ops.torrent_archiver import sync_torrent_archive, list_archived_torrents, get_archived_torrent_bytes, export_archive_zip_by_tag
from core.qb.fastresume_merger import paths_overlap
from core.qb.soft_trash import move_to_trash
from core.ops.app_state_db import app_state_db
from web.security import HASH_RE

hygiene_bp = Blueprint('hygiene_bp', __name__)


def _not_admin():
    return g.get('role') != 'admin'


def _read_bt_torrent_bytes(t_hash):
    if not t_hash or not os.path.isdir(BT_BACKUP_PATH):
        return None
    target = t_hash.lower() + '.torrent'
    for fname in os.listdir(BT_BACKUP_PATH):
        if fname.lower() == target:
            try:
                with open(os.path.join(BT_BACKUP_PATH, fname), 'rb') as f:
                    return f.read()
            except OSError:
                return None
    return None


@hygiene_bp.route('/api/hygiene/quarantine')
def api_hygiene_quarantine():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    hrs = request.args.get('hours', 72, type=int)
    apply_tags = request.args.get('tag', '0') == '1'
    return jsonify(scan_quarantine(hours_threshold=hrs, apply_tags=apply_tags))


@hygiene_bp.route('/api/hygiene/incompletes')
def api_hygiene_incompletes():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    days = request.args.get('days', 0, type=int)
    return jsonify(scan_stalled_incompletes(stalled_days=days))


@hygiene_bp.route('/api/hygiene/dead_weight')
def api_hygiene_dead_weight():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    days = request.args.get('days', 30, type=int)
    seeds = request.args.get('min_seeds', 10, type=int)
    return jsonify(scan_dead_weight(idle_days=days, min_seeds=seeds))


@hygiene_bp.route('/api/hygiene/delete_torrents_soft', methods=['POST'])
def api_hygiene_delete_torrents_soft():
    """Удаляет торренты из qB и переносит файлы в _tbr_trash с защитой общих папок и сохранением .torrent."""
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    items = data.get('items') or []
    if not isinstance(items, list) or not items:
        return jsonify({'success': False, 'error': 'Пустой список'}), 400

    ip, port = detect_qbittorrent_port(cfg.config)
    if not port:
        return jsonify({'success': False, 'error': 'qBittorrent недоступен'}), 400

    live = get_live_torrent_info(ip, port)
    live_lower = {k.lower(): v for k, v in live.items()}
    del_hashes = {str(it.get('hash', '')).strip().lower() for it in items if HASH_RE.fullmatch(str(it.get('hash', '')).strip())}
    other_paths = [
        str(v.get('content_path') or '').strip()
        for k, v in live_lower.items() if k not in del_hashes and str(v.get('content_path') or '').strip()
    ]

    removed, trashed, skipped_shared = 0, 0, 0
    for it in items:
        h = str(it.get('hash', '')).strip()
        if not HASH_RE.fullmatch(h):
            continue
        lv = live_lower.get(h.lower(), {})
        sp = str(lv.get('save_path') or '').strip()
        cp = str(lv.get('content_path') or it.get('content_path') or '').strip()
        nm = str(lv.get('name') or it.get('name') or h)

        # Копируем .torrent до удаления из qB, иначе клиент сразу сотрёт его из BT_backup
        tor_bytes = _read_bt_torrent_bytes(h)

        if delete_torrents(ip, port, h, delete_files=False):
            removed += 1
            if cp:
                is_root = bool(sp and os.path.normcase(os.path.abspath(cp)) == os.path.normcase(os.path.abspath(sp)))
                is_shared = any(paths_overlap(cp, op) for op in other_paths)
                if is_root or is_shared:
                    skipped_shared += 1
                else:
                    ok, meta = move_to_trash(cp, name=nm, t_hash=h, actor='admin')
                    if ok:
                        trashed += 1
                        if tor_bytes and isinstance(meta, dict) and not meta.get('has_torrent'):
                            try:
                                item_dir = os.path.join(meta['trash_root'], meta['id'])
                                with open(os.path.join(item_dir, 'backup.torrent'), 'wb') as tf:
                                    tf.write(tor_bytes)
                                meta['has_torrent'] = True
                                with open(os.path.join(item_dir, 'meta.json'), 'w', encoding='utf-8') as mf:
                                    json.dump(meta, mf, ensure_ascii=False, indent=2)
                            except OSError:
                                pass

    if removed:
        app_state_db.add_audit_event('system', 'Гигиена -> _tbr_trash', f'Удалено: {removed}, в корзину: {trashed}, защищено общих: {skipped_shared}', actor='admin')
    return jsonify({'success': True, 'removed': removed, 'trashed': trashed, 'skipped_shared': skipped_shared})


@hygiene_bp.route('/api/hygiene/bt_backup')
def api_hygiene_bt_backup():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify(scan_bt_backup_garbage())


@hygiene_bp.route('/api/hygiene/inner_junk')
def api_hygiene_inner_junk():
    if _not_admin():
        return jsonify({'error': 'Только для Admin'}), 403
    return jsonify(scan_inner_content_junk())


@hygiene_bp.route('/api/hygiene/trash_paths', methods=['POST'])
def api_hygiene_trash_paths():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    data = request.get_json(silent=True) or {}
    paths = data.get('paths') or []
    reason = str(data.get('reason', 'hygiene'))[:32]
    if not isinstance(paths, list) or not paths:
        return jsonify({'success': False, 'error': 'Пустой список'}), 400
    ok, moved, errors = trash_paths_list(paths, actor='admin', reason=reason)
    return jsonify({'success': ok, 'moved': len(moved), 'errors': errors})


@hygiene_bp.route('/api/archive/sync', methods=['POST'])
def api_archive_sync():
    if _not_admin():
        return jsonify({'success': False, 'error': 'Только для Admin'}), 403
    return jsonify(sync_torrent_archive())


@hygiene_bp.route('/api/archive/list')
def api_archive_list():
    q = request.args.get('q', '')
    tag = request.args.get('tag', '')
    return jsonify({'items': list_archived_torrents(query=q, tag=tag, role=g.get('role') or 'viewer')})


@hygiene_bp.route('/api/archive/download')
def api_archive_download():
    h = request.args.get('hash', '')
    if not HASH_RE.fullmatch(h):
        return "Некорректный хэш", 400
    raw, fname = get_archived_torrent_bytes(h, role=g.get('role') or 'viewer')
    if not raw:
        return "Файл не найден или скрыт", 404
    return Response(raw, mimetype='application/x-bittorrent', headers={'Content-Disposition': f"attachment; filename*=UTF-8''{urllib.parse.quote(fname)}"})


@hygiene_bp.route('/api/archive/export_zip')
def api_archive_export_zip():
    tag = request.args.get('tag', '').strip()
    zbytes, cnt = export_archive_zip_by_tag(tag=tag, role=g.get('role') or 'viewer')
    if cnt == 0:
        return "Нет файлов для выгрузки", 404
    fname = f"torrents_archive_{tag or 'all'}.zip"
    safe_ascii = ''.join(ch if ch.isascii() and (ch.isalnum() or ch in '._-') else '_' for ch in fname)
    return Response(zbytes, mimetype='application/zip', headers={
        'Content-Disposition': f'attachment; filename="{safe_ascii}"; filename*=UTF-8\'\'{urllib.parse.quote(fname)}'
    })
