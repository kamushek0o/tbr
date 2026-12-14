# core/analytics/history_queries.py
from utils.helpers import write_error_log


def query_snapshot_range_info(db):
    with db._lock:
        with db._get_connection() as conn:
            return conn.execute("SELECT COUNT(*), MIN(timestamp) FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0").fetchone()


def query_hist_delta(db, t_start, t_end, is_seedbox, t_hash_lower=''):
    with db._lock:
        with db._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, timestamp, total_uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp BETWEEN ? AND ? ORDER BY ABS(timestamp - ?) ASC LIMIT 1", (t_start - 14400, t_start + 14400, t_start))
            r1 = cur.fetchone()
            cur.execute("SELECT id, timestamp, total_uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp BETWEEN ? AND ? ORDER BY ABS(timestamp - ?) ASC LIMIT 1", (t_end - 14400, t_end + 14400, t_end))
            r2 = cur.fetchone()
            if not r1 or not r2 or r1['id'] == r2['id']:
                return 0
            dt = float(r2['timestamp']) - float(r1['timestamp'])
            if dt < 60:
                return 0
            if is_seedbox:
                raw_d = max(0, r2['total_uploaded'] - r1['total_uploaded'])
            else:
                u1_row = cur.execute("SELECT uploaded FROM torrent_snapshots WHERE snapshot_id = ? AND hash_id = ? LIMIT 1", (r1['id'], t_hash_lower)).fetchone()
                u2_row = cur.execute("SELECT uploaded FROM torrent_snapshots WHERE snapshot_id = ? AND hash_id = ? LIMIT 1", (r2['id'], t_hash_lower)).fetchone()
                raw_d = max(0, (u2_row['uploaded'] if u2_row else 0) - (u1_row['uploaded'] if u1_row else 0))
            span = max(60.0, float(t_end - t_start))
            return int(round(raw_d * (span / dt)))


def query_torrent_history_rows(db, t_hash, limit_hours=36):
    t_hash_lower = (t_hash or '').lower()
    with db._lock:
        try:
            with db._get_connection() as conn:
                cur = conn.cursor()
                if t_hash == 'all':
                    cur.execute("SELECT datetime, timestamp, total_uploaded AS uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 ORDER BY timestamp DESC LIMIT ?", (limit_hours,))
                else:
                    cur.execute("SELECT s.datetime, s.timestamp, ts.uploaded FROM snapshots s JOIN torrent_snapshots ts ON s.id = ts.snapshot_id WHERE COALESCE(s.ignore_in_stats, 0) = 0 AND ts.hash_id = ? ORDER BY s.timestamp DESC LIMIT ?", (t_hash_lower, limit_hours))
                return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            write_error_log("Ошибка get_torrent_history_rows из SQLite", e)
            return []


def query_torrent_window_bounds(db, t_hash, since_ts, until_ts):
    t_hash_lower = (t_hash or '').lower()
    with db._lock:
        try:
            with db._get_connection() as conn:
                rows = conn.execute("SELECT s.timestamp, ts.uploaded FROM snapshots s JOIN torrent_snapshots ts ON s.id = ts.snapshot_id WHERE COALESCE(s.ignore_in_stats, 0) = 0 AND ts.hash_id = ? AND s.timestamp BETWEEN ? AND ? ORDER BY s.timestamp ASC", (t_hash_lower, since_ts, until_ts)).fetchall()
                if not rows:
                    return None, None, 0
                return (rows[0]['timestamp'], rows[0]['uploaded']), (rows[-1]['timestamp'], rows[-1]['uploaded']), len(rows)
        except Exception:
            return None, None, 0


def query_available_snapshot_days(db, limit=90):
    with db._lock:
        try:
            with db._get_connection() as conn:
                rows = conn.execute("SELECT DISTINCT substr(datetime, 1, 10) AS day FROM snapshots WHERE length(datetime) >= 10 ORDER BY day DESC LIMIT ?", (int(limit),)).fetchall()
                return [r['day'] for r in rows if r['day']]
        except Exception:
            return []


def query_snapshots_by_day_paginated(db, start_ts, end_ts, page=1, per_page=15):
    page, per_page = max(1, int(page)), max(1, min(100, int(per_page)))
    offset = (page - 1) * per_page
    with db._lock:
        try:
            with db._get_connection() as conn:
                total = conn.execute("SELECT COUNT(*) FROM snapshots WHERE timestamp BETWEEN ? AND ?", (start_ts, end_ts)).fetchone()[0]
                rows = conn.execute("SELECT id, timestamp, datetime, total_uploaded, total_size, count, COALESCE(ignore_in_stats, 0) AS ignore_in_stats FROM snapshots WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp DESC LIMIT ? OFFSET ?", (start_ts, end_ts, per_page, offset)).fetchall()
                return {'items': [dict(r) for r in rows], 'total': total, 'page': page, 'per_page': per_page, 'total_pages': max(1, (total + per_page - 1) // per_page)}
        except Exception as e:
            write_error_log("Ошибка get_snapshots_by_day_paginated", e)
            return {'items': [], 'total': 0, 'page': 1, 'per_page': per_page, 'total_pages': 1}


def query_snapshots_by_day_all(db, start_ts, end_ts):
    with db._lock:
        try:
            with db._get_connection() as conn:
                rows = conn.execute("SELECT datetime, total_uploaded, total_size, count FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp BETWEEN ? AND ? ORDER BY timestamp ASC", (start_ts, end_ts)).fetchall()
                return [dict(r) for r in rows]
        except Exception:
            return []


def query_torrents_window_flows(db, now_ts, max_physical_bps):
    h1, h24, last_torrents = {}, {}, {}
    cutoff_1h, cutoff_24h = now_ts - 3600.0, now_ts - 86400.0
    with db._lock:
        try:
            with db._get_connection() as conn:
                cur = conn.cursor()
                last_row = cur.execute("SELECT id, timestamp FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 ORDER BY timestamp DESC LIMIT 1").fetchone()
                if not last_row:
                    return h1, h24, None, last_torrents, None
                last_id, last_ts = int(last_row['id']), float(last_row['timestamp'])
                cache = getattr(db, '_flows_cache', None)
                c_key = (last_id, int(now_ts // 15), int(max_physical_bps))
                if cache and cache[0] == c_key:
                    return cache[1]
                earl = cur.execute("SELECT MIN(timestamp) FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp >= ?", (cutoff_24h,)).fetchone()
                earliest_24h = float(earl[0]) if earl and earl[0] is not None else last_ts
                for r in cur.execute("SELECT hash_id, uploaded FROM torrent_snapshots WHERE snapshot_id = ?", (last_id,)):
                    last_torrents[r['hash_id']] = int(r['uploaded'] or 0)
                cur.execute("""
                    SELECT ts.hash_id, s.timestamp, ts.uploaded
                    FROM torrent_snapshots ts
                    JOIN snapshots s ON s.id = ts.snapshot_id
                    WHERE COALESCE(s.ignore_in_stats, 0) = 0 AND s.timestamp >= ?
                    ORDER BY ts.hash_id ASC, s.timestamp ASC
                """, (now_ts - 100800.0,))
                cur_h = prev_ts = prev_up = None
                for row in cur:
                    h, ts, up = row['hash_id'], float(row['timestamp'] or 0), int(row['uploaded'] or 0)
                    if h != cur_h:
                        cur_h, prev_ts, prev_up = h, ts, up
                        continue
                    dt, d = ts - prev_ts, up - prev_up
                    if dt > 0 and d > 0:
                        bps = d / max(1.0, dt)
                        if bps <= max_physical_bps and not (prev_up < 104857600 and d > 5368709120 and bps > 314572800):
                            if prev_ts >= cutoff_24h:
                                h24[h] = h24.get(h, 0) + d
                            elif prev_ts < cutoff_24h < ts and dt <= 14400.0:
                                h24[h] = h24.get(h, 0) + int(round(d * ((ts - cutoff_24h) / dt)))
                            if prev_ts >= cutoff_1h:
                                h1[h] = h1.get(h, 0) + d
                            elif prev_ts < cutoff_1h < ts and dt <= 7200.0:
                                h1[h] = h1.get(h, 0) + int(round(d * ((ts - cutoff_1h) / dt)))
                    prev_ts, prev_up = ts, up
                res = (h1, h24, last_ts, last_torrents, earliest_24h)
                db._flows_cache = (c_key, res)
                return res
        except Exception as e:
            write_error_log("Ошибка query_torrents_window_flows", e)
            return {}, {}, None, {}, None
