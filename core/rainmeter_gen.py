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

DEFAULT_RM_CONFIG = {
    'layout': 'standard',        # compact | standard | radar
    'speed_unit': 'mbs',         # mbs | mbps
    'show_speed': True,
    'show_channel_bar': True,
    'show_disk': True,
    'show_qb_status': True,
    'show_tuner': True,
    'show_graph': True,
    'show_top3': True,
    'disk_warn_gb': 20,
    'theme_mode': 'custom',      # sync | custom
    'bg_color': '#1A1A20',
    'text_color': '#FFFFFF',
    'accent_color': '#2ECC71',
    'bg_opacity': 88,            # 0..100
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
    cur['border_radius'] = max(0, min(30, int(cur.get('border_radius', 12) or 0)))
    cur['padding'] = max(4, min(32, int(cur.get('padding', 12) or 12)))
    cur['font_size'] = max(8, min(18, int(cur.get('font_size', 10) or 10)))
    cur['poll_sec'] = max(1, min(10, int(cur.get('poll_sec', 2) or 2)))
    cur['disk_warn_gb'] = max(0, min(10000, int(cur.get('disk_warn_gb', 20) or 0)))
    cfg.set('Rainmeter_Config_JSON', json.dumps(cur, ensure_ascii=False))
    cfg.save()
    return cur


def _hex_to_rgb(hex_col, fallback='26,26,32'):
    h = str(hex_col or '').strip().lstrip('#')
    if len(h) == 6:
        try:
            return f"{int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)}"
        except ValueError:
            pass
    return fallback


def generate_rainmeter_ini(rm_cfg, server_url, api_token):
    c = dict(DEFAULT_RM_CONFIG)
    c.update(rm_cfg or {})
    layout = c['layout'] if c['layout'] in ('compact', 'standard', 'radar') else 'standard'
    is_mbps = (c['speed_unit'] == 'mbps')
    unit_lbl = 'Mbit/s' if is_mbps else 'MiB/s'
    sp_suf = 'mbps' if is_mbps else 'mbs'

    w = 270 if layout == 'compact' else (310 if layout == 'standard' else 340)
    pad = int(c['padding'])
    rad = int(c['border_radius'])
    fs = int(c['font_size'])
    bg_alpha = int(round((int(c['bg_opacity']) / 100.0) * 255))
    bg_rgb = _hex_to_rgb(c['bg_color'], '26,26,32')
    txt_rgb = _hex_to_rgb(c['text_color'], '255,255,255')
    acc_rgb = _hex_to_rgb(c['accent_color'], '46,204,113')

    lines = [
        "[Rainmeter]",
        "Update=1000",
        "AccurateText=1",
        "DynamicWindowSize=1",
    ]
    if c.get('frosted_glass'):
        lines.append("Blur=1")
        lines.append(f"BlurRegion=2,0,0,{w},#CURRENTCONFIGHEIGHT#,{rad}")

    lines += [
        "",
        "[Variables]",
        f"ServerURL={server_url.rstrip('/')}",
        f"ApiToken={api_token}",
        f"FontName={c['font_name']}",
        f"FontSize={fs}",
        f"SkinW={w}",
        f"Pad={pad}",
        f"Radius={rad}",
        f"BgCol={bg_rgb},{bg_alpha}",
        f"TxtCol={txt_rgb},255",
        f"MutCol={txt_rgb},155",
        f"AccCol={acc_rgb},255",
        f"PollSec={int(c['poll_sec'])}",
        "",
        "[MeasureWeb]",
        "Measure=Plugin",
        "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop",
        "Header=Authorization: Bearer #ApiToken#",
        "UpdateRate=#PollSec#",
        f'RegExp=(?siU)"qb_status":\\s*"([^"]*)".*?"up_speed_{sp_suf}":\\s*([0-9.]+).*?"dl_speed_{sp_suf}":\\s*([0-9.]+).*?"channel_pct":\\s*([0-9.]+).*?"disk_path":\\s*"([^"]*)".*?"disk_free_gb":\\s*([0-9.]+).*?"disk_used_pct":\\s*([0-9.]+).*?"tuner_mode_name":\\s*"([^"]*)".*?"tuner_slots":\\s*([0-9]+).*?"alert_text":\\s*"([^"]*)".*?"top1_name":\\s*"([^"]*)".*?"top1_{sp_suf}":\\s*([0-9.]+).*?"top2_name":\\s*"([^"]*)".*?"top2_{sp_suf}":\\s*([0-9.]+).*?"top3_name":\\s*"([^"]*)".*?"top3_{sp_suf}":\\s*([0-9.]+)',
        "",
        "[MeasureQbStatus]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=1",
        "[MeasureUp]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=2",
        "[MeasureDl]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=3",
        "[MeasureChanPct]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=4", "MaxValue=100",
        "[MeasureDiskPath]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=5",
        "[MeasureDiskFree]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=6",
        "[MeasureDiskUsedPct]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=7", "MaxValue=100",
        "[MeasureTunerName]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=8",
        "[MeasureTunerSlots]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=9",
        "[MeasureAlert]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=10",
        "[MeasureTop1Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=11",
        "[MeasureTop1Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=12",
        "[MeasureTop2Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=13",
        "[MeasureTop2Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=14",
        "[MeasureTop3Name]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=15",
        "[MeasureTop3Spd]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]", "StringIndex=16",
        "",
        "[StyleText]",
        "FontFace=#FontName#",
        "FontSize=#FontSize#",
        "FontColor=#TxtCol#",
        "AntiAlias=1",
        "",
        "[MeterBg]",
        "Meter=Shape",
        "Shape=Rectangle 0,0,#SkinW#,(#CURRENTCONFIGHEIGHT#),#Radius# | Fill Color #BgCol# | StrokeWidth 1 | Stroke Color 255,255,255,30",
        "DynamicVariables=1",
        "",
        "[MeterTitle]",
        "Meter=String",
        "MeterStyle=StyleText",
        "X=#Pad#", "Y=#Pad#",
        f'Text=tbr PRO v{get_app_version()}',
        "FontColor=#AccCol#",
        "FontWeight=700",
        'LeftMouseUpAction=["#ServerURL#"]',
    ]

    if c.get('show_qb_status', True) and layout != 'compact':
        lines += [
            "[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText",
            "X=(#SkinW#-#Pad#)", "Y=#Pad#", "StringAlign=Right",
            "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlert",
            "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
        ]

    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText",
            "X=#Pad#", "Y=8R", "MeasureName=MeasureUp",
            f"Text=UP: %1 {unit_lbl}", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText",
            "X=(#SkinW#-#Pad#)", "Y=0r", "StringAlign=Right", "MeasureName=MeasureDl",
            f"Text=DL: %1 {unit_lbl}", "FontColor=52,152,219,255",
        ]

    if c.get('show_channel_bar', True) and layout != 'compact':
        lines += [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText",
            "X=#Pad#", "Y=6R", "MeasureName=MeasureChanPct",
            "Text=Канал: %1%", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct",
            "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=5",
            "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]

    if c.get('show_disk', True):
        lines += [
            "[MeterDisk]", "Meter=String", "MeterStyle=StyleText",
            "X=#Pad#", "Y=6R", "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree",
            "Text=Диск %1 свободно %2 GiB", "FontColor=230,126,34,255",
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsedPct",
            "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=4",
            "BarOrientation=Horizontal", "BarColor=230,126,34,255", "SolidColor=255,255,255,25",
        ]

    if c.get('show_tuner', True) and layout != 'compact':
        lines += [
            "[MeterTuner]", "Meter=String", "MeterStyle=StyleText",
            "X=#Pad#", "Y=6R", "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots",
            "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
        ]

    if c.get('show_graph', True) and layout == 'radar':
        lines += [
            "[MeterGraphBg]", "Meter=Shape", "X=#Pad#", "Y=8R",
            "Shape=Rectangle 0,0,(#SkinW#-#Pad#*2),44,4 | Fill Color 0,0,0,70 | StrokeWidth 0",
            "[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp",
            "X=0r", "Y=0r", "W=(#SkinW#-#Pad#*2)", "H=44",
            "AutoScale=1", "PrimaryColor=#AccCol#", "AntiAlias=1",
        ]

    if c.get('show_top3', True) and layout == 'radar':
        for i in (1, 2, 3):
            lines += [
                f"[MeterTop{i}]", "Meter=String", "MeterStyle=StyleText",
                "X=#Pad#", f"Y={'6R' if i == 1 else '2R'}",
                f"W=(#SkinW#-#Pad#*2)", "ClipString=1",
                f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Spd",
                f"Text={i}. %1 (%2 {unit_lbl})", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#",
            ]

    lines += [
        "[MeterBottomPad]", "Meter=String", "X=#Pad#", "Y=#Pad#", "H=1", "Text= "
    ]
    return "\r\n".join(lines) + "\r\n"


def install_rainmeter_local(rm_cfg, server_url, api_token):
    if os.name != 'nt':
        return False, 'Локальная установка доступна только на Windows'
    skins_dir = get_rainmeter_skins_dir()
    if not skins_dir:
        return False, 'Папка скинов Rainmeter не найдена'

    skin_dir = os.path.join(skins_dir, 'tbrPRO')
    os.makedirs(skin_dir, exist_ok=True)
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
    rmskin_ini = (
        "[rmskin]\r\n"
        "Name=tbrPRO\r\n"
        "Author=tbr PRO\r\n"
        f"Version={ver}\r\n"
        "MinimumRainmeter=4.5.0\r\n"
        "LoadType=Skin\r\n"
        "Load=tbrPRO\\tbrPRO.ini\r\n"
    )
    ini_text = generate_rainmeter_ini(rm_cfg, server_url, api_token)
    font_fname, font_bytes = collect_font_bytes(rm_cfg.get('font_name', 'Segoe UI'))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('RMSKIN.ini', rmskin_ini.encode('utf-8-sig'))
        zf.writestr('Skins/tbrPRO/tbrPRO.ini', ini_text.encode('utf-8-sig'))
        if font_fname and font_bytes:
            zf.writestr(f'Skins/tbrPRO/@Resources/Fonts/{font_fname}', font_bytes)

    zip_bytes = buf.getvalue()
    # Обязательный 16-байтный бинарный футер Rainmeter: 8b size (LE) + 1b flags + 7b "RMSKIN\0"
    footer = struct.pack('<Q', len(zip_bytes)) + b'\x00' + b'RMSKIN\x00'
    return zip_bytes + footer, f"tbrPRO_{ver}.rmskin"
