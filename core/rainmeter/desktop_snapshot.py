# core/rainmeter/desktop_snapshot.py
import json
import time
import threading
from utils.config import cfg
from core.ops.disk_monitor import get_monitored_disk_info
from core.rainmeter.desktop_metrics import (
    invalidate_metrics_cache,
    refresh_24h_buckets_if_due,
    compute_top10_cached as _compute_top10_cached,
)

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_cap_mbs_init = round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2)

_SNAPSHOT = {
    'qb_status': 'waiting', 'qb_port': 0,
    'up_mib': 0.0, 'dl_mib': 0.0, 'up_mbs': 0.0, 'dl_mbs': 0.0,
    'up_mbps': 0.0, 'dl_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init, 'channel_cap_mbs': _cap_mbs_init,
    'channel_pct': 0.0,
    'disk_path': '-', 'disk_free_gb': 0.0, 'disk_total_gb': 0.0, 'disk_free_pct': 0.0, 'disk_used_pct': 0.0,
    'tuner_mode': 'off', 'tuner_mode_name': 'Выключен', 'tuner_slots': 0,
    'alert_level': 'ok', 'alert_text': 'Ожидание...',
    'h_max_gb': 0.0, 'top_group_by': 'torrents', 'top_period': 'all', 'top_total_gb': 0.0,
    'other_gb': 0.0, 'other_pct': 0.0, 'other_norm': 0.0, 'updated_ts': 0,
}
for _i in range(24):
    _SNAPSHOT[f'h{_i}'] = 0.0
for _i in range(1, 11):
    _SNAPSHOT[f'top{_i}_name'] = '-'
    _SNAPSHOT[f'top{_i}_gb'] = 0.0
    _SNAPSHOT[f'top{_i}_pct'] = 0.0
    _SNAPSHOT[f'top{_i}_norm'] = 0.0


def invalidate_desktop_cache():
    invalidate_metrics_cache()


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port, top_group_by=None, top_period=None):
    up_bps = int((tr or {}).get('up_info_speed') or 0)
    dl_bps = int((tr or {}).get('dl_info_speed') or 0)
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_mbs = round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    disk = get_monitored_disk_info(live)
    free_b, tot_b = int(disk.get('free_bytes') or 0), int(disk.get('total_bytes') or 0)
    free_gb, tot_gb = round(free_b / (1024 ** 3), 1), round(tot_b / (1024 ** 3), 1)
    free_pct = round((free_b / tot_b) * 100.0, 1) if tot_b > 0 else 0.0
    used_pct = round(max(0.0, 100.0 - free_pct), 1) if tot_b > 0 else 0.0

    t_mode = (tuner_st or {}).get('mode', 'off')
    if t_mode == 'off' or t_mode not in (profiles_map or {}):
        t_name = 'Выключен'
        t_slots = int(((tuner_st or {}).get('baseline') or {}).get('max_uploads') or 0)
    else:
        t_name = str(profiles_map[t_mode].get('name') or t_mode)
        t_slots = int(((tuner_st or {}).get('current_limits') or {}).get('max_uploads') or 0)

    min_disk_gib = float(cfg.getint('Alert_Disk_Min_GiB', 0) or 0)
    if not qb_up:
        qb_st, al_lvl, al_txt = 'offline', 'crit', 'qB не отвечает'
    elif min_disk_gib > 0 and tot_b > 0 and free_gb < min_disk_gib:
        qb_st, al_lvl, al_txt = 'online', 'warn', f'Мало места: {free_gb} GiB'
    else:
        qb_st, al_lvl, al_txt = 'online', 'ok', 'OK'

    try:
        rm_saved = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
    except Exception:
        rm_saved = {}

    grp = top_group_by or rm_saved.get('top_group_by') or _SNAPSHOT.get('top_group_by', 'torrents')
    if grp not in ('torrents', 'trackers', 'tags'):
        grp = 'torrents'
    per = top_period or rm_saved.get('top_period') or _SNAPSHOT.get('top_period', 'all')
    if per not in ('1d', '7d', '30d', 'all'):
        per = 'all'

    h_buckets, h_max_gb = refresh_24h_buckets_if_due()
    top_data = _compute_top10_cached(live, grp, per)

    snap = {
        'qb_status': qb_st, 'qb_port': int(port or 0),
        'up_mib': round(up_bps / (1024 * 1024), 2), 'dl_mib': round(dl_bps / (1024 * 1024), 2),
        'up_mbs': round(up_bps / 1_000_000.0, 2), 'dl_mbs': round(dl_bps / 1_000_000.0, 2),
        'up_mbps': round((up_bps * 8) / 1_000_000.0, 1), 'dl_mbps': round((dl_bps * 8) / 1_000_000.0, 1),
        'channel_cap_mbps': cap_mbps, 'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '-').replace('=', '-'),
        'disk_free_gb': free_gb, 'disk_total_gb': tot_gb, 'disk_free_pct': free_pct, 'disk_used_pct': used_pct,
        'tuner_mode': t_mode, 'tuner_mode_name': t_name.replace('=', '-'), 'tuner_slots': t_slots,
        'alert_level': al_lvl, 'alert_text': al_txt.replace('=', '-'),
        'h_max_gb': h_max_gb, 'top_group_by': grp, 'top_period': per,
        'updated_ts': int(time.time()),
    }
    for i in range(24):
        snap[f'h{i}'] = h_buckets[i]
    snap.update(top_data)

    with _LOCK:
        _SNAPSHOT.update(snap)


def get_desktop_snapshot():
    with _LOCK:
        return dict(_SNAPSHOT)


def get_preview_snapshot(top_group_by=None, top_period=None, scale_24h=None, scale_top=None, update_snapshot=False):
    snap = get_desktop_snapshot()
    try:
        from core.qb.qb_api import detect_qbittorrent_port, get_live_torrent_info
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
    except Exception:
        live = {}

    grp = top_group_by if top_group_by in ('torrents', 'trackers', 'tags') else snap.get('top_group_by', 'torrents')
    per = top_period if top_period in ('all', '1d', '7d', '30d') else snap.get('top_period', 'all')
    h_buckets, h_max_gb = refresh_24h_buckets_if_due(scale_24h=scale_24h)
    top_data = _compute_top10_cached(live, grp, per, scale_top=scale_top)

    patch = {'h_max_gb': h_max_gb, 'top_group_by': grp, 'top_period': per}
    for i in range(24):
        patch[f'h{i}'] = h_buckets[i]
    patch.update(top_data)
    snap.update(patch)

    if update_snapshot:
        with _LOCK:
            _SNAPSHOT.update(patch)
    return snap


def format_desktop_kv(snap=None):
    data = snap if snap is not None else get_desktop_snapshot()
    lines = []
    for k, v in data.items():
        if v is None:
            clean_v = '-'
        elif isinstance(v, (int, float)):
            clean_v = str(v)
        else:
            clean_v = str(v).replace('\r', ' ').replace('\n', ' ').strip()
            if not clean_v or clean_v.lower() in ('none', 'null'):
                clean_v = '-'
        lines.append(f"{k}={clean_v}")
    return "\n" + "\n".join(lines) + "\n"
