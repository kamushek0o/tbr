# core/analytics/summary_tracker.py
import os
import time
import csv
import datetime
from utils.config import cfg
from utils.helpers import LOG_FOLDER, format_file_size, sanitize_csv_cell, write_error_log
from core.qb.qb_api import detect_qbittorrent_port, get_live_torrent_info
from core.analytics.history_db import HistoryDB, AUTO_FOLDER, MANUAL_FOLDER
from core.analytics.forecaster import fmt_ratio_h, fmt_speed, calculate_smart_forecast, export_forecast_csv
from core.analytics.scheduler import SnapshotScheduler, MIN_DELTA_SEC
from core.analytics.widget_service import build_detailed_speed_series, build_hourly_aggregated_speed_series, compute_top_n_torrents
from core.ops.app_state_db import app_state_db


def _fmt_val(val, for_csv=False):
    """Форматирует число. Если for_csv=True, заменяет точку на запятую для RU Excel."""
    if not for_csv:
        return val  # Для API возвращаем как есть (число или оригинальную строку)
    
    if isinstance(val, (int, float)):
        if isinstance(val, float):
            s = f"{val:.3f}".rstrip('0').rstrip('.')
            return s.replace('.', ',')
        return str(val)
    if isinstance(val, str):
        return val.replace('.', ',')
    return val


class SummaryTracker:
    def __init__(self, log_folder=LOG_FOLDER):
        self.log_folder = log_folder
        self.auto_folder = AUTO_FOLDER
        self.manual_folder = MANUAL_FOLDER
        self.db = HistoryDB(auto_folder=self.auto_folder)
        self._get_summaries_fn = None
        self.scheduler = SnapshotScheduler(
            db=self.db,
            on_record_fn=self.record_snapshot
        )

    def record_snapshot(self, summaries, min_delta_sec=MIN_DELTA_SEC):
        return self.db.record_snapshot(summaries, min_delta_sec=min_delta_sec)

    def notify_interval_changed(self):
        self.scheduler.notify_interval_changed()

    def flush_on_exit(self):
        if self._get_summaries_fn:
            self.scheduler.flush_on_exit(self._get_summaries_fn)

    def get_stats(self, summaries):
        now_ts = time.time()
        
        # 1. Получаем живые данные один раз для всех
        try:
            ip, port = detect_qbittorrent_port(cfg.config)
            live = get_live_torrent_info(ip, port) if port else {}
            live_lower = {k.lower(): v for k, v in live.items()}
        except Exception:
            live_lower = {}

        from core.ops.torrent_targets import list_targets, compute_target_progress
        from core.analytics.health_score import compute_health_metrics
        targets = list_targets()

        total_uploaded = sum(s.get('uploaded', 0) for s in summaries)
        total_size = sum(s.get('size', 0) for s in summaries)
        max_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
        max_physical_bps = ((max_mbps * 1_000_000) / 8.0) * 1.05

        h1_map, h24_map, last_ts, last_torrents, earliest_24h = self.db.get_torrents_window_flows(now_ts, max_physical_bps)
        dt_tail = max(1.0, now_ts - last_ts) if last_ts is not None else 0.0
        max_act_global = max((s.get('active_seconds', 1) for s in summaries), default=1)

        enhanced_items = []
        global_hour_volume = 0
        global_day_volume = 0

        for s in summaries:
            item = dict(s)
            h_id = (s.get('hash_id') or s.get('hash') or '').lower()
            lv = live_lower.get(h_id)

            # Синхронизируем с живыми данными, если они есть
            if lv:
                sz = int(lv.get('total_size') or item.get('size') or 0)
                up = int(lv['uploaded']) if lv.get('uploaded') is not None else int(item.get('uploaded', 0))
                act = int(lv.get('time_active') or lv.get('seeding_time') or item.get('active_seconds') or 0)
                item.update({
                    'size': sz, 
                    'uploaded': up, 
                    'active_seconds': act,
                    'upspeed': int(lv.get('upspeed', 0) or 0),
                    'dlspeed': int(lv.get('dlspeed', 0) or 0),
                    'progress': float(lv.get('progress', 0.0) or 0.0),
                    'num_complete': lv.get('num_complete') if lv.get('num_complete') is not None else -1,
                    'num_incomplete': lv.get('num_incomplete') if lv.get('num_incomplete') is not None else -1,
                    'category': str(lv.get('category', '')),
                    'tracker': str(lv.get('tracker', ''))
                })
                if lv.get('name'): 
                    item['name'] = str(lv['name'])
            else:
                sz = int(item.get('size', 0))
                up = int(item.get('uploaded', 0))
                act = int(item.get('active_seconds', 0))
                item.update({
                    'upspeed': 0, 'dlspeed': 0, 'progress': 0.0,
                    'num_complete': -1, 'num_incomplete': -1
                })

            item['ratio'] = float(round(up / sz, 2)) if sz > 0 else 0.0
            avg_all = float(up / act) if act > 0 else 0.0
            item['speed_all_time'], item['speed_all_time_fmt'] = avg_all, fmt_speed(avg_all)

            # Расчет скоростей по снимкам
            tail_1h = tail_24h = 0
            if last_ts is not None and h_id in last_torrents:
                td = max(0, up - last_torrents[h_id])
                if td > 0 and (td / dt_tail) <= max_physical_bps:
                    if dt_tail <= 14400.0:
                        tail_1h = td if dt_tail <= 3600.0 else int(round(td * (3600.0 / dt_tail)))
                    if dt_tail <= 86400.0:
                        tail_24h = td
            
            vol_1h = int(h1_map.get(h_id, 0) + tail_1h)
            vol_24h = int(max(vol_1h, h24_map.get(h_id, 0) + tail_24h))
            global_hour_volume += vol_1h
            global_day_volume += vol_24h

            sp_1h, sp_24h = float(vol_1h / 3600.0), float(vol_24h / 86400.0)
            item.update({
                'speed_1h': sp_1h, 'speed_1h_fmt': fmt_speed(sp_1h),
                'speed_24h': sp_24h, 'speed_24h_fmt': fmt_speed(sp_24h),
                'vol_hour': vol_1h, 'vol_hour_fmt': f"{vol_1h / (1024 * 1024):.2f} МБ/ч",
                'vol_day': vol_24h, 'vol_day_fmt': f"{vol_24h / (1024 * 1024):.2f} МБ/день"
            })

            r_h_all = float(avg_all * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_all'], item['ratio_h_all_fmt'] = r_h_all, fmt_ratio_h(r_h_all)
            item['ratio_h_hour'] = float(sp_1h * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_hour_fmt'] = fmt_ratio_h(item['ratio_h_hour'])
            item['ratio_h_day'] = float(sp_24h * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_day_fmt'] = fmt_ratio_h(item['ratio_h_day'])

            # Обогащаем Health Score и Целями
            hm = compute_health_metrics(lv)
            item.update(hm)
            item['target'] = compute_target_progress(targets.get(h_id), up, item['ratio'])

            enhanced_items.append(item)

        if last_ts is None:
            global_hour_note = "ожидание замера"
        elif earliest_24h is not None and (now_ts - earliest_24h) < 3600:
            global_hour_note = f"факт за {max(1, int((now_ts - earliest_24h) // 60))} мин"
        else:
            global_hour_note = "факт за последние 60 мин"

        global_hour_speed_bps = global_hour_volume / 3600.0 if global_hour_volume > 0 else 0.0
        global_day_speed_bps = global_day_volume / 86400.0 if global_day_volume > 0 else 0.0

        return {
            'total_torrents': len(summaries), 'total_size': total_size,
            'total_size_fmt': format_file_size(total_size), 'total_uploaded': total_uploaded,
            'total_uploaded_fmt': format_file_size(total_uploaded), 'global_hour_volume': global_hour_volume,
            'global_hour_volume_fmt': f"{format_file_size(global_hour_volume)} / час",
            'global_hour_speed_fmt': fmt_speed(global_hour_speed_bps), 'global_hour_note': global_hour_note,
            'global_day_volume': global_day_volume, 'global_day_volume_fmt': f"{format_file_size(global_day_volume)} / день",
            'global_day_speed_fmt': fmt_speed(global_day_speed_bps),
            'global_ratio_h_all_fmt': fmt_ratio_h((total_uploaded / max(1, max_act_global) * 3600.0 / total_size) if total_size > 0 else 0.0),
            'global_ratio_h_day_fmt': fmt_ratio_h((global_day_volume / 24.0 / total_size) if total_size > 0 else 0.0),
            'global_ratio_h_hour_fmt': fmt_ratio_h((global_hour_volume / total_size) if total_size > 0 else 0.0),
            'items': enhanced_items
        }

    def get_charts_data(self, summaries, hours=24, top_n=5, top_period='1d', live=None, hidden_hashes=None):
        now_ts = time.time()
        win_hours = hours if hours in (6, 12, 24, 72, 168) else 24
        top_limit = max(1, min(25, int(top_n or 5)))
        per = top_period if top_period in ('1d', '7d', '30d', 'all') else '1d'
        hidden = {h.lower() for h in (hidden_hashes or set())}
        if hidden:
            summaries = [s for s in summaries if (s.get('hash_id') or s.get('hash') or '').lower() not in hidden]

        rows = self.db.get_snapshots_since(now_ts - (14 * 86400))
        daily_map, prev_row = {}, None
        for r in rows:
            if prev_row is not None:
                t1, t2 = prev_row['timestamp'], r['timestamp']
                dt_sec = t2 - t1
                delta = max(0, r['total_uploaded'] - prev_row['total_uploaded'])
                if dt_sec >= MIN_DELTA_SEC and delta > 0:
                    cur_ts = datetime.datetime.fromtimestamp(t1).replace(minute=0, second=0, microsecond=0).timestamp()
                    while cur_ts < t2:
                        b_end = cur_ts + 3600.0
                        overlap = min(t2, b_end) - max(t1, cur_ts)
                        if overlap > 0:
                            dk = datetime.datetime.fromtimestamp(cur_ts).strftime('%Y-%m-%d')
                            daily_map[dk] = daily_map.get(dk, 0.0) + delta * (overlap / dt_sec)
                        cur_ts = b_end
            prev_row = r

        sorted_days = sorted(daily_map.keys())[-14:]
        speed_series = build_detailed_speed_series(self.db, hours=win_hours) if win_hours <= 24 else build_hourly_aggregated_speed_series(self.db, hours=win_hours)

        if live is None:
            ip, port = detect_qbittorrent_port(cfg.config)
            live = get_live_torrent_info(ip, port) if port else {}
        if hidden:
            live = {k: v for k, v in live.items() if k.lower() not in hidden}
        top_items, others = compute_top_n_torrents(self.db, summaries, live=live, top_n=top_limit, period=per, with_others=True)

        return {
            'daily': {'labels': [f"{d[8:10]}.{d[5:7]}" for d in sorted_days], 'values': [round(daily_map[d] / (1024 ** 3), 3) for d in sorted_days]},
            'hourly': {'hours': win_hours, 'labels': [p['label'] for p in speed_series], 'values': [p['speed_mbs'] for p in speed_series], 'meta': speed_series},
            'detailed': speed_series,
            'top5': {'n': top_limit, 'period': per, 'labels': [x['short_name'] for x in top_items], 'full_labels': [x['full_name'] for x in top_items], 'values': [x['gb'] for x in top_items], 'others': others}
        }

    def get_torrent_chart_series(self, t_hash, period='24h'):
        hours = {'24h': 24, '7d': 168, '30d': 720}.get(period, 24)
        since_ts = time.time() - (hours * 3600)
        hashes = app_state_db.get_lineage_hashes(t_hash)
        if not hashes:
            return []

        merges_by_target = {}
        for m in app_state_db.get_merges_for_targets(hashes):
            merges_by_target.setdefault(m['target_hash'], []).append(m)

        placeholders = ",".join("?" for _ in hashes)
        with self.db._lock:
            try:
                with self.db._get_connection() as conn:
                    rows = conn.execute(f"""
                        SELECT ts.hash_id, s.timestamp, s.datetime, ts.uploaded
                        FROM snapshots s
                        JOIN torrent_snapshots ts ON s.id = ts.snapshot_id
                        WHERE COALESCE(s.ignore_in_stats, 0) = 0 AND ts.hash_id IN ({placeholders}) AND s.timestamp >= ?
                        ORDER BY ts.hash_id ASC, s.timestamp ASC
                    """, (*hashes, since_ts)).fetchall()
            except Exception:
                rows = []

        max_bps = (max(10, cfg.getint('Max_Channel_Mbps', 1000)) * 1024 * 1024) / 8.0
        buckets, consumed_merges, by_hash = {}, set(), {}
        for r in rows:
            by_hash.setdefault(r['hash_id'], []).append(r)

        for hl, h_rows in by_hash.items():
            t_merges = merges_by_target.get(hl, [])
            prev = None
            for r in h_rows:
                if prev is not None:
                    t1, t2 = float(prev['timestamp']), float(r['timestamp'])
                    dt = t2 - t1
                    if dt >= MIN_DELTA_SEC:
                        delta = max(0, int(r['uploaded']) - int(prev['uploaded']))
                        is_merge = False
                        for m in t_merges:
                            if m['id'] not in consumed_merges and (t1 - 5.0) <= float(m['created_at']) <= (t2 + 5.0):
                                injected = max(0, int(m['final_uploaded']) - int(m['target_uploaded']))
                                delta = max(0, delta - injected)
                                is_merge = True
                                consumed_merges.add(m['id'])

                        bps = delta / dt
                        if bps > max_bps:
                            delta, bps = 0, 0.0

                        b_key = int(round(t2 / 60.0) * 60)
                        b = buckets.setdefault(b_key, {'delta': 0, 'bps': 0.0, 'dt_str': str(r['datetime'] or ''), 'is_merge': False})
                        b['delta'] += delta
                        b['bps'] += bps
                        if is_merge:
                            b['is_merge'] = True
                prev = r

        points = []
        for b_key in sorted(buckets.keys()):
            b = buckets[b_key]
            dt_raw = b['dt_str']
            lbl = dt_raw[11:16] if hours <= 24 else dt_raw[5:16]
            points.append({
                'label': lbl,
                'speed_mbs': round(b['bps'] / (1024 * 1024), 3),
                'delta_fmt': format_file_size(b['delta']),
                'is_merge': b['is_merge']
            })
        return points

    def calculate_smart_forecast(self, target_type, target_hash, target_str, speed_str, summaries):
        return calculate_smart_forecast(self.db, target_type, target_hash, target_str, speed_str, summaries)

    def export_forecast_csv(self, forecast_data):
        return export_forecast_csv(self.manual_folder, forecast_data)

    def prepare_csv_rows(self, items):
        now_ts = time.time()
        ip, port = detect_qbittorrent_port(cfg.config)
        live = get_live_torrent_info(ip, port) if port else {}
        live_lower = {k.lower(): v for k, v in live.items()}

        header = [
            'Имя', 'Хэш', 'Размер (байт)', 'Размер (ГБ)', 'Отдано (байт)', 'Отдано (ГБ)', 'Ratio',
            'Ср. скорость (всё время)', 'Скорость за 1ч', 'Скорость за 24ч', 'МБ/ч', 'МБ/день',
            'Ratio/ч (всего)', 'Ratio/ч (1ч)', 'Ratio/ч (24ч)', 'Дата создания',
            'Сидов', 'Пиров', 'Категория', 'Трекер', 'Активность', 'Простой (дней)'
        ]
        rows = []
        for s in items:
            sz = int(s.get('size', 0))
            up = int(s.get('uploaded', 0))
            # Для CSV берем ratio из объекта или пересчитываем
            rt = float(s.get('ratio', 0.0))
            h_id = (s.get('hash_id') or s.get('hash') or '').lower()
            lv = live_lower.get(h_id, {})

            last_act_ts = lv.get('last_activity', 0)
            last_act_str = "Нет данных"
            idle_days = 0
            if last_act_ts > 0:
                last_act_str = datetime.datetime.fromtimestamp(last_act_ts).strftime('%d.%m.%Y %H:%M')
                idle_days = round((now_ts - last_act_ts) / 86400.0, 1)

            rows.append([
                sanitize_csv_cell(s.get('name', '')),
                sanitize_csv_cell(h_id),
                sz,
                _fmt_val(round(sz / (1024 ** 3), 3), for_csv=True),
                up,
                _fmt_val(round(up / (1024 ** 3), 3), for_csv=True),
                _fmt_val(round(rt, 3), for_csv=True),
                sanitize_csv_cell(_fmt_val(s.get('speed_all_time_fmt', '0 B/s'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('speed_1h_fmt', '0 B/s'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('speed_24h_fmt', '0 B/s'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('vol_hour_fmt', '0.00 МБ/ч'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('vol_day_fmt', '0.00 МБ/день'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('ratio_h_all_fmt', '0.000 /ч'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('ratio_h_hour_fmt', '0.000 /ч'), for_csv=True)),
                sanitize_csv_cell(_fmt_val(s.get('ratio_h_day_fmt', '0.000 /ч'), for_csv=True)),
                sanitize_csv_cell(s.get('created', '')),
                lv.get('num_complete', 0),
                lv.get('num_incomplete', 0),
                sanitize_csv_cell(lv.get('category', '')),
                sanitize_csv_cell(lv.get('tracker', '')),
                last_act_str,
                _fmt_val(idle_days, for_csv=True)
            ])
        return header, rows

    def save_manual_csv(self, items):
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        filepath = os.path.join(self.manual_folder, f"summary_manual_{ts}.csv")
        try:
            header, rows = self.prepare_csv_rows(items)
            with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
                f.write(f"# === РУЧНАЯ ВЫГРУЗКА СВОДКИ ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}) ===\n# Раздач: {len(items)}\n")
                w = csv.writer(f, delimiter=';')
                w.writerow(header)
                w.writerows(rows)
        except Exception as e:
            write_error_log("Ошибка ручного сохранения CSV", e)
        return filepath

    def get_torrent_hourly_history(self, t_hash, limit_hours=36):
        rows = self.db.get_torrent_history_rows(t_hash, limit_hours=limit_hours)
        rows.reverse()
        result, prev_snap = [], None
        for snap in rows:
            up, ts = snap.get('uploaded'), float(snap.get('timestamp', 0) or 0)
            if up is not None:
                if prev_snap is not None:
                    dt_sec = max(1.0, ts - float(prev_snap.get('timestamp', ts) or ts))
                    delta = max(0, up - prev_snap.get('uploaded', up))
                    bps, interval_min = delta / dt_sec, int(round(dt_sec / 60.0))
                else:
                    delta, bps, interval_min = 0, 0.0, 0
                result.append({'datetime': snap.get('datetime', ''), 'timestamp': int(ts), 'interval_min': interval_min, 'uploaded': up, 'uploaded_fmt': format_file_size(up), 'delta_bytes': delta, 'delta_mb': f"{delta / (1024*1024):.2f} МБ", 'speed_fmt': fmt_speed(bps)})
                prev_snap = snap
        result.reverse()
        return result

    def start_auto_export(self, get_summaries_fn):
        self._get_summaries_fn = get_summaries_fn
        self.scheduler.start(get_summaries_fn)


summary_tracker = SummaryTracker()
