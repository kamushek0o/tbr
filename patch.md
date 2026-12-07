Да! Это встроенный в `apply_patch.py` режим **Search/Replace** (`<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE`) — чтобы не гонять весь файл целиком.

А почему полоски (`Meter=Bar` / `Histogram`) остались пустыми после прошлого фикса:  
`WebParser` в Rainmeter конвертирует значение в число **до** срабатывания `Substitute=`. То есть текст на экране очистился от `key=`, а внутри числа так и остались `0.0`!

### План
1. В `desktop_snapshot.py` добавляем ведущий `\n` в `format_desktop_kv`, чтобы каждая строка начиналась строго с `\n`.
2. В `rainmeter_templates.py` используем фиксированный lookbehind `(?<=\n{key}=)[^\r\n]*` — тогда Group 0 сразу отдаёт чистое число без `key=`, и `WebParser` парсит его в `float` нативно до `Substitute`.
3. Перезапускаем `tbr PRO` (чтобы обновился ответ `/api/widget/desktop`) и жмём **«⚡ Установить в Rainmeter»**.

---

#### `core/rainmeter/desktop_snapshot.py`
```python
<<<<<<< SEARCH
        lines.append(f"{k}={clean_v}")
    return "\n".join(lines) + "\n"
=======
        lines.append(f"{k}={clean_v}")
    return "\n" + "\n".join(lines) + "\n"
>>>>>>> REPLACE
```

#### `core/rainmeter/rainmeter_templates.py`
```python
<<<<<<< SEARCH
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
=======
def wp_child(name, key, default_val='0.0', max_val=None):
    lines = [
        f"[{name}]", "Measure=Plugin", "Plugin=WebParser", "URL=[MeasureWeb]",
        f"RegExp=(?<=\\n{key}=)[^\\r\\n]*", "StringIndex=1",
        f'Substitute="":"{default_val}"',
        "Group=DesktopData",
    ]
    if max_val is not None:
        lines += ["MinValue=0", f"MaxValue={max_val}"]
    return lines
>>>>>>> REPLACE
```