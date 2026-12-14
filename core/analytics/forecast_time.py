# core/analytics/forecast_time.py
import time
import datetime
from utils.config import cfg
from utils.helpers import parse_speed
from core.ops.disk_monitor import get_monitored_disk_info


def _calc_target_countdown(now_ts, target_ts):
    diff = max(0, int(target_ts - now_ts))
    days = diff // 86400
    hours = (diff % 86400) // 3600
    mins = (diff % 3600) // 60
    parts = []
    if days > 0:
        parts.append(f"{days} д")
    if hours > 0 or days > 0:
        parts.append(f"{hours} ч")
    parts.append(f"{mins} мин")
    return "Через " + " ".join(parts), diff


def calculate_target_time_forecast(db, target_ts, target_type, target_hash, speed_str, summaries, live_dict):
    now_ts = time.time()
    if target_ts <= now_ts + 60:
        return {'success': False, 'error': 'Целевое время должно быть хотя бы на 1 минуту в будущем'}

    is_seedbox = (target_type == 'all' or not target_hash)
    t_hash_lower = (target_hash or '').lower()

    if is_seedbox:
        cur_up = sum(s.get('uploaded', 0) for s in summaries)
        total_sz = sum(s.get('size', 0) for s in summaries)
        name = "🌐 Весь сидбокс (суммарно)"
    else:
        t_item = next((s for s in summaries if (str(s.get('hash_id') or s.get('hash') or '').lower() == t_hash_lower)), None)
        if not t_item:
            return {'success': False, 'error': 'Выбранная раздача не найдена'}
        cur_up = int(t_item.get('uploaded', 0) or 0)
        total_sz = int(t_item.get('size', 0) or 0)
        name = str(t_item.get('name') or target_hash)

    is_manual = bool(speed_str and speed_str.strip().lower() not in ('авто', 'auto', ''))
    manual_speed = parse_speed(speed_str) if is_manual else 0
    if is_manual and manual_speed <= 0:
        return {'success': False, 'error': 'Ручная скорость должна быть больше 0'}

    raw_w1 = max(0, cfg.getint('Weight_W1', 70))
    raw_w2 = max(0, cfg.getint('Weight_W2', 30))
    raw_w3 = max(0, cfg.getint('Weight_W3', 0))
    total_w = raw_w1 + raw_w2 + raw_w3
    if not is_manual and total_w <= 0:
        return {'success': False, 'error': 'Веса расчёта равны 0. Задайте их в ⚙️ Настройки.'}

    nw1 = raw_w1 / total_w if total_w > 0 else 0.0
    nw2 = raw_w2 / total_w if total_w > 0 else 0.0
    nw3 = raw_w3 / total_w if total_w > 0 else 0.0

    req_days = 21 if raw_w3 > 0 else (14 if raw_w2 > 0 else 7)
    cnt, min_ts = db.get_snapshot_range_info()
    days_available = (now_ts - min_ts) / 86400.0 if (cnt and min_ts) else 0.0
    if not is_manual and (cnt < 2 or days_available < (req_days - 0.15)):
        return {
            'success': False, 'need_manual': True,
            'days_available': round(days_available, 1), 'req_days': req_days,
            'error': f"Недостаточно данных (накоплено {days_available:.1f} из {req_days} дн.). Укажите скорость вручную."
        }

    # Просчитываем 24 часовых слота
    hourly_basis = []
    for h_idx in range(24):
        slot_start = now_ts + (h_idx * 3600)
        slot_end = slot_start + 3600
        if is_manual:
            hourly_basis.append(manual_speed * 3600.0)
        else:
            d1 = db.get_hist_delta(slot_start - (168 * 3600), slot_end - (168 * 3600), is_seedbox, t_hash_lower) if nw1 > 0 else 0
            d2 = db.get_hist_delta(slot_start - (336 * 3600), slot_end - (336 * 3600), is_seedbox, t_hash_lower) if nw2 > 0 else 0
            d3 = db.get_hist_delta(slot_start - (504 * 3600), slot_end - (504 * 3600), is_seedbox, t_hash_lower) if nw3 > 0 else 0
            hourly_basis.append(max(0.0, (nw1 * d1) + (nw2 * d2) + (nw3 * d3)))

    # Интегрируем по часам и 5-минуткам (по epoch, без DST-ловушек)
    total_forecast_bytes = 0.0
    cur_sim = now_ts
    slot_cursor = 0

    while cur_sim < target_ts:
        next_hour = float(((int(cur_sim) // 3600) + 1) * 3600)
        seg_end = min(target_ts, next_hour)
        seg_sec = max(0.0, seg_end - cur_sim)
        hour_vol = hourly_basis[slot_cursor % 24]
        total_forecast_bytes += (seg_sec / 3600.0) * hour_vol
        cur_sim = seg_end
        if cur_sim >= next_hour:
            slot_cursor += 1

    total_forecast_bytes = int(round(total_forecast_bytes))
    target_dt_str = datetime.datetime.fromtimestamp(target_ts).strftime('%d.%m.%Y в %H:%M')
    countdown_str, diff_sec = _calc_target_countdown(now_ts, target_ts)

    disk = get_monitored_disk_info(live_dict)
    free_b = int(disk.get('free_bytes') or 0)
    queue_left = sum(int(v.get('amount_left', 0) or 0) for v in (live_dict or {}).values() if int(v.get('amount_left', 0) or 0) > 0)
    post_queue_free = max(0, free_b - queue_left)

    final_up = cur_up + total_forecast_bytes
    ratio_cur = round(cur_up / total_sz, 2) if total_sz > 0 else 0.0
    ratio_after = round(final_up / total_sz, 2) if total_sz > 0 else 0.0

    return {
        'success': True,
        'name': name,
        'is_seedbox': is_seedbox,
        'target_ts': int(target_ts),
        'target_dt_str': target_dt_str,
        'countdown_str': countdown_str,
        'diff_sec': diff_sec,
        'current_up_bytes': cur_up,
        'forecast_bytes': total_forecast_bytes,
        'final_up_bytes': final_up,
        'ratio_current': ratio_cur,
        'ratio_after': ratio_after,
        'disk_path': disk.get('path', '—'),
        'disk_free_bytes': free_b,
        'queue_left_bytes': queue_left,
        'post_queue_free_bytes': post_queue_free
    }
