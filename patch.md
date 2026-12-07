Опа, классический прикол **Rainmeter `WebParser`**!  
Когда у дочерней меры (`URL=[MeasureWeb]`) задан свой `RegExp=(?m)^key=([^\r\n]*)`, Rainmeter в `StringIndex=1` берёт группу 1 у родителя (`[MeasureWeb]`), а из собственного `RegExp` возвращает **группу 0 целиком** (`up_mbps=81.2` вместо `81.2`)!  
Из-за этого:
- Везде вылезли префиксы `key=` и поехали наезжать друг на друга строки;
- Все графики и прогресс-бары (`MeterGraph`, `24ч`, `Канал`, `Диск`, `Топ-10`) стали **пустыми (0%)**, потому что строка `"channel_pct=83.6"` для Rainmeter не число, а текст!

### План
1. В `wp_child()` добавляем `RegExpSubstitute=1` и `Substitute="^{key}=":"","^$":"{default_val}"` — срезает `key=` ровно в начале строки до расчёта баров и графиков.
2. В `build_header_block()` ограничиваем ширину `MeterTitle` (`W=...`, `ClipString=1`), чтобы заголовок никогда не налезал на статус `qB`.
3. После наката в веб-морде жмёшь **«⚡ Установить в Rainmeter»** (скин перегенерируется и сразу подхватит цифры и графики).

*(Если ты ещё не запускал `python refactor_core.py` — сначала прогони его, затем накатывай этот патч в `core/rainmeter/rainmeter_templates.py`.)*

---

#### `core/rainmeter/rainmeter_templates.py`
```python
# core/rainmeter/rainmeter_templates.py


def wp_child(name, key, default_val='0.0', max_val=None):
    lines = [
        f"[{name}]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]",
        f"RegExp=(?m)^{key}=([^\\r\\n]*)", "StringIndex=1",
        "RegExpSubstitute=1",
        f'Substitute="^{key}=":"","^$":"{default_val}"',
        "Group=DesktopData",
    ]
    if max_val is not None:
        lines += ["MinValue=0", f"MaxValue={max_val}"]
    return lines


def build_header_block(c, layout, col_x, col_w, y, fs_title, fs_small, app_version):
    has_st = bool(c.get('show_qb_status', True) and layout != 'compact')
    title_w = max(80, col_w - 95) if has_st else col_w
    lines = [
        "[MeterTitle]", "Meter=String", "MeterStyle=StyleText",
        f"X={col_x}", f"Y={y}", f"W={title_w}", "ClipString=1",
        f"Text=tbr PRO v{app_version}", "FontColor=#AccCol#", f"FontSize={fs_title}", "FontWeight=800",
        'LeftMouseUpAction=["#ServerURL#"]',
    ]
    if has_st:
        rx = col_x + col_w
        lines += (
            wp_child("MeasureQbStatus", "qb_status", "waiting")
            + wp_child("MeasureAlertText", "alert_text", "Ожидание...")
            + [
                "[MeterQbStatus]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureQbStatus", "MeasureName2=MeasureAlertText",
                f"X={rx}", f"Y={y}", "StringAlign=Right",
                "Text=%1 (%2)", "FontColor=#MutCol#", f"FontSize={fs_small}",
                "[MeterQbErr]", "Meter=String", "MeterStyle=StyleText",
                f"X={rx}", f"Y={y}", "StringAlign=Right",
                "Text=offline", "FontColor=#MutCol#", f"FontSize={fs_small}", "Hidden=1",
            ]
        )
    y += fs_title + 10
    return lines, y


def build_speed_hist_block(c, col_x, col_w, y, fs_val, fs_small, cap_def, sp_key, unit_lbl, up_rgb, dl_rgb):
    max_num = max(0.1, float(cap_def or 100.0))
    gh = int(c.get('graph_height', 56))
    rx = col_x + col_w

    lines = (
        wp_child("MeasureUp", f"up_{sp_key}", "0.0", max_val=max_num)
        + wp_child("MeasureDl", f"dl_{sp_key}", "0.0", max_val=max_num)
    )
    if c.get('show_speed', True):
        lines += [
            "[MeterUp]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureUp",
            f"X={col_x}", f"Y={y}", f"Text=UP: %1 {unit_lbl}", f"FontColor={up_rgb},255", f"FontSize={fs_val}", "FontWeight=700",
            "[MeterDl]", "Meter=String", "MeterStyle=StyleText", "MeasureName=MeasureDl",
            f"X={rx}", f"Y={y}", "StringAlign=Right", f"Text=DL: %1 {unit_lbl}", f"FontColor={dl_rgb},255", f"FontSize={fs_val}",
        ]
        y += fs_val + 8

    if c.get('show_graph', True):
        lines += [
            "[MeterGraphBg]", "Meter=Shape", f"X={col_x}", f"Y={y}",
            f"Shape=Rectangle 0,0,{col_w},#GraphH#,4 | Fill Color 0,0,0,75 | StrokeWidth 0"
        ]
        if c.get('graph_grid', True):
            lines += [
                f"Shape2=Line 0,(#GraphH#*0.25),{col_w},(#GraphH#*0.25) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                f"Shape3=Line 0,(#GraphH#*0.50),{col_w},(#GraphH#*0.50) | StrokeWidth 1 | Stroke Color 255,255,255,28",
                f"Shape4=Line 0,(#GraphH#*0.75),{col_w},(#GraphH#*0.75) | StrokeWidth 1 | Stroke Color 255,255,255,28",
            ]
        lines += ["[MeterGraph]", "Meter=Histogram", "MeasureName=MeasureUp"]
        if c.get('graph_mode', 'up_dl') == 'up_dl':
            lines += ["MeasureName2=MeasureDl", "SecondaryColor=#DlGraphCol#", "BothColor=#BothGraphCol#"]
        lines += [f"X={col_x}", f"Y={y}", f"W={col_w}", "H=#GraphH#", "AutoScale=0", "PrimaryColor=#UpGraphCol#", "AntiAlias=1"]
        y += gh + 10

    return lines, y


def build_bars_24h_block(c, col_x, col_w, y, fs_small):
    if not c.get('show_24h_bars', True):
        return [], y
    slot_w = max(4, col_w // 24)
    bar_w = max(3, slot_w - 2)
    h24 = int(c.get('graph_24h_height', 40))
    sc_lbl = ' (log)' if c.get('scale_24h') == 'log10' else ''

    lines = wp_child("MeasureHMax", "h_max_gb", "0.0") + [
        "[Meter24hLabel]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureHMax", f"X={col_x}", f"Y={y}", f"W={col_w}", "ClipString=1",
        f"Text=Отдача за 24ч (пик %1 GiB/ч{sc_lbl})", "FontColor=#MutCol#", f"FontSize={fs_small}"
    ]
    y += fs_small + 6
    for i in range(24):
        lines += wp_child(f"MeasureH{i}", f"h{i}", "0.0", max_val=100.0) + [
            f"[MeterH{i}]", "Meter=Bar", f"MeasureName=MeasureH{i}",
            f"X={col_x + i * slot_w}", f"Y={y}",
            f"W={bar_w}", f"H={h24}", "BarOrientation=Vertical", "BarColor=#Bar24hCol#", "SolidColor=255,255,255,22"
        ]
    y += h24 + 10
    return lines, y


def build_gauges_block(c, col_x, col_w, y, fs_small, fs_title, cap_mbps):
    bar_h = max(3, min(14, int(c.get('bar_thickness', 5) or 5)))
    lines = []

    if c.get('show_channel_bar', True):
        lines += wp_child("MeasureChanPct", "channel_pct", "0.0", max_val=100.0) + [
            "[MeterChanLabel]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureChanPct", f"X={col_x}", f"Y={y}", f"W={col_w}", "ClipString=1",
            f"Text=Канал: %1% (потолок {int(cap_mbps)} Мбит/с)", "FontColor=#MutCol#", f"FontSize={fs_small}",
        ]
        y += fs_small + 4
        lines += [
            "[MeterChanBar]", "Meter=Bar", "MeasureName=MeasureChanPct", f"X={col_x}", f"Y={y}", f"W={col_w}", f"H={bar_h}",
            "BarOrientation=Horizontal", "BarColor=#ChanBarCol#", "SolidColor=255,255,255,30",
        ]
        y += bar_h + 8

    if c.get('show_disk', True):
        lines += (
            wp_child("MeasureDiskPath", "disk_path", "-")
            + wp_child("MeasureDiskFree", "disk_free_gb", "0.0")
            + wp_child("MeasureDiskUsed", "disk_used_pct", "0.0", max_val=100.0)
            + [
                "[MeterDisk]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureDiskPath", "MeasureName2=MeasureDiskFree", "MeasureName3=MeasureDiskUsed",
                f"X={col_x}", f"Y={y}", f"W={col_w}", "ClipString=1",
                "Text=Диск %1 своб. %2 GiB (%3% занято)", "FontColor=#DiskBarCol#", f"FontSize={fs_small}",
            ]
        )
        y += fs_small + 4
        lines += [
            "[MeterDiskBar]", "Meter=Bar", "MeasureName=MeasureDiskUsed", f"X={col_x}", f"Y={y}", f"W={col_w}", f"H={bar_h}",
            "BarOrientation=Horizontal", "BarColor=#DiskBarCol#", "SolidColor=255,255,255,25",
        ]
        y += bar_h + 8
    return lines, y


def build_tuner_block(c, col_x, col_w, y, fs_small):
    if not c.get('show_tuner', True):
        return [], y
    lines = (
        wp_child("MeasureTunerName", "tuner_mode_name", "Выключен")
        + wp_child("MeasureTunerSlots", "tuner_slots", "0")
        + [
            "[MeterTuner]", "Meter=String", "MeterStyle=StyleText",
            "MeasureName=MeasureTunerName", "MeasureName2=MeasureTunerSlots",
            f"X={col_x}", f"Y={y}", f"W={col_w}", "ClipString=1",
            "Text=Тюнер: %1 (%2 слотов)", "FontColor=#MutCol#", f"FontSize={fs_small}",
        ]
    )
    y += fs_small + 8
    return lines, y


def build_topn_block(c, col_x, col_w, y, fs_small):
    if not c.get('show_top5', True):
        return [], y
    n = max(3, min(10, int(c.get('top_n', 5) or 5)))
    bar_h = max(2, min(10, int(c.get('top_bar_thickness', 3) or 3)))

    grp_lbl = {'trackers': 'по трекерам', 'tags': 'по тегам'}.get(c.get('top_group_by', 'torrents'), 'по раздачам')
    per_lbl = {'1d': 'за день', '7d': 'за 7д', '30d': 'за 30д'}.get(c.get('top_period', 'all'), 'всего')
    sc_lbl = ', log' if c.get('scale_top') == 'log10' else ''

    lines = wp_child("MeasureTopTotal", "top_total_gb", "0.0") + [
        "[MeterTopTitle]", "Meter=String", "MeterStyle=StyleText",
        "MeasureName=MeasureTopTotal", f"X={col_x}", f"Y={y}", f"W={col_w}", "ClipString=1",
        f"Text=Топ-{n} ({grp_lbl}, {per_lbl} %1 GiB{sc_lbl})", "FontColor=#AccCol#", f"FontSize={fs_small}", "FontWeight=700"
    ]
    y += fs_small + 7

    row_step = fs_small + bar_h + 8

    for i in range(1, n + 1):
        txt_y = y
        bar_y = y + fs_small + 3
        lines += (
            wp_child(f"MeasureTop{i}Name", f"top{i}_name", "-")
            + wp_child(f"MeasureTop{i}Gb", f"top{i}_gb", "0.0")
            + wp_child(f"MeasureTop{i}Pct", f"top{i}_pct", "0.0")
            + wp_child(f"MeasureTop{i}Norm", f"top{i}_norm", "0.0", max_val=100.0)
            + [
                f"[MeterTop{i}Txt]", "Meter=String", "MeterStyle=StyleText",
                f"MeasureName=MeasureTop{i}Name", f"MeasureName2=MeasureTop{i}Gb", f"MeasureName3=MeasureTop{i}Pct",
                f"X={col_x}", f"Y={txt_y}", f"W={col_w}", "ClipString=1",
                f"Text={i}. %1 — %2 GiB (%3%)", f"FontSize={fs_small}", "FontColor=#TxtCol#",
                f"[MeterTop{i}Bar]", "Meter=Bar", f"MeasureName=MeasureTop{i}Norm", f"X={col_x}", f"Y={bar_y}", f"W={col_w}", f"H={bar_h}",
                "BarOrientation=Horizontal", "BarColor=#TopBarCol#", "SolidColor=255,255,255,22",
            ]
        )
        y += row_step

    if c.get('show_other', True):
        txt_y = y
        bar_y = y + fs_small + 3
        lines += (
            wp_child("MeasureOtherGb", "other_gb", "0.0")
            + wp_child("MeasureOtherPct", "other_pct", "0.0")
            + wp_child("MeasureOtherNorm", "other_norm", "0.0", max_val=100.0)
            + [
                "[MeterOtherTxt]", "Meter=String", "MeterStyle=StyleText",
                "MeasureName=MeasureOtherGb", "MeasureName2=MeasureOtherPct",
                f"X={col_x}", f"Y={txt_y}", f"W={col_w}", "ClipString=1",
                "Text=Остальные — %1 GiB (%2%)", f"FontSize={fs_small}", "FontColor=#MutCol#",
                "[MeterOtherBar]", "Meter=Bar", "MeasureName=MeasureOtherNorm", f"X={col_x}", f"Y={bar_y}", f"W={col_w}", f"H={bar_h}",
                "BarOrientation=Horizontal", "BarColor=149,165,166,200", "SolidColor=255,255,255,20",
            ]
        )
        y += row_step

    return lines, y
```