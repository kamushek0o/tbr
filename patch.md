Это у тебя поймался лог за те секунды, пока сервер `tbr` был выключен (`ErrorCode=12029` — не достучался до порта), **плюс** вылезла наша опечатка в синтаксисе `OnConnectErrorAction`!

Rainmeter споткнулся об двойные кавычки внутри `!SetOption MeasureAlertText Substitute ".*":"Нет связи с tbr"` — парсер воспринял `:Нет` как имя другого скина (`Skin ":Нет" does not exist`).

Лечится элементарно: вместо кручения `Substitute` с вложенными кавычками меняем `Text` у `[MeterQbStatus]` обычной строкой в простых кавычках, а в `FinishAction` при восстановлении связи возвращаем `%1 (%2)`.

### План
1. `core/rainmeter_gen.py` — заменить `OnConnectErrorAction` / `OnDownloadErrorAction` / `FinishAction` на безопасный `!SetOption MeterQbStatus Text "..."` (только если блок статуса включён).

---

#### `core/rainmeter_gen.py`
```python
<<<<<<< SEARCH
    body = [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs_val}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c.get('graph_height', 56))}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"ChanBarCol={chan_rgb},240", f"DiskBarCol={disk_rgb},240", f"TopBarCol={top_rgb},220",
        f"BorderCol={bdr_rgb},{bdr_alpha}", f"PollSec={int(c.get('poll_sec', 2))}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        "FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]",
        'OnConnectErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Нет связи с tbr"][!UpdateMeter *][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeasureAlertText Substitute ".*":"Ошибка HTTP tbr"][!UpdateMeter *][!Redraw]',
        "", "[StyleText]", "FontFace=#FontName#", f"FontSize={fs_val}", "FontColor=#TxtCol#", "AntiAlias=1",
    ]
=======
    has_qb_st = bool(c.get('show_qb_status', True) and layout != 'compact')
    finish_act = (
        'FinishAction=[!SetOption MeterQbStatus Text "%1 (%2)"][!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
        if has_qb_st else
        'FinishAction=[!UpdateMeasureGroup DesktopData][!UpdateMeter *][!Redraw]'
    )
    err_acts = [
        'OnConnectErrorAction=[!SetOption MeterQbStatus Text "offline (Нет связи с tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
        'OnDownloadErrorAction=[!SetOption MeterQbStatus Text "offline (Ошибка HTTP tbr)"][!UpdateMeter MeterQbStatus][!Redraw]',
    ] if has_qb_st else []

    body = [
        "", "[Variables]",
        f"ServerURL={_normalize_rm_server_url(server_url)}", f"ApiToken={api_token}",
        f"FontName={c['font_name']}", f"FontSize={fs_val}", f"SkinW={w}", f"Pad={pad}", f"Radius={rad}",
        f"GraphH={int(c.get('graph_height', 56))}",
        f"BgCol={bg_rgb},{bg_alpha}", f"TxtCol={txt_rgb},255", f"MutCol={txt_rgb},155", f"AccCol={acc_rgb},255",
        f"UpGraphCol={_rgb_str(up_t)},{gr_alpha}", f"DlGraphCol={_rgb_str(dl_t)},{gr_alpha}",
        f"BothGraphCol={_rgb_str(both_t)},{min(255, gr_alpha + 25)}",
        f"Bar24hCol={h24_rgb},220", f"ChanBarCol={chan_rgb},240", f"DiskBarCol={disk_rgb},240", f"TopBarCol={top_rgb},220",
        f"BorderCol={bdr_rgb},{bdr_alpha}", f"PollSec={int(c.get('poll_sec', 2))}",
        "", "[MeasureWeb]", "Measure=Plugin", "Plugin=WebParser",
        "URL=#ServerURL#/api/widget/desktop?format=ini&token=#ApiToken#",
        "Header=Authorization: Bearer #ApiToken#",
        "CodePage=65001", "UpdateRate=#PollSec#",
        "RegExp=(?s)(.*)", "StringIndex=1",
        finish_act,
        *err_acts,
        "", "[StyleText]", "FontFace=#FontName#", f"FontSize={fs_val}", "FontColor=#TxtCol#", "AntiAlias=1",
    ]
>>>>>>> REPLACE
```

---

Закидывай в `patch.md`, прогоняй `python apply_patch.py`, перезапускай `tbr` и жми **«⚡ Установить в Rainmeter»** (или «💾 Сохранить») — красных строчек про `Skin ":Нет" does not exist` больше не будет! 🛠️