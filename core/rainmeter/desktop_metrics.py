# core/rainmeter/desktop_metrics.py
import json
import math
import time
import datetime
import threading
import urllib.parse
from utils.config import cfg
from core.auth.private_vault import get_hidden_hashes, get_vault_settings
from core.analytics.scheduler import MIN_DELTA_SEC

_CACHE_LOCK = threading.RLock()
_HOURLY_CACHE_TS = 0.0
_HOURLY_CACHE_KEY = ''
_HOURLY_BUCKETS = [0.0] * 24
_HOURLY_MAX_GB = 0.0
_TOP10_CACHE_TS = 0.0
_TOP10_CACHE_KEY = ''
_TOP10_CACHE_DATA = None


def invalidate_metrics_cache():
    global _HOURLY_CACHE_TS, _HOURLY_CACHE_KEY, _TOP10_CACHE_TS, _TOP10_CACHE_KEY, _TOP10_CACHE_DATA
    with _CACHE_LOCK:
        _HOURLY_CACHE_TS = 0.0
        _HOURLY_CACHE_KEY = ''
        _TOP10_CACHE_TS = 0.0
        _TOP10_CACHE_KEY = ''
        _TOP10_CACHE_DATA = None


def refresh_24h_buckets_if_due(scale_24h=None):
    global _HOURLY_CACHE_TS, _HOURLY_CACHE_KEY, _HOURLY_BUCKETS, _HOURLY_MAX_GB
    now = time.time()
    if scale_24h is None:
        try:
            scale_24h = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('scale_24h', 'lin')
        except Exception:
            scale_24h = 'lin'
    sc = 'log10' if scale_24h == 'log10' else 'lin'
    with _CACHE_LOCK:
        if _HOURLY_CACHE_KEY == sc and (now - _HOURLY_CACHE_TS) < 30.0:
            return list(_HOURLY_BUCKETS), _HOURLY_MAX_GB
    try:
        from core.analytics.summary_tracker import summary_tracker
        cur_hour_dt = datetime.datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0)
        start_ts = cur_hour_dt.timestamp() - (23 * 3600.0)
        rows = summary_tracker.db.get_snapshots_since(start_ts - 3600)
        raw_bytes = [0.0] * 24
        prev = None
        for r in rows:
            if prev is not None:
                t1, t2 = float(prev['timestamp']), float(r['timestamp'])
                dt = t2 - t1
                d = max(0, int(r['total_uploaded']) - int(prev['total_uploaded']))
                if dt >= MIN_DELTA_SEC and d > 0:
                    cur_t = start_ts + math.floor((t1 - start_ts) / 3600.0) * 3600.0
                    while cur_t < t2:
                        b_end = cur_t + 3600.0
                        ov = min(t2, b_end) - max(t1, cur_t)
                        idx = int(round((cur_t - start_ts) / 3600.0))
                        if ov > 0 and 0 <= idx < 24:
                            raw_bytes[idx] += d * (ov / dt)
                        cur_t = b_end
            prev = r
        max_b = max(raw_bytes) if raw_bytes else 0.0
        h_max_gb = round(max_b / (1024 ** 3), 2)
        is_log = (sc == 'log10')
        max_log = math.log10(1.0 + max_b) if max_b > 0 else 1.0

        buckets = []
        for b in raw_bytes:
            if max_b <= 0:
                buckets.append(0.0)
            elif is_log:
                buckets.append(round((math.log10(1.0 + max(0.0, b)) / max_log) * 100.0, 1))
            else:
                buckets.append(round((b / max_b) * 100.0, 1))
        with _CACHE_LOCK:
            _HOURLY_BUCKETS = buckets
            _HOURLY_MAX_GB = h_max_gb
            _HOURLY_CACHE_TS = now
            _HOURLY_CACHE_KEY = sc
            return list(_HOURLY_BUCKETS), _HOURLY_MAX_GB
    except Exception:
        with _CACHE_LOCK:
            return list(_HOURLY_BUCKETS), _HOURLY_MAX_GB


def compute_top10_cached(live, group_by, period, scale_top=None):
    global _TOP10_CACHE_TS, _TOP10_CACHE_KEY, _TOP10_CACHE_DATA
    now = time.time()
    if scale_top is None:
        try:
            scale_top = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('scale_top', 'lin')
        except Exception:
            scale_top = 'lin'
    sc_top = 'log10' if scale_top == 'log10' else 'lin'
    cache_key = f"{group_by}_{period}_{sc_top}"
    with _CACHE_LOCK:
        if _TOP10_CACHE_DATA is not None and _TOP10_CACHE_KEY == cache_key and (now - _TOP10_CACHE_TS) < 30.0:
            return dict(_TOP10_CACHE_DATA)

    hidden = get_hidden_hashes(live) if live else set()
    vault_tags = {str(t).strip().lower() for t in (get_vault_settings().get('tags') or []) if str(t).strip()}

    deltas_map = None
    if period in ('1d', '7d', '30d'):
        try:
            from core.analytics.summary_tracker import summary_tracker
            days = {'1d': 1, '7d': 7, '30d': 30}.get(period, 1)
            deltas_map = summary_tracker.db.get_torrents_positive_deltas(now - (days * 86400))
        except Exception:
            deltas_map = None

    buckets = {}
    for raw_h, v in (live or {}).items():
        hl = raw_h.lower()
        if hl in hidden:
            continue
        up = int(deltas_map.get(hl, 0) or 0) if deltas_map is not None else int(v.get('uploaded') or 0)
        if up <= 0:
            continue

        if group_by == 'trackers':
            tr = str(v.get('tracker') or '').strip()
            key = urllib.parse.urlparse(tr).netloc.lower().split(':')[0] if tr else 'DHT / Без трекера'
        elif group_by == 'tags':
            t_list = [tg.strip() for tg in str(v.get('tags') or '').split(',') if tg.strip() and tg.strip().lower() not in vault_tags]
            key = t_list[0] if t_list else 'Без тега'
        else:
            key = str(v.get('name') or hl)
        buckets[key] = buckets.get(key, 0) + up

    total_b = sum(buckets.values())
    sorted_b = sorted(buckets.items(), key=lambda x: x[1], reverse=True)
    top10 = sorted_b[:10]
    rest_b = sum(x[1] for x in sorted_b[10:])
    max_val = top10[0][1] if top10 else 1.0
    is_log = (sc_top == 'log10')
    max_log = math.log10(1.0 + max_val) if max_val > 0 else 1.0

    res = {'top_total_gb': round(total_b / (1024 ** 3), 1), 'top_period': period}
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

    if live:
        with _CACHE_LOCK:
            _TOP10_CACHE_TS = now
            _TOP10_CACHE_KEY = cache_key
            _TOP10_CACHE_DATA = res
    return dict(res)
