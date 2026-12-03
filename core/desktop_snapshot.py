# core/desktop_snapshot.py
import math
import time
import datetime
import threading
import urllib.parse
from utils.config import cfg
from core.disk_monitor import get_monitored_disk_info
from core.private_vault import get_hidden_hashes, get_vault_settings
from core.scheduler import MIN_DELTA_SEC

_LOCK = threading.Lock()
_cap_mbps_init = max(10, cfg.getint('Max_Channel_Mbps', 1000))
_cap_mbs_init = round((_cap_mbps_init * 1_000_000) / 8.0 / (1024 * 1024), 2)

_SNAPSHOT = {
    'qb_status': 'waiting', 'qb_port': 0,
    'up_mib': 0.0, 'dl_mib': 0.0,
    'up_mbs': 0.0, 'dl_mbs': 0.0,
    'up_mbps': 0.0, 'dl_mbps': 0.0,
    'channel_cap_mbps': _cap_mbps_init,
    'channel_cap_mbs': _cap_mbs_init,
    'channel_pct': 0.0,
    'disk_path': '-', 'disk_free_gb': 0.0, 'disk_total_gb': 0.0, 'disk_free_pct': 0.0, 'disk_used_pct': 0.0,
    'tuner_mode': 'off', 'tuner_mode_name': 'Выключен', 'tuner_slots': 0,
    'alert_level': 'ok', 'alert_text': 'Ожидание...',
    'h_max_gb': 0.0,
    'top_group_by': 'torrents', 'top_total_gb': 0.0,
    'other_gb': 0.0, 'other_pct': 0.0, 'other_norm': 0.0,
    'updated_ts': 0,
}
for _i in range(24):
    _SNAPSHOT[f'h{_i}'] = 0.0
for _i in range(1, 11):
    _SNAPSHOT[f'top{_i}_name'] = '-'
    _SNAPSHOT[f'top{_i}_gb'] = 0.0
    _SNAPSHOT[f'top{_i}_pct'] = 0.0
    _SNAPSHOT[f'top{_i}_norm'] = 0.0

_HOURLY_CACHE_TS = 0.0
_HOURLY_BUCKETS = [0.0] * 24
_HOURLY_MAX_GB = 0.0
_TOP10_CACHE_TS = 0.0
_TOP10_CACHE_GRP = ''
_TOP10_CACHE_DATA = None


def _refresh_24h_buckets_if_due():
    global _HOURLY_CACHE_TS, _HOURLY_BUCKETS, _HOURLY_MAX_GB
    now = time.time()
    if (now - _HOURLY_CACHE_TS) < 30.0:
        return _HOURLY_BUCKETS, _HOURLY_MAX_GB
    _HOURLY_CACHE_TS = now
    try:
        from core.summary_tracker import summary_tracker
        cur_hour_dt = datetime.datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0)
        start_ts = (cur_hour_dt - datetime.timedelta(hours=23)).timestamp()
        rows = summary_tracker.db.get_snapshots_since(start_ts - 3600)
        raw_bytes = [0.0] * 24
        prev = None
        for r in rows:
            if prev is not None:
                t1, t2 = float(prev['timestamp']), float(r['timestamp'])
                dt = t2 - t1
                d = max(0, int(r['total_uploaded']) - int(prev['total_uploaded']))
                if dt >= MIN_DELTA_SEC and d > 0:
                    cur_t = datetime.datetime.fromtimestamp(t1).replace(minute=0, second=0, microsecond=0).timestamp()
                    while cur_t < t2:
                        b_end = cur_t + 3600.0
                        ov = min(t2, b_end) - max(t1, cur_t)
                        idx = int((cur_t - start_ts) // 3600)
                        if ov > 0 and 0 <= idx < 24:
                            raw_bytes[idx] += d * (ov / dt)
                        cur_t = b_end
            prev = r
        max_b = max(raw_bytes) if raw_bytes else 0.0
        _HOURLY_MAX_GB = round(max_b / (1024 ** 3), 2)
        try:
            rm_c = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
        except Exception:
            rm_c = {}
        is_log = (rm_c.get('scale_24h') == 'log10')
        max_log = math.log10(1.0 + max_b) if max_b > 0 else 1.0

        buckets = []
        for b in raw_bytes:
            if max_b <= 0:
                buckets.append(0.0)
            elif is_log:
                buckets.append(round((math.log10(1.0 + max(0.0, b)) / max_log) * 100.0, 1))
            else:
                buckets.append(round((b / max_b) * 100.0, 1))
        _HOURLY_BUCKETS = buckets
    except Exception:
        pass
    return _HOURLY_BUCKETS, _HOURLY_MAX_GB


def _compute_top10_cached(live, group_by):
    global _TOP10_CACHE_TS, _TOP10_CACHE_GRP, _TOP10_CACHE_DATA
    now = time.time()
    if _TOP10_CACHE_DATA is not None and _TOP10_CACHE_GRP == group_by and (now - _TOP10_CACHE_TS) < 30.0:
        return _TOP10_CACHE_DATA

    hidden = get_hidden_hashes(live) if live else set()
    vault_tags = set(get_vault_settings().get('tags') or [])
    buckets = {}

    for h, v in (live or {}).items():
        if h.lower() in hidden:
            continue
        up = int(v.get('uploaded') or 0)
        if up <= 0:
            continue

        if group_by == 'trackers':
            tr = str(v.get('tracker') or '').strip()
            key = urllib.parse.urlparse(tr).netloc.lower().split(':')[0] if tr else 'DHT / Без трекера'
        elif group_by == 'tags':
            t_list = [tg.strip() for tg in str(v.get('tags') or '').split(',') if tg.strip() and tg.strip().lower() not in vault_tags]
            key = t_list[0] if t_list else 'Без тега'
        else:
            key = str(v.get('name') or h)
        buckets[key] = buckets.get(key, 0) + up

    total_b = sum(buckets.values())
    sorted_b = sorted(buckets.items(), key=lambda x: x[1], reverse=True)
    top10 = sorted_b[:10]
    rest_b = sum(x[1] for x in sorted_b[10:])
    max_val = top10[0][1] if top10 else 1.0

    try:
        rm_c = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}')
    except Exception:
        rm_c = {}
    is_log = (rm_c.get('scale_top') == 'log10')
    max_log = math.log10(1.0 + max_val) if max_val > 0 else 1.0

    res = {'top_total_gb': round(total_b / (1024 ** 3), 1)}
    for i in range(1, 11):
        if i - 1 < len(top10):
            nm, val = top10[i - 1]
            clean_nm = str(nm).replace('\r', ' ').replace('\n', ' ').replace('=', '-').replace('"', "'").strip()[:34]
            res[f'top{i}_name'] = clean_nm or '-'
            res[f'top{i}_gb'] = round(val / (1024 ** 3), 1)
            res[f'top{i}_pct'] = round((val / total_b) * 100.0, 1) if total_b > 0 else 0.0
            norm = (math.log10(1.0 + val) / max_log * 100.0) if is_log else ((val / max_val) * 100.0)
            res[f'top{i}_norm'] = round(min(100.0, max(2.0, norm)), 1)
        else:
            res[f'top{i}_name'] = '-'
            res[f'top{i}_gb'] = 0.0
            res[f'top{i}_pct'] = 0.0
            res[f'top{i}_norm'] = 0.0

    res['other_gb'] = round(rest_b / (1024 ** 3), 1)
    res['other_pct'] = round((rest_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
    other_norm = (math.log10(1.0 + rest_b) / max_log * 100.0) if is_log else ((rest_b / max_val) * 100.0)
    res['other_norm'] = round(min(100.0, max(2.0, other_norm)), 1) if rest_b > 0 else 0.0

    _TOP10_CACHE_TS = now
    _TOP10_CACHE_GRP = group_by
    _TOP10_CACHE_DATA = res
    return res


def update_desktop_snapshot(live, tr, tel, tuner_st, profiles_map, qb_up, port, top_group_by=None):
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

    grp = top_group_by if top_group_by in ('torrents', 'trackers', 'tags') else _SNAPSHOT.get('top_group_by', 'torrents')
    h_buckets, h_max_gb = _refresh_24h_buckets_if_due()
    top_data = _compute_top10_cached(live, grp)

    up_mib = round(up_bps / (1024 * 1024), 2)
    dl_mib = round(dl_bps / (1024 * 1024), 2)

    snap = {
        'qb_status': qb_st, 'qb_port': int(port or 0),
        'up_mib': up_mib, 'dl_mib': dl_mib,
        'up_mbs': round(up_bps / 1_000_000.0, 2), 'dl_mbs': round(dl_bps / 1_000_000.0, 2),
        'up_mbps': round((up_bps * 8) / 1_000_000.0, 1), 'dl_mbps': round((dl_bps * 8) / 1_000_000.0, 1),
        'channel_cap_mbps': cap_mbps, 'channel_cap_mbs': cap_mbs,
        'channel_pct': round(float((tel or {}).get('channel_pct') or 0.0), 1),
        'disk_path': str(disk.get('path') or '-').replace('=', '-'),
        'disk_free_gb': free_gb, 'disk_total_gb': tot_gb, 'disk_free_pct': free_pct, 'disk_used_pct': used_pct,
        'tuner_mode': t_mode, 'tuner_mode_name': t_name.replace('=', '-'), 'tuner_slots': t_slots,
        'alert_level': al_lvl, 'alert_text': al_txt.replace('=', '-'),
        'h_max_gb': h_max_gb, 'top_group_by': grp,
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
    return "\n".join(lines) + "\n"
