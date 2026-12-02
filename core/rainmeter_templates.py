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
