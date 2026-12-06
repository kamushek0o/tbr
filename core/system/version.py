# core/system/version.py
import os
import re
import sys
import subprocess

GITHUB_OWNER = "kamushek0o"
GITHUB_REPO = "tbr"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
GITHUB_API_LATEST = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"

_NUM_RE = re.compile(r'\d+')
_PRE_RE = re.compile(r'(alpha|beta|rc|dev|pre)', re.IGNORECASE)
_CACHED_VERSION = None


def _read_version_file():
    roots = []
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        roots.append(sys._MEIPASS)
    roots.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

    for r in roots:
        cand = os.path.join(r, 'VERSION')
        if os.path.isfile(cand):
            try:
                with open(cand, 'r', encoding='utf-8') as f:
                    val = f.read().strip()
                if val:
                    return val
            except Exception:
                pass
    return ""


def _read_git_tag():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if not os.path.isdir(os.path.join(root, '.git')):
        return ""
    try:
        res = subprocess.run(
            ['git', 'describe', '--tags', '--abbrev=0'],
            cwd=root, capture_output=True, text=True, timeout=1.5
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def get_app_version(refresh=False):
    """Единый источник версии: VERSION (включая PyInstaller _MEIPASS) -> git tag -> fallback."""
    global _CACHED_VERSION
    if _CACHED_VERSION and not refresh:
        return _CACHED_VERSION

    raw = _read_version_file()
    if not raw or raw.lower() in ('0.0.0-dev', 'dev'):
        git_ver = _read_git_tag()
        if git_ver:
            raw = git_ver

    if not raw:
        raw = "4.1.0"

    _CACHED_VERSION = raw.strip().lstrip("vV") or "4.1.0"
    return _CACHED_VERSION


def get_raw_version():
    raw = _read_version_file()
    if raw:
        return raw
    return get_app_version()


def parse_version_key(ver_str):
    """Безопасный разбор нестандартных тегов/версий (v4.1.0-beta, tbr-pro-3.2 и т.д.)."""
    raw = str(ver_str or "").strip()
    nums = tuple(int(x) for x in _NUM_RE.findall(raw)[:5])
    is_pre = 0 if _PRE_RE.search(raw) else 1
    return (1 if nums else 0, nums, is_pre, raw.lower())


def is_newer_version(remote_ver, local_ver=None):
    cur = local_ver if local_ver is not None else get_app_version()
    r_has, r_nums, r_pre, r_str = parse_version_key(remote_ver)
    l_has, l_nums, l_pre, l_str = parse_version_key(cur)

    if r_has and l_has:
        max_len = max(len(r_nums), len(l_nums))
        r_pad = r_nums + (0,) * (max_len - len(r_nums))
        l_pad = l_nums + (0,) * (max_len - len(l_nums))
        if r_pad != l_pad:
            return r_pad > l_pad
        if r_pre != l_pre:
            return r_pre > l_pre
        return False

    return r_str != l_str and r_str > l_str


APP_VERSION = get_app_version()
