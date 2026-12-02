Нашли сразу **две жирные причины** — одна убивала данные, вторая бесконечно тянула виджет вниз:

1. **Почему ничего не показывало (`waiting`, все нули):**  
   `ParseKV.lua` сохранялся в кодировке `utf-8-sig` (с BOM-меткой `\xef\xbb\xbf`). Встроенный в Rainmeter движок **Lua 5.1 не переваривает UTF-8 BOM** и падает при загрузке скрипта ещё до вызова `Parse()` — поэтому ни одна переменная не обновлялась. Плюс в дефолтных переменных не хватало `top_total_gb=0.0` (отсюда буквальное `#top_total_gb#` в заголовке Топ-5).
2. **Почему виджет рос в высоту:**  
   `[MeterBg]` рисовал `Rectangle 0,0,#SkinW#,(#CURRENTCONFIGHEIGHT#)` со `StrokeWidth 1`, а в Rainmeter обводка `StrokeWidth 1` увеличивает bounding box фигуры на +1..2 px — на следующем тике `#CURRENTCONFIGHEIGHT#` становился больше, `MeterBg` снова растягивался, и так до бесконечности. Плюс `[MeterBottomPad]` имел `Y=#Pad#` вместо `Y=#Pad#R`.

### План
1. `core/rainmeter_templates.py` — добавить `top_total_gb=0.0` в `build_default_vars` и `Update()`-заглушку в `PARSE_KV_LUA`.
2. `core/rainmeter_gen.py` — писать `ParseKV.lua` строго в чистом `utf-8` **без BOM** (и локально, и в `.rmskin`); перевести `[MeterBottomPad]` на `Y=#Pad#R` и привязать `[MeterBg]` к `[MeasureSkinH]` (`Max(60, [MeterBottomPad:Y])`) с отступом под `StrokeWidth 1` вместо `#CURRENTCONFIGHEIGHT#`; добавить `CodePage=65001` и обработчики HTTP/RegExp-ошибок в `[MeasureWeb]`.
3. `core/tuner_engine.py` — сократить задержку первого тика с `3с` до `0.5с`, чтобы RAM-снимок для виджета появлялся сразу после запуска сервера.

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


def build_chart1_histogram(c, sp_suf):
    lines = [
        "[MeasureUp]", "Measure=Calc", f"Formula=#up_{sp_suf}#", "MinValue=0",
        f"MaxValue=#channel_cap_{sp_suf}#", "DynamicVariables=1", "Group=DesktopData",
        "[MeasureDl]", "Measure=Calc", f"Formula=#dl_{sp_suf}#", "MinValue=0",
        f"MaxValue=#channel_cap_{sp_suf}#", "DynamicVariables=1", "Group=DesktopData",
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
            "Text=Канал: #channel_pct#% (потолок #channel_cap_mbps# Мбит/с)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1",
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", "Y=3R", "W=(#SkinW#-#Pad#*2)", "H=5",
            "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]
    if c.get('show_disk', True):
        lines += [
            "[MeasureDiskUsed]", "Measure=Calc", "Formula=#disk_used_pct#", "MinValue=0", "MaxValue=100", "DynamicVariables=1", "Group=DesktopData",
            "[MeterDisk]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R",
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
        "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=4R", "W=(#SkinW#-#Pad#*2)",
        "Text=Остальные — #other_gb# GiB (#other_pct#%)", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#", "DynamicVariables=1",
        "[MeterOtherBar]", "Meter=Bar", "MeasureName=MeasureOtherPct", "X=#Pad#", "Y=2R", "W=(#SkinW#-#Pad#*2)", "H=3",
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

    lines += build_chart1_histogram(c, sp_suf)
    lines += build_chart2_24h_bars(c, w, pad, fs)
    if layout != 'compact':
        lines += build_chart3_gauges(c, fs)
        if c.get('show_tuner', True):
            lines += ["[MeterTuner]", "Meter=String", "MeterStyle=StyleText", "X=#Pad#", "Y=6R", "Text=Тюнер: #tuner_mode_name# (#tuner_slots# слотов)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}", "DynamicVariables=1"]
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

#### `core/tuner_engine.py`
```python
# core/tuner_engine.py
import json
import time
import threading
from utils.config import cfg
from utils.helpers import write_log, write_error_log
from core.qb_api import (
    detect_qbittorrent_port, check_qb_api_alive, get_live_torrent_info,
    get_transfer_info, get_qb_preferences, set_qb_preferences
)
from core.tuner_db import (
    ALLOWED_PREFS_KEYS, get_tuner_state, update_tuner_state,
    get_tuner_profiles_map, list_switch_rules, add_tuner_history
)
from core.tuner_telemetry import telemetry_collector
from core.tuner_switcher import auto_switch_engine
from core.desktop_snapshot import update_desktop_snapshot


def _pct_to_bps(pct, max_chan_bps):
    p = max(0, int(pct or 0))
    if p <= 0 or p >= 100:
        return 0
    return max(1024, int(max_chan_bps * (p / 100.0)))


def _compute_derived_limits(max_up, prof, max_chan_bps, squeezed=False, act_up_val=None, baseline=None):
    mu = max(int(prof.get('max_uploads_min', 4)), min(int(prof.get('max_uploads_max', 150)), int(max_up)))
    if prof.get('per_torrent_up_auto', True):
        pt_up = max(int(prof.get('per_torrent_up_min', 2)), min(int(prof.get('per_torrent_up_max', 40)), int(round(mu * 0.28))))
    else:
        pt_up = int(prof.get('per_torrent_up_max', 15))

    if prof.get('max_connec_auto', True):
        mc = max(int(prof.get('max_connec_min', 16)), min(int(prof.get('max_connec_max', 600)), mu * 4))
    else:
        mc = int(prof.get('max_connec_max', 200))

    pt_con = max(int(prof.get('per_torrent_connec_min', 8)), min(int(prof.get('per_torrent_connec_max', 150)), int(round(mc * 0.22))))

    if squeezed and prof.get('squeeze_enabled'):
        up_lim = _pct_to_bps(prof.get('squeeze_up_pct', 40), max_chan_bps)
        dl_lim = _pct_to_bps(prof.get('squeeze_dl_pct', 40), max_chan_bps)
    else:
        up_lim = _pct_to_bps(prof.get('up_limit_pct', 0), max_chan_bps)
        dl_lim = _pct_to_bps(prof.get('dl_limit_pct', 0), max_chan_bps)

    res = {
        'max_uploads': mu, 'max_uploads_per_torrent': pt_up,
        'max_connec': mc, 'max_connec_per_torrent': pt_con,
        'up_limit': up_lim, 'dl_limit': dl_lim,
    }
    act_mode = prof.get('active_uploads_mode', 'keep')
    if act_mode == 'fixed':
        res['max_active_uploads'] = int(prof.get('active_uploads_min', 10))
    elif act_mode == 'range':
        if act_up_val is not None:
            res['max_active_uploads'] = max(int(prof.get('active_uploads_min', 3)), min(int(prof.get('active_uploads_max', 20)), int(act_up_val)))
        else:
            res['max_active_uploads'] = int(prof.get('active_uploads_max', 15))
    elif baseline and 'max_active_uploads' in baseline:
        res['max_active_uploads'] = int(baseline['max_active_uploads'])
    return res


def _evaluate_guards(prof, tel):
    g = prof.get('guards') or {}
    warn, crit, green = [], False, True

    d = g.get('disk') or {}
    if d.get('enabled'):
        if tel['disk_busy'] >= float(d.get('warn', 80)):
            warn.append(f"Диск {tel['disk_busy']}%")
        if tel['disk_busy'] >= float(d.get('crit', 95)):
            crit = True
        if tel['disk_busy'] > float(d.get('recover', 50)):
            green = False

    c = g.get('cpu') or {}
    if c.get('enabled'):
        if tel['cpu_ext'] >= float(c.get('warn', 70)):
            warn.append(f"Проц {tel['cpu_ext']}%")
        if tel['cpu_ext'] >= 95.0:
            crit = True
        if tel['cpu_ext'] > float(c.get('recover', 45)):
            green = False

    r = g.get('ram') or {}
    if r.get('enabled'):
        if tel['ram_free'] < float(r.get('min_free', 15)):
            warn.append(f"RAM своб. {tel['ram_free']}%")
        if tel['ram_free'] < max(5.0, float(r.get('min_free', 15)) * 0.5):
            crit = True
        if tel['ram_free'] < float(r.get('recover_free', 25)):
            green = False

    n = g.get('net') or {}
    if n.get('enabled'):
        if tel['net_ext_pct'] >= float(n.get('warn_pct', 30)):
            warn.append(f"Сеть {tel['net_ext_pct']}%")
        if tel['net_ext_pct'] > float(n.get('recover_pct', 15)):
            green = False

    return warn, crit, green


class AdaptiveTunerEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._warn_streak = 0
        self._last_step_down_ts = 0.0
        self._last_step_up_ts = 0.0
        self._last_telemetry = {}
        self._last_switch_reason = ''

    def get_live_snapshot(self):
        return {
            'state': get_tuner_state(),
            'telemetry': dict(self._last_telemetry),
            'switch_reason': self._last_switch_reason
        }

    def _capture_baseline_if_needed(self, ip, port, st):
        if st.get('dirty_flag') and st.get('baseline'):
            return st['baseline']
        prefs = get_qb_preferences(ip, port)
        if not prefs:
            return None
        base = {k: int(prefs[k]) for k in ALLOWED_PREFS_KEYS if k in prefs and prefs[k] is not None}
        update_tuner_state(baseline_json=json.dumps(base), dirty_flag=1)
        return base

    def restore_baseline(self, reason='Возврат исходных настроек qB'):
        st = get_tuner_state()
        base = st.get('baseline') or {}
        if not st.get('dirty_flag') or not base:
            update_tuner_state(mode='off', dirty_flag=0, active_rule_id=0, last_reason=reason, current_limits_json='{}')
            return True, 'Исходные настройки qB не требовали отката'

        ip, port = detect_qbittorrent_port(cfg.config)
        if port and check_qb_api_alive(ip, port):
            if set_qb_preferences(ip, port, base):
                update_tuner_state(mode='off', dirty_flag=0, active_rule_id=0, last_reason=reason, current_limits_json=json.dumps(base))
                add_tuner_history('off', 'restore', reason, self._last_telemetry, (st.get('current_limits') or {}).get('max_uploads', 0), base.get('max_uploads', 0))
                write_log('automation', f"Авто-тюнер: {reason}")
                return True, 'Исходные настройки qB восстановлены'
        return False, 'qBittorrent недоступен для восстановления настроек'

    def set_mode(self, new_mode, auto_switch=None, is_manual=True, override_policy=None, clear_override=False):
        with self._lock:
            st = get_tuner_state()
            profiles = get_tuner_profiles_map()
            upd = {}
            if auto_switch is not None:
                upd['auto_switch_enabled'] = 1 if auto_switch else 0
            if clear_override:
                upd['manual_override_until'] = 0
                upd['manual_override_mode'] = ''

            if new_mode == 'off':
                upd.update({'mode': 'off', 'manual_override_until': 0, 'manual_override_mode': '', 'active_rule_id': 0})
                update_tuner_state(**upd)
                return self.restore_baseline('Выключен пользователем')

            if new_mode not in profiles:
                return False, 'Профиль не найден'

            if is_manual and (upd.get('auto_switch_enabled', st.get('auto_switch_enabled'))):
                pol = override_policy or st.get('manual_override_policy') or '2h'
                upd['manual_override_policy'] = pol
                upd['manual_override_mode'] = new_mode
                upd['manual_override_until'] = (time.time() + 7200) if pol == '2h' else 0
                auto_switch_engine.mark_manual_override(st.get('active_rule_id', 0))

            p_obj = profiles[new_mode]
            upd['mode'] = new_mode
            upd['current_limits_json'] = '{}'
            upd['last_reason'] = f"Профиль «{p_obj['icon']} {p_obj['name']}»"
            update_tuner_state(**upd)
            self._warn_streak = 0
            return True, f"Активный профиль: {p_obj['name']}"

    def _apply_if_changed(self, ip, port, cur_limits, new_limits, mode, ev_type, reason):
        if not any(cur_limits.get(k) != v for k, v in new_limits.items()):
            return False
        if set_qb_preferences(ip, port, new_limits):
            old_slots = cur_limits.get('max_uploads', 0)
            new_slots = new_limits.get('max_uploads', 0)
            update_tuner_state(current_limits_json=json.dumps(new_limits), last_action_ts=time.time(), last_reason=reason)
            add_tuner_history(mode, ev_type, reason, self._last_telemetry, old_slots, new_slots)
            write_log('automation', f"Авто-тюнер [{mode}] {ev_type}: {reason} (слоты {old_slots}->{new_slots})")
            return True
        return False

    def _tick(self):
        ip, port = detect_qbittorrent_port(cfg.config)
        qb_up = check_qb_api_alive(ip, port) if port else False
        live = get_live_torrent_info(ip, port) if qb_up else {}
        tr = get_transfer_info(ip, port) if qb_up else {}
        st = get_tuner_state()
        profiles = get_tuner_profiles_map()
        mode = st.get('mode')
        if mode != 'off' and mode not in profiles:
            mode = st.get('default_profile_id') or next(iter(profiles.keys()), 'off')

        prof_obj = profiles.get(mode) or profiles.get(st.get('default_profile_id', 'performance')) or {}
        prof = prof_obj.get('config', {})
        target_disk = prof.get('guards', {}).get('disk', {}).get('target_disk', '')
        cur_slots = int((st.get('current_limits') or {}).get('max_uploads') or (st.get('baseline') or {}).get('max_uploads') or 20)

        tel = telemetry_collector.collect(live, tr, cur_slots, target_disk=target_disk)
        self._last_telemetry = tel
        try:
            top_grp = json.loads(cfg.get('Rainmeter_Config_JSON', '{}') or '{}').get('top_group_by', 'torrents')
        except Exception:
            top_grp = 'torrents'
        update_desktop_snapshot(live, tr, tel, st, profiles, qb_up, port, top_group_by=top_grp)

        if not qb_up:
            return
        if st.get('mode') == 'off':
            if st.get('dirty_flag'):
                self.restore_baseline('Восстановление исходных настроек qB')
            return
        if time.time() < cfg.getint('Panic_Active_Until', 0):
            update_tuner_state(last_reason='Пауза: активен Panic Killswitch')
            return

        base = self._capture_baseline_if_needed(ip, port, st)
        if base is None:
            return

        if st.get('auto_switch_enabled'):
            rules = list_switch_rules()
            sw_pid, sw_reason, _, win_rid = auto_switch_engine.evaluate(st, rules, profiles, tel)
            self._last_switch_reason = sw_reason
            if sw_pid in profiles and sw_pid != mode:
                mode = sw_pid
                prof = profiles[mode]['config']
                update_tuner_state(mode=mode, active_rule_id=win_rid, current_limits_json='{}', last_reason=sw_reason)
                add_tuner_history(profiles[mode]['name'], 'auto_switch', sw_reason, tel, cur_slots, cur_slots)
                self._warn_streak = 0
                st['current_limits'] = {}
            elif win_rid != st.get('active_rule_id'):
                update_tuner_state(active_rule_id=win_rid)
        else:
            self._last_switch_reason = ''

        if prof.get('yield_to_turtle', True) and tr.get('use_alt_speed_limits'):
            update_tuner_state(last_reason='Не мешает ручному лимиту скорости в qB')
            return

        cur_limits = st.get('current_limits') or {}
        p_label = profiles.get(mode, {}).get('name', mode)
        if not cur_limits:
            init_lim = _compute_derived_limits(prof.get('max_uploads_start', 25), prof, tel['max_channel_bps'], baseline=base)
            self._apply_if_changed(ip, port, {}, init_lim, p_label, 'start', f"Включён профиль «{p_label}»")
            return

        now = time.time()
        poll_sec = max(2, min(30, int(st.get('poll_interval_sec') or 3)))
        req_streak = 3 if poll_sec <= 4 else 2
        warn_list, is_crit, all_green = _evaluate_guards(prof, tel)
        self._warn_streak = (self._warn_streak + 1) if warn_list else 0

        if self._warn_streak >= req_streak and (now - self._last_step_down_ts) >= 18.0:
            self._last_step_down_ts = now
            old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
            step_d = max(5, int(round(old_mu * 0.2)))
            new_mu = max(int(prof.get('max_uploads_min', 4)), old_mu - step_d)
            act_up = cur_limits.get('max_active_uploads')
            if is_crit and prof.get('active_uploads_mode') == 'range' and act_up is not None:
                act_up = max(int(prof.get('active_uploads_min', 3)), int(act_up) - 2)
            new_lim = _compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=True, act_up_val=act_up, baseline=base)
            cd = max(20, int(prof.get('cooldown_sec', 150)))
            update_tuner_state(cooldown_until=now + cd)
            self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_down', f"Защита: {', '.join(warn_list)}")
            return

        if (now - self._last_step_up_ts) >= 90.0 and now >= float(st.get('cooldown_until') or 0):
            if all_green and tel['channel_pct'] < float(prof.get('channel_target_min', 80)) and tel['slots_fill_pct'] >= 75.0:
                self._last_step_up_ts = now
                old_mu = int(cur_limits.get('max_uploads', prof.get('max_uploads_start', 20)))
                step_u = max(1, int(prof.get('step_up_size', 4)))
                new_mu = min(int(prof.get('max_uploads_max', 150)), old_mu + step_u)
                act_up = cur_limits.get('max_active_uploads')
                if prof.get('active_uploads_mode') == 'range' and act_up is not None:
                    act_up = min(int(prof.get('active_uploads_max', 15)), int(act_up) + 1)
                new_lim = _compute_derived_limits(new_mu, prof, tel['max_channel_bps'], squeezed=False, act_up_val=act_up, baseline=base)
                self._apply_if_changed(ip, port, cur_limits, new_lim, p_label, 'step_up', f"Разгон (канал {tel['channel_pct']}%, пиры {tel['slots_fill_pct']}%)")

    def start(self):
        if self._running:
            return
        self._running = True

        def loop():
            time.sleep(0.5)
            st = get_tuner_state()
            if st.get('dirty_flag') and st.get('mode') == 'off':
                self.restore_baseline('Восстановление исходных настроек при старте tbr')
            while self._running:
                try:
                    self._tick()
                except Exception as e:
                    write_error_log("AdaptiveTunerEngine tick", e)
                poll_sec = max(2, min(30, int(get_tuner_state().get('poll_interval_sec') or 3)))
                for _ in range(poll_sec):
                    if not self._running:
                        return
                    time.sleep(1)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop_and_restore(self):
        self._running = False
        st = get_tuner_state()
        if st.get('dirty_flag'):
            self.restore_baseline('Штатный откат при выходе tbr')


tuner_engine = AdaptiveTunerEngine()
```

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, проверяй `python v`, перезапускай `tbr` и снова жми **«⚡ Установить в Rainmeter»** (важно, чтобы перезаписались оба файла — и `tbrPRO.ini`, и `ParseKV.lua` без BOM). Если что-то в виджете всё равно не подтянется — глянь в Rainmeter `ПКМ по виджету -> Rainmeter -> Лог (About -> Log)` и скинь пару строчек, добьём! 🚀