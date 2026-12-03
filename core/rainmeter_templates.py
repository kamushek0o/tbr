# core/rainmeter_templates.py


def wp_child(name, key, default_val='0.0', max_val=None):
    lines = [
        f"[{name}]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]",
        f"RegExp=(?m)^{key}=([^\\r\\n]*)", "StringIndex=1", "StringIndex2=1",
        f'Substitute="":"{default_val}"', "Group=DesktopData",
    ]
    if max_val is not None:
        lines += ["MinValue=0", f"MaxValue={max_val}"]
    return lines


def build_chart1_block(c, sp_suf, cap_def, unit_lbl, up_rgb, dl_rgb, y, line_h):
    max_num = max(0.1, float(cap_def or 100.0))
    lines = (
        wp_child("MeasureUp", f"up_{sp_suf}", "0.0", max_val=max_num)
        + wp_child("MeasureDl", f"dl_{sp_suf}", "0.0", max_val=max_num)
    )
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureUp",
            "X=#Pad#", f"Y={y}", f"Text=UP: %1 {unit_lbl}", f"FontColor={up_rgb},255", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureDl",
            "X=(#SkinW#-#Pad#)", f"Y={y}", "StringAlign=Right", f"Text=DL: %1 {unit_lbl}", f"FontColor={dl_rgb},255",
        ]
        y += line_h + 6

    if c.get('show_graph', True):
        gh = int(c.get('graph_height', 56))
        lines += [
            "[MeterGraphBg]", "Meter=Shape", "X=#Pad#", f"Y={y}",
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
        lines += ["X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]
        y += gh + 8

    return lines, y


def build_chart2_block(c, skin_w, pad, fs, small_h, y):
    if not c.get('show_24h_bars', True):
        return [], y
    plot_w = skin_w - pad * 2
    slot_w = max(6, plot_w // 24)
    bar_w = max(4, slot_w - 2)
    h24 = int(c.get('graph_24h_height', 40))

    lines = wp_child("MeasureHMax", "h_max_gb", "0.0") + [
        "[Meter24hLabel]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureHMax", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        "Text=Отдача за 24 часа (пик %1 GiB/ч)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}"
    ]
    y += small_h + 4
    for i in range(24):
        lines += wp_child(f"MeasureH{i}", f"h{i}", "0.0", max_val=100.0) + [
            f"[MeterH{i}]", "Meter=Bar", f"MeasureName=MeasureH{i}",
            f"X={pad + i * slot_w}", f"Y={y}",
            f"W={bar_w}", f"H={h24}", "BarOrientation=Vertical", "BarColor=#Bar24hCol#", "SolidColor=255,255,255,22"
        ]
    y += h24 + 8
    return lines, y


def build_chart3_block(c, fs, small_h, line_h, cap_mbps, y):
    lines = []
    if c.get('show_channel_bar', True):
        lines += wp_child("MeasureChanPct", "channel_pct", "0.0", max_val=100.0) + [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            f"Text=Канал: %1% (потолок {int(cap_mbps)} Мбит/с)", "FontColor=#MutCol#", f"FontSize={max(8, fs - 1)}",
        ]
        y += small_h + 3
        lines += [
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=5",
            "BarOrientation=Horizontal", "BarColor=#AccCol#", "SolidColor=255,255,255,30",
        ]
        y += 5 + 7

    if c.get('show_disk', True):
        lines += (
            wp_child("MeasureDiskPath", "disk_path", "-")
            + wp_child("MeasureDiskFree", "disk_free_gb", "0.0")
            + wp_child("MeasureDiskUsed", "disk_used_pct", "0.0", max_val=100.0)
            + [
                "[MeterDisk]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree", "MeasureName3=MeasureDiskUsed",
                "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                "Text=Диск %1 своб. %2 GiB (%3% занято)", "FontColor=230,126,34,255",
            ]
        )
        y += line_h + 3
        lines += [
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsed", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=4",
            "BarOrientation=Horizontal", "BarColor=230,126,34,255", "SolidColor=255,255,255,25",
        ]
        y += 4 + 7
    return lines, y


def build_chart4_block(c, fs, small_h, y):
    if not c.get('show_top5', True):
        return [], y
    grp_lbl = {'trackers': 'по трекерам', 'tags': 'по тегам'}.get(c.get('top_group_by', 'torrents'), 'по раздачам')
    lines = wp_child("MeasureTopTotal", "top_total_gb", "0.0") + [
        "[MeterTopTitle]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureTopTotal", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
        f"Text=Топ-5 ({grp_lbl}, всего %1 GiB)", "FontColor=#AccCol#", f"FontSize={max(8, fs - 1)}", "FontWeight=700"
    ]
    y += small_h + 5

    for i in range(1, 6):
        lines += (
            wp_child(f"MeasureTop{i}Name", f"top{i}_name", "-")
            + wp_child(f"MeasureTop{i}Gb", f"top{i}_gb", "0.0")
            + wp_child(f"MeasureTop{i}Pct", f"top{i}_pct", "0.0", max_val=100.0)
            + [
                f"[MeterTop{i}Txt]", "Meter=String", "MeterStyle=StyleText",
                f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Gb", f"MeasureName3=MeasureTop{i}Pct",
                "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
                f"Text={i}. %1 — %2 GiB (%3%)", f"FontSize={max(8, fs - 1)}", "FontColor=#TxtCol#",
            ]
        )
        y += small_h + 3
        lines += [
            f"[MeterTop{i}Bar]", "Meter=Bar", f"MeasureName=MeasureTop{i}Pct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=3",
            "BarOrientation=Horizontal", "BarColor=#TopBarCol#", "SolidColor=255,255,255,22",
        ]
        y += 3 + 5

    lines += (
        wp_child("MeasureOtherGb", "other_gb", "0.0")
        + wp_child("MeasureOtherPct", "other_pct", "0.0", max_val=100.0)
        + [
            "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureOtherGb", "MeasureName2=MeasureOtherPct",
            "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "ClipString=1",
            "Text=Остальные — %1 GiB (%2%)", f"FontSize={max(8, fs - 1)}", "FontColor=#MutCol#",
        ]
    )
    y += small_h + 3
    lines += [
        "[MeterOtherBar]", "Meter=Bar", "MeasureName=MeasureOtherPct", "X=#Pad#", f"Y={y}", "W=(#SkinW#-#Pad#*2)", "H=3",
        "BarOrientation=Horizontal", "BarColor=149,165,166,200", "SolidColor=255,255,255,20",
    ]
    y += 3 + 5
    return lines, y
