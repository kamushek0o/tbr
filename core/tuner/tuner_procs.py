# core/tuner/tuner_procs.py
import os
from core.tuner.tuner_presets import APP_FRIENDLY_NAMES

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    psutil = None
    HAS_PSUTIL = False

_SYS_EXE_NAMES = {
    'system', 'system idle process', 'registry', 'smss.exe', 'csrss.exe', 'wininit.exe',
    'services.exe', 'lsass.exe', 'svchost.exe', 'fontdrvhost.exe', 'dwm.exe', 'conhost.exe',
    'sihost.exe', 'taskhostw.exe', 'runtimebroker.exe', 'searchindexer.exe', 'searchhost.exe',
    'dllhost.exe', 'audiodg.exe', 'spoolsv.exe', 'ctfmon.exe', 'wmiprvse.exe',
    'memory compression', 'vmmem', 'vmmemwsl', 'msedgewebview2.exe', 'crashpad_handler.exe'
}
_SKIP_DIR_NAMES = {'bin', 'x64', 'x86', 'win64', 'win32', 'release', 'debug', 'binaries', 'application', 'app', 'program files', 'program files (x86)'}


def _guess_friendly_name(exe_name, exe_path):
    low = exe_name.lower()
    if low in APP_FRIENDLY_NAMES:
        return APP_FRIENDLY_NAMES[low]['name'], APP_FRIENDLY_NAMES[low]['icon']
    if exe_path:
        parts = [p for p in os.path.dirname(exe_path).replace('\\', '/').split('/') if p]
        for folder in reversed(parts):
            fl = folder.lower()
            if fl not in _SKIP_DIR_NAMES and not fl.endswith(':'):
                return folder[:32], '📦'
    base = exe_name[:-4] if low.endswith('.exe') else exe_name
    return base.replace('_', ' ').title()[:32], '🖥️'


def list_running_processes_smart(include_system=False):
    if not HAS_PSUTIL:
        return []
    grouped = {}
    for p in psutil.process_iter(['name', 'exe']):
        try:
            nm = str(p.info.get('name') or '').strip()
            if not nm:
                continue
            low = nm.lower()
            exe_path = str(p.info.get('exe') or '').strip()
            path_low = exe_path.lower().replace('/', '\\')
            is_sys = (low in _SYS_EXE_NAMES) or ('\\windows\\system32\\' in path_low) or ('\\windows\\syswow64\\' in path_low) or ('\\windows\\winsxs\\' in path_low)
            if not include_system and is_sys:
                continue
            if low in grouped:
                grouped[low]['count'] += 1
            else:
                label, icon = _guess_friendly_name(nm, exe_path)
                grouped[low] = {'exe': nm, 'label': label, 'icon': icon, 'is_system': is_sys, 'count': 1}
        except Exception:
            continue
    return sorted(grouped.values(), key=lambda x: (x['is_system'], x['label'].lower()))
