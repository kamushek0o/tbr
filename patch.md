Это известный косяк **`psutil` на Windows**: счётчики `read_time` / `write_time` из `IOCTL_DISK_PERFORMANCE` у `psutil` на многих контроллерах/версиях возвращаются в секундах (в 1000 раз меньше миллисекунд) либо ломаются под NCQ — в итоге реальные **100% загрузки диска `F:`** превращаются в **`0.4%`** (`4 / 1000`).

### План
1. Выносим чтение загрузки диска на Windows в `core/tuner/tuner_disk_win.py` через нативный **`pdh.dll`** (`\LogicalDisk(F:)\% Idle Time` → `100 - idle`, ровно тот же счётчик ядра, что читают Диспетчер задач и AIDA64; `psutil` остаётся фоллбэком).
2. Подключаем его в `core/tuner/tuner_telemetry.py` точечным Search/Replace (и обновляем `v`).
3. Перезапускаем `tbr PRO` — и полоска/датчик диска `F:` сразу покажут реальные проценты как в AIDA64.

---

#### `core/tuner/tuner_disk_win.py`
```python
# core/tuner/tuner_disk_win.py
import os
import ctypes
import threading

IS_WINDOWS = (os.name == 'nt')
_PDH_FMT_DOUBLE = 0x00000200


if IS_WINDOWS:
    from ctypes import wintypes

    class _PdhValueUnion(ctypes.Union):
        _fields_ = [
            ('longValue', ctypes.c_long),
            ('doubleValue', ctypes.c_double),
            ('largeValue', ctypes.c_longlong),
            ('AnsiStringValue', ctypes.c_char_p),
            ('WideStringValue', ctypes.c_wchar_p),
        ]

    class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
        _fields_ = [('CStatus', wintypes.DWORD), ('u', _PdhValueUnion)]


class WinDiskPdhReader:
    def __init__(self):
        self._lock = threading.Lock()
        self._pdh = None
        self._query = None
        self._counter = None
        self._instance = None
        self._primed = False

    def _close_locked(self):
        if self._query and self._pdh:
            try:
                self._pdh.PdhCloseQuery(self._query)
            except Exception:
                pass
        self._query = None
        self._counter = None
        self._instance = None
        self._primed = False

    def _ensure_query_locked(self, instance):
        if self._query and self._counter and self._instance == instance:
            return True
        self._close_locked()
        try:
            if self._pdh is None:
                pdh = ctypes.WinDLL('pdh', use_last_error=True)
                pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
                pdh.PdhOpenQueryW.restype = ctypes.c_long
                pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
                pdh.PdhAddEnglishCounterW.restype = ctypes.c_long
                pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
                pdh.PdhCollectQueryData.restype = ctypes.c_long
                pdh.PdhGetFormattedCounterValue.argtypes = [
                    ctypes.c_void_p, wintypes.DWORD,
                    ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(_PDH_FMT_COUNTERVALUE)
                ]
                pdh.PdhGetFormattedCounterValue.restype = ctypes.c_long
                pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
                pdh.PdhCloseQuery.restype = ctypes.c_long
                self._pdh = pdh

            h_q = ctypes.c_void_p()
            if self._pdh.PdhOpenQueryW(None, 0, ctypes.byref(h_q)) != 0:
                return False

            h_c = ctypes.c_void_p()
            path = f"\\LogicalDisk({instance})\\% Idle Time"
            if self._pdh.PdhAddEnglishCounterW(h_q, path, 0, ctypes.byref(h_c)) != 0:
                self._pdh.PdhCloseQuery(h_q)
                return False

            self._query = h_q
            self._counter = h_c
            self._instance = instance
            self._pdh.PdhCollectQueryData(self._query)
            self._primed = True
            return True
        except Exception:
            self._close_locked()
            return False

    def read_busy(self, instance='_Total'):
        if not IS_WINDOWS:
            return None
        with self._lock:
            if not self._ensure_query_locked(instance):
                return None
            try:
                if self._pdh.PdhCollectQueryData(self._query) != 0:
                    self._close_locked()
                    return None
                val = _PDH_FMT_COUNTERVALUE()
                c_type = wintypes.DWORD(0)
                if self._pdh.PdhGetFormattedCounterValue(self._counter, _PDH_FMT_DOUBLE, ctypes.byref(c_type), ctypes.byref(val)) != 0:
                    return 0.0 if self._primed else None
                if val.CStatus not in (0, 1):
                    return None
                idle = float(val.u.doubleValue)
                return max(0.0, min(100.0, 100.0 - idle))
            except Exception:
                self._close_locked()
                return None


win_disk_pdh = WinDiskPdhReader()
```

#### `core/tuner/tuner_telemetry.py`
```python
<<<<<<< SEARCH
        chosen_path = target_disk
        is_auto = False
        if not chosen_path:
            is_auto = True
            chosen_path = str(get_monitored_disk_info(live).get('path') or '')

        target_key = None
        label = 'Все'
        if chosen_path == 'ALL':
            label = 'Все'
        elif chosen_path:
            clean_p = os.path.splitdrive(chosen_path)[0].upper() or chosen_path
            label = f"Авто: {clean_p}" if is_auto else clean_p
            if os.name == 'nt':
                target_key = _get_windows_physical_drive(clean_p.rstrip(':\\/'))
            else:
                target_key = _get_linux_block_device(chosen_path)
=======
        chosen_path = target_disk
        is_auto = False
        if not chosen_path:
            is_auto = True
            chosen_path = str(get_monitored_disk_info(live).get('path') or '')

        target_key = None
        label = 'Все'
        pdh_instance = '_Total'
        if chosen_path == 'ALL':
            label = 'Все'
        elif chosen_path:
            clean_p = os.path.splitdrive(chosen_path)[0].upper() or chosen_path
            label = f"Авто: {clean_p}" if is_auto else clean_p
            if os.name == 'nt':
                drv = clean_p.rstrip(':\\/')
                if len(drv) == 1 and ('A' <= drv <= 'Z'):
                    pdh_instance = f"{drv}:"
                target_key = _get_windows_physical_drive(drv)
            else:
                target_key = _get_linux_block_device(chosen_path)

        if os.name == 'nt':
            from core.tuner.tuner_disk_win import win_disk_pdh
            pdh_busy = win_disk_pdh.read_busy(pdh_instance)
            if pdh_busy is not None:
                self._prev_disk = counters
                return pdh_busy, label
>>>>>>> REPLACE
```

#### `v`
```python
<<<<<<< SEARCH
    "core/tuner/tuner_presets.py", "core/tuner/tuner_migrations.py", "core/tuner/tuner_db.py", "core/tuner/tuner_math.py",
    "core/tuner/tuner_telemetry.py", "core/tuner/tuner_switcher.py", "core/tuner/tuner_engine.py",
=======
    "core/tuner/tuner_presets.py", "core/tuner/tuner_migrations.py", "core/tuner/tuner_db.py", "core/tuner/tuner_math.py",
    "core/tuner/tuner_disk_win.py", "core/tuner/tuner_telemetry.py", "core/tuner/tuner_switcher.py", "core/tuner/tuner_engine.py",
>>>>>>> REPLACE
```