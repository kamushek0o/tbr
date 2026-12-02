# core/desktop_snapshot.py
import time
import threading
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.private_vault import get_hidden_hashes

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_SNAPSHOT = {
    'qb_status': 'waiting',
    'qb_port': 0,
    'up_mbs': 0.0,
    'dl_mbs': 0.0,
    'up_mbps': 0.0,
    'dl_mbps': 0.0,
    'up_speed_mbs': 0.0,
    'dl_speed_mbs': 0.0,
    'up_speed_mbps': 0.0,
    'dl_speed_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init,
    'channel_cap_mbs': round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2),
    'channel_pct': 0.0,
    'disk_path': '—',
    'disk_free_gb': 0.0,
    'disk_total_gb': 0.0,
    'disk_free_pct': 0.0,
    'disk_used_pct': 0.0,
    'tuner_mode': 'off',
    'tuner_mode_name': 'Выключен',
    'tuner_slots': 0,
    'alert_level': 'ok',
    'alert_text': 'Ожидание...',
    'top1_name': '—', 'top1_mbs': 0.0, 'top1_mbps': 0.0,
    'top2_name': '—', 'top2_mbs': 0.0, 'top2_mbps': 0.0,
    'top3_name': '—', 'top3_mbs': 0.0, 'top3_mbps': 0.0,
    'updated_ts': 0,
}


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port):
    up_bps = int((tr or {}).get('up_info_speed') or 0)
    dl_bps = int((tr or {}).get('dl_info_speed') or 0)
    up_mbs = round(up_bps / (1024 * 1024), 2)
    dl_mbs = round(dl_bps / (1024 * 1024), 2)
    up_mbps = round((up_bps * 8) / 1_000_000.0, 1)
    dl_mbps = round((dl_bps * 8) / 1_000_000.0, 1)
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_mbs = round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    disk = get_monitored_disk_info(live)
    free_b = int(disk.get('free_bytes') or 0)
    tot_b = int(disk.get('total_bytes') or 0)
    free_gb = round(free_b / (1024 ** 3), 1)
    tot_gb = round(tot_b / (1024 ** 3), 1)
    free_pct = round((free_b / tot_b) * 100.0, 1) if tot_b > 0 else 0.0
    used_pct = round(max(0.0, 100.0 - free_pct), 1) if tot_b > 0 else 0.0

    t_mode = (tuner_st or {}).get('mode', 'off')
    if t_mode == 'off' or t_mode not in (profiles_map or {}):
        t_name = 'Выключен'
        t_slots = int(((tuner_st or {}).get('baseline') or {}).get('max_uploads') or 0)
    else:
        p_obj = profiles_map[t_mode]
        t_name = str(p_obj.get('name') or t_mode)
        t_slots = int(((tuner_st or {}).get('current_limits') or {}).get('max_uploads') or 0)

    min_disk_gib = float(cfg.getint('Alert_Disk_Min_GiB', 0) or 0)
    if not qb_up:
        qb_st, al_lvl, al_txt = 'offline', 'crit', 'qBittorrent не отвечает'
    elif min_disk_gib > 0 and tot_b > 0 and free_gb < min_disk_gib:
        qb_st, al_lvl, al_txt = 'online', 'warn', f'Мало места: {free_gb} GiB'
    else:
        qb_st, al_lvl, al_txt = 'online', 'ok', 'OK'

    hidden = get_hidden_hashes(live) if live else set()
    visible_active = [
        v for h, v in (live or {}).items()
        if h.lower() not in hidden and int(v.get('upspeed') or 0) > 0
    ]
    visible_active.sort(key=lambda x: int(x.get('upspeed') or 0), reverse=True)

    tops = []
    for i in range(3):
        if i < len(visible_active):
            t_item = visible_active[i]
            sp = int(t_item.get('upspeed') or 0)
            nm = str(t_item.get('name') or '—').replace('"', "'")[:34]
            tops.append((nm, round(sp / (1024 * 1024), 2), round((sp * 8) / 1_000_000.0, 1)))
        else:
            tops.append(('—', 0.0, 0.0))

    snap = {
        'qb_status': qb_st,
        'qb_port': int(port or 0),
        'up_mbs': up_mbs,
        'dl_mbs': dl_mbs,
        'up_mbps': up_mbps,
        'dl_mbps': dl_mbps,
        'up_speed_mbs': up_mbs,
        'dl_speed_mbs': dl_mbs,
        'up_speed_mbps': up_mbps,
        'dl_speed_mbps': dl_mbps,
        'channel_cap_mbps': cap_mbps,
        'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '—'),
        'disk_free_gb': free_gb,
        'disk_total_gb': tot_gb,
        'disk_free_pct': free_pct,
        'disk_used_pct': used_pct,
        'tuner_mode': t_mode,
        'tuner_mode_name': t_name,
        'tuner_slots': t_slots,
        'alert_level': al_lvl,
        'alert_text': al_txt,
        'top1_name': tops[0][0], 'top1_mbs': tops[0][1], 'top1_mbps': tops[0][2],
        'top2_name': tops[1][0], 'top2_mbs': tops[1][1], 'top2_mbps': tops[1][2],
        'top3_name': tops[2][0], 'top3_mbs': tops[2][1], 'top3_mbps': tops[2][2],
        'updated_ts': int(time.time()),
    }
    with _LOCK:
        _SNAPSHOT.update(snap)


def get_desktop_snapshot():
    with _LOCK:
        return dict(_SNAPSHOT)
