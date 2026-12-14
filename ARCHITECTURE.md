# 🗺️ tbr PRO — Спецификация контрактов и карта функций

> **Правило для нейросетей:** При генерации кода СТРОГО соблюдать размерности из этой таблицы.
> Запрещено отдавать в UI килобиты вместо гигабайт или путать биты с байтами!

---

## 1. Эталонная матрица единиц измерения

| Сущность | База данных (SQLite) | API (Backend JSON) | Отображение (Frontend) |
| :--- | :--- | :--- | :--- |
| **Объём (Размер, Отдано)** | `INTEGER` (сырые байты, `B`) | `size`, `uploaded` — сырые байты `B` (`int`) | Строго через `formatBytesJS(bytes)`: `1024` -> `KiB/MiB/GiB/TiB`, `1000` -> `KB/MB/GB/TB` |
| **Скорость отдачи/загрузки** | `REAL` / `INTEGER` (`B/s` — байт/сек) | `speed_bps`, `up_info_speed` — `B/s` (`float`/`int`) | `formatBytesJS(bps, true)` -> `KiB/s`, `MiB/s` или `KB/s`, `MB/s` |
| **Скорость на графиках** | — | `speed_mbs` — строго **MiB/s** (`float`, делитель `1024*1024`) | `speed_mbs.toFixed(2) + " MiB/s"` |
| **Суточные объёмы в графиках**| — | `gb` — строго **GiB** (`float`, делитель `1024**3`) | `gb.toFixed(2) + " GiB"` (или через `formatBytesJS`) |
| **Потолок интернет-канала** | `Max_Channel_Mbps` (число) | `max_channel_mbps` — **Мбит/с** (`Mbps`, `10..100000`) | `channel_pct` = `(speed_bps * 8 / (mbps * 1e6)) * 100` (%) |
| **Время / Таймстампы** | `REAL` (Unix epoch, секунды `s.ms`) | `timestamp`, `ts` — секунды `s` (`int`/`float`) | `datetime` — строка `YYYY-MM-DD HH:MM:SS` |
| **Длительность сидирования** | `INTEGER` (секунды `s`) | `seeding_time`, `time_active` — секунды `s` | `format_duration_ru(s)` -> `"X д Y ч"` / `"Z мин"` |
| **Запас памяти (RAM)** | — | `ram_free` — процент `0.0..100.0%`, гигабайты `_gb` (`float`) | `%` + подсказка: `"Используется: X ГБ \| Кэш: Y ГБ \| Доступно: Z ГБ"` |
| **Загрузка диска** | — | `disk_busy` — процент `0.0..100.0%` (из `pdh.dll` `% Idle Time`) | `disk_busy + "%"` |

---

## 2. Карта функций и ответственность модулей

### 📈 Аналитика и Прогнозы (`core/analytics/`)
- `format_file_size(size_bytes)` -> `str`: Серверное форматирование байт (фоллбэк).
- `summary_tracker.get_stats(summaries)` -> `dict`:
  - `total_uploaded`, `total_size`: сырые байты (`B`).
  - `global_hour_volume`, `global_day_volume`: сырые байты (`B`) за 1ч и 24ч.
- `build_detailed_speed_series(db, hours)` -> `list[dict]`:
  - Точки графика: `ts` (сек), `speed_bps` (байт/с), `speed_mbs` (строго `MiB/s`), `delta_bytes` (`B`).
- `calculate_smart_forecast(db, target_type, hash, target_str, speed_str, summaries)` -> `dict`:
  - Расчёт прогноза по весам W1/W2/W3. Отдаёт `forecast_24h_rows` со `speed_hour` (`B/s`) и `vol_hour` (`B`).
- `calculate_target_time_forecast(db, target_ts, target_type, hash, speed_str, summaries, live)` -> `dict`:
  - Расчёт к выбранной дате: `forecast_bytes` (`B`), `final_up_bytes` (`B`), `countdown_str`, `post_queue_free_bytes` (`B`).

### 🎛️ Тюнер и железо (`core/tuner/`, `core/system/`)
- `telemetry_collector.collect(live, tr, current_max_uploads, target_disk)` -> `dict`:
  - `disk_busy`: `%` (0..100).
  - `cpu_ext`: `%` (0..100, за вычетом qB).
  - `ram_free`: `%` (с учётом выбранного режима `available` или `free`).
  - `channel_pct`: `%` (0..100, нагрузка канала qB).
- `win_disk_pdh.read_busy(instance)` -> `float | None`:
  - Чтение `% Idle Time` через `pdh.dll` -> `100.0 - idle`.
- `win_cache_ctrl.execute_clean(trigger_type, details, override_flush, override_paged)` -> `(bool, msg, res)`:
  - Очистка Standby / Modified / Paged Pool. Возвращает дельты в мегабайтах (`MB`).

### 🤖 Автопилот и надежность (`core/autopilot/`)
- `evaluate_rule_condition(r, t_hash, info, now_ts)` -> `dict | None`:
  - Оценка Ratio, времени (`s`), байт отдачи (`B`) и средней скорости (`B/s` в окне `speed_window_min`).
- `turbo_recheck_ctrl.tick(ip, port, live)`:
  - Монопольный речек. Состояния `checkingup`/`checkingdl` глушат активные раздачи; `checkingResumeData` игнорируется.
- `queue_dnd_message(title, lines)`:
  - Дедупликация ночных алертов по паре `(title, lines[0])` (правило + раздача).

### 🖥️ Виджет Rainmeter (`core/rainmeter/`)
- `format_desktop_kv(snap)` -> `str`:
  - Отдаёт построчный KV для `WebParser`: строгий формат `\nkey=value\n`.
  - Префиксы `topN_` нормализуются в `0.0..100.0` (шкалы `lin` или `log10`).

---

## 3. Фронтенд-контракты (`web/static/`)
- `formatBytesJS(bytes, isSpeed=false)` -> `str`:
  - Главная точка вывода объёма и скорости.
  - Если `getUnitSystem() === '1024'`: делитель 1024 (`KiB`, `MiB`, `GiB`, `TiB` / `KiB/s`, `MiB/s`).
  - Если `getUnitSystem() === '1000'`: делитель 1000 (`KB`, `MB`, `GB`, `TB` / `KB/s`, `MB/s`).
- `applyUnitSystem(mode)`:
  - Мгновенный пересчёт всех таблиц и карточек без перезагрузки страницы (`1024` <-> `1000`).
