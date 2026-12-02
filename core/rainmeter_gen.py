# core/rainmeter_gen.py
import os
import io
import json
import struct
import zipfile
from copy import deepcopy
from utils.config import cfg
from core.version import get_app_version
from core.rainmeter_env import (
    get_rainmeter_skins_dir, find_rainmeter_exe,
    collect_font_bytes, ensure_skin_fonts, refresh_rainmeter_cli
)
from core.rainmeter_templates import (
    wp_child, build_chart1_histogram, build_chart2_24h_bars,
    build_chart3_gauges, build_chart4_top5
)

DEFAULT_RM_CONFIG = {
    'layout': 'radar',
    'speed_unit': 'mbs',
    'show_speed': True,
    'show_graph': True,
    'show_24h_bars': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_top5': True,
    'top_group_by': 'torrents',  # torrents | trackers | tags
    'graph_mode': 'up_dl',
    'graph_height': 56,
    'graph_24h_height': 40,
    'graph_up_color': '#2ECC71',
    'graph_dl_color': '#3498DB',
    'graph_24h_color': '#9B59B6',
    'top_bar_color': '#F39C12',
    'graph_opacity': 75,
    'graph_grid': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',
    'bg_color': '#1A1A20',
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'bg_opacity': 88,
    'frosted_glass': True,
    'border_radius': 12,
    'padding': 12,
    'font_name': 'Segoe UI',
    'font_size': 10,
    'poll_sec': 2,
    'enable_controls': False,
    'server_url': ''
}


def get_saved_rm_config():
    res = deepcopy(DEFAULT_RM_CONFIG)
    raw = cfg.get('Rainmeter_Config_JSON', '').strip()
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                res.update(d)
        except Exception:
            pass
    return res


def save_rm_config(patch):
    cur = get_saved_rm_config()
    if isinstance(patch, dict):
        for k in DEFAULT_RM_CONFIG:
            if k in patch:
                cur[k] = patch[k]
    cur['bg_opacity'] = max(0, min(100, int(cur.get('bg_opacity', 88) or 0)))
    cur['graph_opacity'] = max(10, min(100, int(cur.get('graph_opacity', 75) or 75)))
    cur['graph_height'] = max(40, min(120, int(cur.get('graph_height', 56) or 56)))
    cur['graph_24h_height'] = max(25, min(100, int(cur.get('graph_24h_height', 40) or 40)))
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_size'] = max(8, min(18, int(cur.get('font_size', 10) or 10)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    cur['disk_warn_gb'] = max(0, min(10000, int(cur.get('disk_warn_gb', 20) or 0)))
    if cur.get('graph_mode') not in ('up', 'up_dl'):
        cur['graph_mode'] = 'up_dl'
    if cur.get('top_group_by') not in ('torrents', 'trackers', 'tags'):
        cur['top_group_by'] = 'torrents'
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


def _hex_to_rgb_tuple(hex_col, fallback=(26, 26, 32)):
    h = str(hex_col or '').strip().lstrip('#')
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _rgb_str(tup):
    return f"{tup[0]},{tup[1]},{tup[2]}"


def _normalize_rm_server_url(raw_url):
    u = str(raw_url or '').strip().rstrip('/')
    u = u.replace('://0.0.0.0', '://127.0.0.1').replace('://*', '://127.0.0.1')
    return u or 'http://127.0.0.1:5000'


def generate_rainmeter_ini(rm_cfg, server_url, api_token):
    c = dict(DEFAULT_RM_CONFIG)
    c.update(rm_cfg or {})
    layout = c['layout'] if c['layout'] in ('compact', 'standard', 'radar') else 'standard'
    is_mbps = (c['speed_unit'] == 'mbps')
    unit_lbl, sp_suf = ('Mbit/s', 'mbps') if is_mbps else ('MiB/s', 'mbs')

    w = 270 if layout == 'compact' else (315 if layout == 'standard' else 350)
    pad, rad, fs = int(c['padding']), int(c['border_radius']), int(c['font_size'])
    bg_alpha = int(round((int(c['bg_opacity']) / 100.0) * 255))
    gr_alpha = int(round((int(c['graph_opacity']) / 100.0) * 255))
    cap_mbps = max(10, cfg.getint('Max_Channel_Mbps', 1000))
    cap_def = round(float(cap_mbps), 1) if is_mbps else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

    bg_rgb = _rgb_str(_hex_to_rgb_tuple(c['bg_color'], (26, 26, 32)))
    txt_rgb = _rgb_str(_hex_to_rgb_tuple(c['text_color'], (255, 255, 255)))
    acc_rgb = _rgb_str(_hex_to_rgb_tuple(c['accent_color'], (46, 204, 113)))
    up_t = _hex_to_rgb_tuple(c['graph_up_color'], (46, 204, 113))
    dl_t = _hex_to_rgb_tuple(c['graph_dl_color'], (52, 152, 219))
    both_t = ((up_t[0] + dl_t[0]) // 2, (up_t[1] + dl_t[1]) // 2, (up_t[2] + dl_t[2]) // 2)
    h24_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('graph_24h_color'), (155, 89, 182)))
    top_rgb = _rgb_str(_hex_to_rgb_tuple(c.get('top_bar_color'), (243, 156, 18)))

    lines = ["[Rainmeter]", "Update=1000", "AccurateText=1", "DynamicWindowSize=1"]
    if c.get('frosted_glass'):
        lines += ["Blur=1", f"BlurRegion=2,0,0,{w},#CURRENTCONFIGHEIGHT#,{rad}"]

    lines += [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c['graph_height'])}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"TopBarCol={top_rgb},220",
        f"PollSec={int(c['poll_sec'])}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=kv",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        "FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]",
        'OnConnectErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Нет связи с tbr"][!UpdateMeter *][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Ошибка HTTP tbr"][!UpdateMeter *][!Redraw]',
        "", "[MeasureSkinH]", "Measure=Calc", "Formula=Max(120, [MeterBottomPad:Y])", "DynamicVariables=1",
        "", "[StyleText]", "FontFace=#FontName#", "FontSize=#FontSize#", "FontColor=#TxtCol#", "AntiAlias=1",
        "", "[MeterBg]", "Meter=Shape", "X=0", "Y=0",
        "Shape=Rectangle 1,1,(#SkinW#-2),([MeasureSkinH]-2),#Radius# | Fill Color #BgCol# | StrokeWidth 1 | Stroke Color 255,255,255,30",
        "DynamicVariables=1",
        "", "[MeterTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=#Pad#",
        f"Text=tbr PRO v{get_app_version()}", "FontColor=#AccCol#", "FontWeight=700", 'LeftMouseUpAction=["#ServerURL#"]',
    ]

    if c.get('show_qb_status', True) and layout != 'compact':
        lines += (
            wp_child("MeasureQbStatus", "qb_status", "waiting")
            + wp_child("MeasureAlertText", "alert_text", "Ожидание...")
            + [
                "[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlertText",
                "X=(#SkinW#-#Pad#)", "Y=#Pad#", "StringAlign=Right",
                "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
            ]
        )

    lines += build_chart1_histogram(c, sp_suf, cap_def)
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureUp",
            "X=#Pad#", "Y=8R", f"Text=UP: %1 {unit_lbl}", f"FontColor={_rgb_str(up_t)},255", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureDl",
            "X=(#SkinW#-#Pad#)", "Y=0r", "StringAlign=Right", f"Text=DL: %1 {unit_lbl}", f"FontColor={_rgb_str(dl_t)},255",
        ]
        if c.get('show_graph', True):
            # Переставляем MeterGraphBg/MeterGraph сразу после MeterDl, если цифры показаны
            g_idx = lines.index("[MeterGraphBg]")
            g_slice = lines[g_idx:g_idx + (10 if c.get('graph_grid', True) else 6) + (6 if c.get('graph_mode', 'up_dl') == 'up_dl' else 4)]
            del lines[g_idx:g_idx + len(g_slice)]
            lines += g_slice

    lines += build_chart2_24h_bars(c, w, pad, fs)
    if layout != 'compact':
        lines += build_chart3_gauges(c, fs, cap_mbps)
        if c.get('show_tuner', True):
            lines += (
                wp_child("MeasureTunerName", "tuner_mode_name", "Выключен")
                + wp_child("MeasureTunerSlots", "tuner_slots", "0")
                + [
                    "[MeterTuner]", "Meter=String", "MeterStyle=StyleText",
                    "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots",
                    "X=#Pad#", "Y=6R", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                    "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
                ]
            )
    elif c.get('show_disk', True):
        lines += build_chart3_gauges({'show_channel_bar': False, 'show_disk': True}, fs, cap_mbps)

    lines += build_chart4_top5(c, fs)
    lines += ["[MeterBottomPad]", "Meter=String", "X=0", "Y=#Pad#R", "W=1", "H=1", "Text="]
    return "\r\n".join(lines) + "\r\n"


def install_rainmeter_local(rm_cfg, server_url, api_token):
    if os.name != 'nt':
        return False, 'Локальная установка доступна только на Windows'
    skins_dir = get_rainmeter_skins_dir()
    if not skins_dir:
        return False, 'Папка скинов Rainmeter не найдена'

    skin_dir = os.path.join(skins_dir, 'tbrPRO')
    os.makedirs(os.path.join(skin_dir, '@Resources'), exist_ok=True)
    ensure_skin_fonts(skin_dir, rm_cfg.get('font_name', 'Segoe UI'))

    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    ini_path = os.path.join(skin_dir, 'tbrPRO.ini')
    tmp_path = ini_path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(ini_text.encode('utf-8-sig'))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, ini_path)

    rm_exe = find_rainmeter_exe()
    refreshed = refresh_rainmeter_cli(rm_exe)
    msg = f"Скин установлен в {ini_path}" + (" и активирован в Rainmeter!" if refreshed else " (запустите Rainmeter и обновите скины).")
    return True, msg


def build_rmskin_bytes(rm_cfg, server_url, api_token):
    ver = get_app_version()
    rmskin_ini = f"[rmskin]\r\nName=tbrPRO\r\nAuthor=tbr PRO\r\nVersion={ver}\r\nMinimumRainmeter=4.5.0\r\nLoadType=Skin\r\nLoad=tbrPRO\\tbrPRO.ini\r\n"
    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    font_fname, font_bytes = collect_font_bytes(rm_cfg.get('font_name', 'Segoe UI'))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('RMSKIN.ini', rmskin_ini.encode('utf-8-sig'))
        zf.writestr('Skins/tbrPRO/tbrPRO.ini', ini_text.encode('utf-8-sig'))
        if font_fname and font_bytes:
            zf.writestr(f'Skins/tbrPRO/@Resources/Fonts/{font_fname}', font_bytes)

    zip_bytes = buf.getvalue()
    footer = struct.pack('<Q', len(zip_bytes)) + b'\x00' + b'RMSKIN\x00'
    return zip_bytes + footer, f"tbrPRO_{ver}.rmskin"
