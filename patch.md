Точняк, старая сводка при провалах в снимках или отсутствии записи в узком окне 20–27 ч назад тупо делила всю отдачу за жизнь на возраст раздачи (`avg_all * 3600` и `* 86400`), а глобальный счётчик за час экстраполировал 5-минутные всплески.

Переделываем всё на честный фактический отток (сколько байт реально утекло за последние 60 мин и 24 ч):

### План
1. В `core/analytics/history_queries.py` добавляем `query_torrents_window_flows` — за один проход (с 15-секундным кэшем) собирает положительные дельты по каждой раздаче за `[now - 3600, now]` и `[now - 86400, now]` с пропорциональной нарезкой граничного часа и фильтром импортных аномалий.
2. В `core/analytics/history_db.py` прокидываем метод `get_torrents_window_flows` и сбрасываем кэш при `record_snapshot` / `set_snapshot_ignored`.
3. В `core/analytics/summary_tracker.py` переводим `get_stats` на `история + живой хвост от последнего снимка`: убираем подстановку `avg_all * 3600/86400`, а глобальные `global_hour_volume` / `global_day_volume` считаем честной суммой по раздачам.

#### `core/analytics/history_queries.py`
```python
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
```

#### `core/analytics/history_db.py`
```python
# core/analytics/history_db.py
import os
import time
import sqlite3
import datetime
import threading
from contextlib import contextmanager
from utils.helpers import LOG_FOLDER, write_log, write_error_log
from core.analytics.history_migrations import migrate_json_if_needed, migrate_old_csvs_if_needed
from core.analytics.history_queries import (
    query_snapshot_range_info, query_hist_delta, query_torrent_history_rows,
    query_torrent_window_bounds, query_available_snapshot_days,
    query_snapshots_by_day_paginated, query_snapshots_by_day_all,
    query_torrents_window_flows
)

AUTO_FOLDER = os.path.join(LOG_FOLDER, "auto_hourly")
MANUAL_FOLDER = os.path.join(LOG_FOLDER, "manual_exports")

os.makedirs(AUTO_FOLDER, exist_ok=True)
os.makedirs(MANUAL_FOLDER, exist_ok=True)


class HistoryDB:
    def __init__(self, auto_folder=AUTO_FOLDER):
        self.auto_folder = auto_folder
        self.db_file = os.path.join(self.auto_folder, "summary_history.db")
        self.old_json_file = os.path.join(self.auto_folder, "summary_history.json")
        self._lock = threading.RLock()
        self._flows_cache = None

        self._init_db()
        with self._lock:
            migrate_json_if_needed(self._get_connection, self.old_json_file)
            migrate_old_csvs_if_needed(self._get_connection, self.auto_folder)

    @contextmanager
    def _get_connection(self):
        conn = sqlite3.connect(self.db_file, timeout=30.0)
        conn.execute("PRAGMA busy_timeout = 30000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self):
        with self._lock:
            try:
                with self._get_connection() as conn:
                    conn.execute("PRAGMA journal_mode=WAL;")
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS snapshots (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            timestamp REAL NOT NULL,
                            datetime TEXT NOT NULL,
                            total_uploaded INTEGER NOT NULL,
                            total_size INTEGER NOT NULL,
                            count INTEGER NOT NULL,
                            ignore_in_stats INTEGER NOT NULL DEFAULT 0
                        );
                        CREATE TABLE IF NOT EXISTS torrent_snapshots (
                            snapshot_id INTEGER NOT NULL,
                            hash_id TEXT NOT NULL,
                            uploaded INTEGER NOT NULL,
                            FOREIGN KEY(snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
                        );
                    """)
                    cur = conn.cursor()
                    cur.execute("PRAGMA table_info(snapshots)")
                    cols = {r['name'] for r in cur.fetchall()}
                    if 'ignore_in_stats' not in cols:
                        cur.execute("ALTER TABLE snapshots ADD COLUMN ignore_in_stats INTEGER NOT NULL DEFAULT 0")

                    conn.executescript("""
                        CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON snapshots(timestamp);
                        CREATE INDEX IF NOT EXISTS idx_snapshots_ts_up ON snapshots(timestamp, id, total_uploaded);
                        CREATE INDEX IF NOT EXISTS idx_tor_snap ON torrent_snapshots(snapshot_id, hash_id);
                        CREATE INDEX IF NOT EXISTS idx_tor_hash ON torrent_snapshots(hash_id);
                        CREATE INDEX IF NOT EXISTS idx_tor_hash_snap ON torrent_snapshots(hash_id, snapshot_id, uploaded);
                    """)
            except Exception as e:
                write_error_log("Инициализация SQLite summary_history.db", e)

    def set_snapshot_ignored(self, snap_id, ignored=True):
        with self._lock:
            try:
                with self._get_connection() as conn:
                    cur = conn.execute(
                        "UPDATE snapshots SET ignore_in_stats = ? WHERE id = ?",
                        (1 if ignored else 0, int(snap_id))
                    )
                    self._flows_cache = None
                    return cur.rowcount > 0
            except Exception as e:
                write_error_log("set_snapshot_ignored", e)
                return False

    def get_last_snapshot_ts(self):
        with self._lock:
            try:
                with self._get_connection() as conn:
                    row = conn.execute("SELECT MAX(timestamp) FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0").fetchone()
                    return row[0] if row and row[0] is not None else None
            except Exception:
                return None

    def record_snapshot(self, summaries, min_delta_sec=60):
        with self._lock:
            try:
                now = time.time()
                with self._get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT MAX(timestamp) FROM snapshots")
                    row = cur.fetchone()
                    last_ts = row[0] if row and row[0] is not None else None
                    if last_ts is not None and (now - last_ts) < min_delta_sec:
                        return False

                    dt_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    tot_up = sum(s.get('uploaded', 0) for s in summaries)
                    tot_sz = sum(s.get('size', 0) for s in summaries)
                    cur.execute(
                        "INSERT INTO snapshots (timestamp, datetime, total_uploaded, total_size, count, ignore_in_stats) VALUES (?, ?, ?, ?, ?, 0)",
                        (now, dt_str, tot_up, tot_sz, len(summaries))
                    )
                    snap_id = cur.lastrowid

                    tor_rows = [
                        (snap_id, (s.get('hash_id') or s.get('hash') or '').lower(), int(s.get('uploaded', 0)))
                        for s in summaries if (s.get('hash_id') or s.get('hash'))
                    ]
                    if tor_rows:
                        cur.executemany("INSERT INTO torrent_snapshots (snapshot_id, hash_id, uploaded) VALUES (?, ?, ?)", tor_rows)
                    self._flows_cache = None
                    return True
            except Exception as e:
                write_error_log("Ошибка записи record_snapshot в SQLite", e)
                return False

    def downsample_old_snapshots(self):
        now = time.time()
        cutoff_hourly = now - (31 * 86400)
        cutoff_daily = now - (365 * 86400)

        with self._lock:
            try:
                with self._get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT id, timestamp, datetime FROM snapshots WHERE timestamp < ? ORDER BY timestamp ASC", (cutoff_hourly,))
                    rows = cur.fetchall()
                    if not rows:
                        return 0

                    buckets = {}
                    for r in rows:
                        ts = r['timestamp']
                        dt_str = r['datetime'] or datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
                        key = ('day', dt_str[:10]) if ts < cutoff_daily else ('hour', dt_str[:13])
                        buckets.setdefault(key, []).append((ts, r['id']))

                    delete_ids = []
                    for items in buckets.values():
                        if len(items) > 1:
                            items.sort(key=lambda x: x[0])
                            delete_ids.extend(item[1] for item in items[:-1])

                    if delete_ids:
                        for i in range(0, len(delete_ids), 500):
                            chunk = delete_ids[i:i + 500]
                            placeholders = ','.join('?' for _ in chunk)
                            cur.execute(f"DELETE FROM snapshots WHERE id IN ({placeholders})", chunk)
                        write_log("summary", f"Даунсэмплинг SQLite: сжато старых снимков: {len(delete_ids)}")
                    return len(delete_ids)
            except Exception as e:
                write_error_log("Ошибка downsample_old_snapshots", e)
                return 0

    def get_stats_snapshots(self, now_ts):
        latest_snap = prev_snap = snap_1h = snap_24h = None
        snap_1h_torrents, snap_24h_torrents = {}, {}

        with self._lock:
            try:
                with self._get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT id, timestamp, total_uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 ORDER BY timestamp DESC LIMIT 2")
                    last_rows = cur.fetchall()
                    if last_rows:
                        latest_snap = dict(last_rows[0])
                        if len(last_rows) > 1:
                            prev_snap = dict(last_rows[1])

                    cur.execute("SELECT id, timestamp, total_uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp BETWEEN ? AND ? ORDER BY ABS((? - timestamp) - 3600) ASC LIMIT 1", (now_ts - 7200, now_ts - 1800, now_ts))
                    r_1h = cur.fetchone()
                    if r_1h:
                        snap_1h = dict(r_1h)
                        cur.execute("SELECT hash_id, uploaded FROM torrent_snapshots WHERE snapshot_id = ?", (snap_1h['id'],))
                        snap_1h_torrents = {row['hash_id']: row['uploaded'] for row in cur.fetchall()}

                    cur.execute("SELECT id, timestamp, total_uploaded FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp BETWEEN ? AND ? ORDER BY ABS((? - timestamp) - 86400) ASC LIMIT 1", (now_ts - 100000, now_ts - 72000, now_ts))
                    r_24h = cur.fetchone()
                    if r_24h:
                        snap_24h = dict(r_24h)
                        cur.execute("SELECT hash_id, uploaded FROM torrent_snapshots WHERE snapshot_id = ?", (snap_24h['id'],))
                        snap_24h_torrents = {row['hash_id']: row['uploaded'] for row in cur.fetchall()}
            except Exception as e:
                write_error_log("Ошибка get_stats_snapshots из SQLite", e)

        return latest_snap, prev_snap, snap_1h, snap_1h_torrents, snap_24h, snap_24h_torrents

    def get_snapshots_since(self, since_ts):
        with self._lock:
            try:
                with self._get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("SELECT id, timestamp, datetime, total_uploaded, count FROM snapshots WHERE COALESCE(ignore_in_stats, 0) = 0 AND timestamp >= ? ORDER BY timestamp ASC", (since_ts,))
                    return [dict(r) for r in cur.fetchall()]
            except Exception as e:
                write_error_log("Ошибка get_snapshots_since из SQLite", e)
                return []

    def get_torrents_positive_deltas(self, since_ts, allowed_hashes=None):
        totals = {}
        allowed = {h.lower() for h in allowed_hashes} if allowed_hashes is not None else None
        with self._lock:
            try:
                with self._get_connection() as conn:
                    cur = conn.cursor()
                    cur.execute("""
                        SELECT ts.hash_id, s.timestamp, ts.uploaded
                        FROM torrent_snapshots ts
                        JOIN snapshots s ON s.id = ts.snapshot_id
                        WHERE COALESCE(s.ignore_in_stats, 0) = 0 AND s.timestamp >= ?
                        ORDER BY ts.hash_id ASC, s.timestamp ASC
                    """, (since_ts,))
                    cur_hash = prev_up = prev_ts = None
                    for row in cur:
                        h = row['hash_id']
                        if allowed is not None and h not in allowed:
                            continue
                        up, ts = int(row['uploaded'] or 0), float(row['timestamp'] or 0)
                        if h != cur_hash:
                            cur_hash, prev_up, prev_ts = h, up, ts
                            continue
                        d, dt = up - prev_up, max(1.0, ts - prev_ts)
                        if d > 0:
                            bps = d / dt
                            if not ((bps > 1073741824) or (prev_up < 104857600 and d > 5368709120 and bps > 314572800)):
                                totals[h] = totals.get(h, 0) + d
                        prev_up, prev_ts = up, ts
            except Exception as e:
                write_error_log("Ошибка get_torrents_positive_deltas", e)
        return totals

    def get_snapshot_range_info(self):
        return query_snapshot_range_info(self)

    def get_hist_delta(self, t_start, t_end, is_seedbox, t_hash_lower=''):
        return query_hist_delta(self, t_start, t_end, is_seedbox, t_hash_lower)

    def get_torrent_history_rows(self, t_hash, limit_hours=36):
        return query_torrent_history_rows(self, t_hash, limit_hours=limit_hours)

    def get_torrent_window_bounds(self, t_hash, since_ts, until_ts):
        return query_torrent_window_bounds(self, t_hash, since_ts, until_ts)

    def get_available_snapshot_days(self, limit=90):
        return query_available_snapshot_days(self, limit=limit)

    def get_snapshots_by_day_paginated(self, start_ts, end_ts, page=1, per_page=15):
        return query_snapshots_by_day_paginated(self, start_ts, end_ts, page=page, per_page=per_page)

    def get_snapshots_by_day_all(self, start_ts, end_ts):
        return query_snapshots_by_day_all(self, start_ts, end_ts)

    def get_torrents_window_flows(self, now_ts, max_physical_bps):
        return query_torrents_window_flows(self, now_ts, max_physical_bps)
```

#### `core/analytics/summary_tracker.py`
```python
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
            up, act, sz = int(s.get('uploaded', 0) or 0), int(s.get('active_seconds', 0) or 0), int(s.get('size', 0) or 0)
            item['ratio'] = round(up / sz, 2) if sz > 0 else 0.0
            avg_all = (up / act) if act > 0 else 0.0
            item['speed_all_time'], item['speed_all_time_fmt'] = avg_all, fmt_speed(avg_all)

            tail_1h = tail_24h = 0
            if last_ts is not None and h_id in last_torrents:
                td = max(0, up - last_torrents[h_id])
                if td > 0 and (td / dt_tail) <= max_physical_bps:
                    if dt_tail <= 14400.0:
                        tail_1h = td if dt_tail <= 3600.0 else int(round(td * (3600.0 / dt_tail)))
                    if dt_tail <= 86400.0:
                        tail_24h = td
            elif act > 0 and act <= 3600 and up > 0 and (up / max(60, act)) <= max_physical_bps:
                tail_1h = tail_24h = up

            vol_1h = h1_map.get(h_id, 0) + tail_1h
            vol_24h = max(vol_1h, h24_map.get(h_id, 0) + tail_24h)
            global_hour_volume += vol_1h
            global_day_volume += vol_24h

            sp_1h, sp_24h = vol_1h / 3600.0, vol_24h / 86400.0
            item['speed_1h'], item['speed_1h_fmt'] = sp_1h, fmt_speed(sp_1h)
            item['speed_24h'], item['speed_24h_fmt'], item['delta_24h'] = sp_24h, fmt_speed(sp_24h), vol_24h
            item['vol_hour'], item['vol_hour_fmt'] = vol_1h, f"{vol_1h / (1024 * 1024):.2f} МБ/ч"
            item['vol_day'], item['vol_day_fmt'] = vol_24h, f"{vol_24h / (1024 * 1024):.2f} МБ/день"

            r_h_all = (avg_all * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_all'], item['ratio_h_all_fmt'] = r_h_all, fmt_ratio_h(r_h_all)
            item['ratio_h_hour'] = (sp_1h * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_hour_fmt'] = fmt_ratio_h(item['ratio_h_hour'])
            item['ratio_h_day'] = (sp_24h * 3600.0 / sz) if sz > 0 else 0.0
            item['ratio_h_day_fmt'] = fmt_ratio_h(item['ratio_h_day'])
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

    def save_manual_csv(self, items):
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        filepath = os.path.join(self.manual_folder, f"summary_manual_{ts}.csv")
        try:
            with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
                f.write(f"# === РУЧНАЯ ВЫГРУЗКА СВОДКИ ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}) ===\n# Раздач: {len(items)}\n")
                w = csv.writer(f, delimiter=';')
                w.writerow(['Имя', 'Хэш', 'Размер (байт)', 'Размер (ГБ)', 'Отдано (байт)', 'Отдано (ГБ)', 'Ratio', 'Ср. скорость (всё время)', 'Скорость за 1ч', 'Скорость за 24ч', 'МБ/ч', 'МБ/день', 'Ratio/ч (всего)', 'Ratio/ч (1ч)', 'Ratio/ч (24ч)', 'Дата создания'])
                for s in items:
                    w.writerow([
                        sanitize_csv_cell(s.get('name', '')), sanitize_csv_cell(s.get('hash_id', '')),
                        s.get('size', 0), f"{s.get('size', 0) / (1024 ** 3):.2f}",
                        s.get('uploaded', 0), f"{s.get('uploaded', 0) / (1024 ** 3):.2f}", f"{s.get('ratio', 0.0):.2f}",
                        sanitize_csv_cell(s.get('speed_all_time_fmt', '0 B/s')), sanitize_csv_cell(s.get('speed_1h_fmt', '0 B/s')),
                        sanitize_csv_cell(s.get('speed_24h_fmt', '0 B/s')), sanitize_csv_cell(s.get('vol_hour_fmt', '0.00 МБ/ч')),
                        sanitize_csv_cell(s.get('vol_day_fmt', '0.00 МБ/день')), sanitize_csv_cell(s.get('ratio_h_all_fmt', '0.000 /ч')),
                        sanitize_csv_cell(s.get('ratio_h_hour_fmt', '0.000 /ч')), sanitize_csv_cell(s.get('ratio_h_day_fmt', '0.000 /ч')),
                        sanitize_csv_cell(s.get('created', ''))
                    ])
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
```

Теперь все три файла включают и прошлые правки, и новый честный расчёт потоков по окнам 1 ч / 24 ч. Если захочешь, чтобы `filter_summary_stats_for_role` в `auth` тоже пересчитывала `global_hour_volume` / `global_day_volume` для `viewer` как сумму по оставшимся раздачам — кидай дамп `auth`, глянем.