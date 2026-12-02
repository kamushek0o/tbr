Глянул на логи Rainmeter — теперь всё как на ладони! В `02:34` у тебя были **обе** ошибки, которые стопорили виджет, а в `02:41:18` ты как раз рефрешнул скин:

1. **`Formula: Extra operation in key "MaxValue" in [MeasureUp]` / `[MeasureDl]`** — `MaxValue=#channel_cap_mbs#` на `Calc`-межере в Rainmeter 4.5 конфликтовало с `DynamicVariables=1` при старте (до получения данных переменная в `MaxValue` воспринималась формульным парсером криво и спамила каждую секунду).  
   **Лечение:** пишем в `MaxValue` готовое число напрямую (например, `MaxValue=11.92`), без `#...#`!
2. **`[MeasureWeb] RegExp matching error (-1)`** + **`ParseKV.lua` с UTF-8 BOM** — если Lua-скрипт не завёлся или `WebParser` поймал сбой на старте, переменные не заполняются, всё остаётся на нулях. Плюс добавим `ClipString=1` и ширину `W=(#SkinW#-#Pad#*2)` ко всем строковым метерам, чтобы ни одна длинная строка не перенеслась на вторую строчку и не сбила расчёт высоты.

### План
1. `core/rainmeter_templates.py` — передать `cap_def` в `build_chart1_histogram()` и поставить `MaxValue={cap_def}` числом; добавить `W=(#SkinW#-#Pad#*2)` и `ClipString=1` на все строковые метеры графиков 2–4, чтобы строки не распирали виджет.
2. `core/rainmeter_gen.py` — прокинуть `cap_def` в `build_chart1_histogram()`, убедиться что `ParseKV.lua` пишется строго в `utf-8` **без BOM**, а `[MeterBg]` жёстко привязан к `[MeasureSkinH]` (`[MeterBottomPad:Y]`) вместо `#CURRENTCONFIGHEIGHT#`.

---

#### `core/rainmeter_templates.py`
```python
# core/rainmeter_templates.py

PARSE_KV_LUA = """function Initialize()
    msWeb = SKIN:GetMeasure('MeasureWeb')
end

function Update()
    return 0
end

function Parse()
    if not msWeb then msWeb = SKIN:GetMeasure('MeasureWeb') end
    if not msWeb then return end
    local raw = msWeb:GetStringValue()
    if not raw or raw == '' then return end
    for line in raw:gmatch('[^\\r\\n]+') do
        local k, v = line:match('^%s*([^=%s]+)%s*=(.*)$')
        if k and v then
            SKIN:Bang('!SetVariable', k, v)
        end
    end
    SKIN:Bang('!UpdateMeasureGroup', 'DesktopData')
    SKIN:Bang('!UpdateMeter', '*')
    SKIN:Bang('!Redraw')
end
"""


def build_default_vars(cap_def, sp_suf):
    v = [
        "qb_status=waiting",
        "up_mbs=0.0", "dl_mbs=0.0", "up_mbps=0.0", "dl_mbps=0.0",
        f"channel_cap_{sp_suf}={cap_def}",
        "channel_pct=0.0", "disk_path=—", "disk_free_gb=0.0", "disk_used_pct=0.0",
        "tuner_mode_name=Выключен", "tuner_slots=0", "alert_text=Ожидание...",
        "h_max_gb=0.0", "top_total_gb=0.0", "other_gb=0.0", "other_pct=0.0",
    ]
    for i in range(24):
        v.append(f"h{i}=0")
    for i in range(1, 6):
        v.append(f"top{i}_name=—")
        v.append(f"top{i}_gb=0.0")
        v.append(f"top{i}_pct=0.0")
    return v


def build_chart1_histogram(c, sp_suf, cap_def):
    max_num = max(0.1, float(cap_def or 100.0))
    lines = [
        "[MeasureUp]", "Measure=Calc", f"Formula=#up_{sp_suf}#", "MinValue=0",
        f"MaxValue={max_num}", "DynamicVariables=1", "Group=DesktopData",
        "[MeasureDl]", "Measure=Calc", f"Formula=#dl_{sp_suf}#", "MinValue=0",
        f"MaxValue={max_num}", "DynamicVariables=1", "Group=DesktopData",
    ]
    if not c.get('show_graph', True):
        return lines
    lines += [
        "[MeterGraphBg]", "Meter=Shape", "X=#Pad#", "Y=8R",
        "Shape=Rectangle 0,0,(#SkinW#-#Pad#*2),#GraphH#,4 | Fill Color 0,0,0,75 | StrokeWidth 0"
    ]
    if c.get('graph_grid', True):
        lines += [
            "Shape2=Line 0,(#GraphH#*0.25),(#SkinW#-#Pad#*2),(#GraphH#*0.25) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            "Shape3=Line 0,(#GraphH#*0.50),(#SkinW#-#Pad#*2),(#GraphH#*0.50) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            "Shape4=Line 0,(#GraphH#*0.75),(#SkinW#-#Pad#*2),(#GraphH#*0.75) | StrokeWidth 1 | Stroke Color 255,255,255,28",
        ]
    lines += ["[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp"]
    if c.get('graph_mode', 'up_dl') == 'up_dl':
        lines += ["MeasureName2=MeasureDl", "SecondaryColor=#DlGraphCol#", "BothColor=#BothGraphCol#"]
    lines += ["X=0r", "Y=0r", "W=(#SkinW#-#Pad#*2)", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]
    return lines


def build_chart2_24h_bars(c, skin_w, pad, fs):
    if not c.get('show_24h_bars', True):
        return []
    plot_w = skin_w - pad * 2
    slot_w = max(6, plot_w // 24)
    bar_w = max(4, slot_w - 2)
    h24 = int(c.get('graph_24h_height', 42))
    lines = [
        "[Meter24hLabel]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=8R",
        "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        "Text=Отдача за 24 часа (пик #h_max_gb# GiB/ч)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1"
    ]
    for i in range(24):
        lines += [
            f"[MeasureH{i}]", "Measure=Calc", f"Formula=#h{i}#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
            f"[MeterH{i}]", "Meter=Bar", f"MeasureName=MeasureH{i}",
            f"X={pad + i * slot_w}", "Y=0r" if i > 0 else "Y=4R",
            f"W={bar_w}", f"H={h24}", "BarOrientation=Vertical", "BarColor=#Bar24hCol#", "SolidColor=255,255,255,22"
        ]
    return lines


def build_chart3_gauges(c, fs):
    lines = []
    if c.get('show_channel_bar', True):
        lines += [
            "[MeasureChanPct]", "Measure=Calc", "Formula=#channel_pct#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R",
            "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            "Text=Канал: #channel_pct#% (потолок #channel_cap_mbps# Мбит/с)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1",
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=5",
            "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]
    if c.get('show_disk', True):
        lines += [
            "[MeasureDiskUsed]", "Measure=Calc", "Formula=#disk_used_pct#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
            "[MeterDisk]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R",
            "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            "Text=Диск #disk_path# своб. #disk_free_gb# GiB (#disk_used_pct#% занято)", "FontColor=230,126,34,255", "DynamicVariables=1",
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsed", "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=4",
            "BarOrientation=Horizontal", "BarColor=230,126,34,255", "SolidColor=255,255,255,25",
        ]
    return lines


def build_chart4_top5(c, fs):
    if not c.get('show_top5', True):
        return []
    grp_lbl = {'trackers': 'по трекерам', 'tags': 'по тегам'}.get(c.get('top_group_by', 'torrents'), 'по раздачам')
    lines = [
        "[MeterTopTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=8R",
        "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        f"Text=Топ-5 ({grp_lbl}, всего #top_total_gb# GiB)", "FontColor=#AccCol#", f"FontSize={max(8, fs - 1)}", "FontWeight=700", "DynamicVariables=1"
    ]
    for i in range(1, 6):
        lines += [
            f"[MeasureTop{i}Pct]", "Measure=Calc", f"Formula=#top{i}_pct#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
            f"[MeterTop{i}Txt]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=4R", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            f"Text={i}. #top{i}_name# — #top{i}_gb# GiB (#top{i}_pct#%)", f"FontSize={max(8, fs - 1)}", "FontColor=#TxtCol#", "DynamicVariables=1",
            f"[MeterTop{i}Bar]", "Meter=Bar", f"MeasureName=MeasureTop{i}Pct", "X=#Pad#", "Y=2R", "W=(#SkinW#-#Pad#*2)", "H=3",
            "BarOrientation=Horizontal", "BarColor=#TopBarCol#", "SolidColor=255,255,255,22",
        ]
    lines += [
        "[MeasureOtherPct]", "Measure=Calc", "Formula=#other_pct#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
        "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=4R", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        "Text=Остальные — #other_gb# GiB (#other_pct#%)", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#", "DynamicVariables=1",
        "[MeterOtherBar]", "Meter=Bar", f"MeasureName=MeasureOtherPct", "X=#Pad#", "Y=2R", "W=(#SkinW#-#Pad#*2)", "H=3",
        "BarOrientation=Horizontal", "BarColor=149,165,166,200", "SolidColor=255,255,255,20",
    ]
    return lines
```

#### `core/rainmeter_gen.py`
```python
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
    PARSE_KV_LUA, build_default_vars, build_chart1_histogram,
    build_chart2_24h_bars, build_chart3_gauges, build_chart4_top5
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
    cap_def = cap_mbps if is_mbps else round((cap_mbps * 1_000_000) / 8.0 / (1024 * 1024), 2)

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
        f"GraphH={int(c['graph_height'])}", f"ChannelCap={cap_def}", f"channel_cap_mbps={cap_mbps}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"TopBarCol={top_rgb},220",
        f"PollSec={int(c['poll_sec'])}",
    ] + build_default_vars(cap_def, sp_suf)

    lines += [
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=kv",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001",
        "UpdateRate=#PollSec#",
        "RegExp=(?si)(.*)", "StringIndex=1",
        'FinishAction=[!CommandMeasure MeasureLua "Parse()"]',
        'OnConnectErrorAction=[!SetVariable alert_text "Нет связи с tbr"][!UpdateMeter *][!Redraw]',
        'OnDownloadErrorAction=[!SetVariable alert_text "Ошибка HTTP от tbr"][!UpdateMeter *][!Redraw]',
        'OnRegExpErrorAction=[!SetVariable alert_text "Пустой ответ tbr"][!UpdateMeter *][!Redraw]',
        "", "[MeasureLua]", "Measure=Script", "ScriptFile=#@#ParseKV.lua",
        "", "[MeasureSkinH]", "Measure=Calc", "Formula=Max(60, [MeterBottomPad:Y])", "DynamicVariables=1",
        "", "[StyleText]", "FontFace=#FontName#", "FontSize=#FontSize#", "FontColor=#TxtCol#", "AntiAlias=1",
        "", "[MeterBg]", "Meter=Shape", "X=0", "Y=0",
        "Shape=Rectangle 1,1,(#SkinW#-2),([MeasureSkinH]-2),#Radius# | Fill Color #BgCol# | StrokeWidth 1 | Stroke Color 255,255,255,30",
        "DynamicVariables=1",
        "", "[MeterTitle]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=#Pad#",
        f"Text=tbr PRO v{get_app_version()}", "FontColor=#AccCol#", "FontWeight=700", 'LeftMouseUpAction=["#ServerURL#"]',
    ]

    if c.get('show_qb_status', True) and layout != 'compact':
        lines += ["[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText", "X=(#SkinW#-#Pad#)", "Y=#Pad#", "StringAlign=Right", "Text=#qb_status# (#alert_text#)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1"]
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=8R", f"Text=UP: #up_{sp_suf}# {unit_lbl}", f"FontColor={_rgb_str(up_t)},255", "FontWeight=700", "DynamicVariables=1",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "X=(#SkinW#-#Pad#)", "Y=0r", "StringAlign=Right", f"Text=DL: #dl_{sp_suf}# {unit_lbl}", f"FontColor={_rgb_str(dl_t)},255", "DynamicVariables=1",
        ]

    lines += build_chart1_histogram(c, sp_suf, cap_def)
    lines += build_chart2_24h_bars(c, w, pad, fs)
    if layout != 'compact':
        lines += build_chart3_gauges(c, fs)
        if c.get('show_tuner', True):
            lines += ["[MeterTuner]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R", "W=(#SkinW#-#Pad#*2)", "ClipString=1", "Text=Тюнер: #tuner_mode_name# (#tuner_slots# слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1"]
    elif c.get('show_disk', True):
        lines += build_chart3_gauges({'show_channel_bar': False, 'show_disk': True}, fs)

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
    res_dir = os.path.join(skin_dir, '@Resources')
    os.makedirs(res_dir, exist_ok=True)
    ensure_skin_fonts(skin_dir, rm_cfg.get('font_name', 'Segoe UI'))

    # Lua 5.1 в Rainmeter падает на UTF-8 BOM, поэтому пишем строго без BOM
    lua_path = os.path.join(res_dir, 'ParseKV.lua')
    lua_tmp = lua_path + '.tmp'
    with open(lua_tmp, 'wb') as f:
        f.write(PARSE_KV_LUA.encode('utf-8'))
    os.replace(lua_tmp, lua_path)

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
        zf.writestr('Skins/tbrPRO/@Resources/ParseKV.lua', PARSE_KV_LUA.encode('utf-8'))
        if font_fname and font_bytes:
            zf.writestr(f'Skins/tbrPRO/@Resources/Fonts/{font_fname}', font_bytes)

    zip_bytes = buf.getvalue()
    footer = struct.pack('<Q', len(zip_bytes)) + b'\x00' + b'RMSKIN\x00'
    return zip_bytes + footer, f"tbrPRO_{ver}.rmskin"
```

---

Применяй через `python apply_patch.py`, перезапусти `tbr` и нажми **«⚡ Установить в Rainmeter»**.  
Если после этого в окне отладки Rainmeter вдруг снова появится `RegExp matching error (-1)` — открой в браузере `http://127.0.0.1:5000/api/widget/desktop?format=kv` и скажи, что именно он отдал, сразу добьём! 🚀