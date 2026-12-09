## \# ⚡ tbr PRO v4.7.4 — "Night DND Dedup \& Windows Batch Fix"

## 

## \### 🚀 What's New / English

## 

## A targeted reliability fix resolving night-time alert spam in Quiet Hours and repairing batch script line endings on Windows.

## 

## \- \*\*Quiet Hours (DND) Duplicate Fix:\*\* When notifications were deferred to the night digest, the rule trigger lock was previously remaining open, causing autopilot to re-queue the same torrent every 5 minutes until morning. Event state is now locked on first deferral, and DND queue items are strictly deduplicated by rule and torrent title.

## \- \*\*Windows Batch \& Line Endings:\*\* Fixed `apply\_patch.py` to always write `.bat` / `.cmd` files with CRLF line endings, preventing Windows `cmd.exe` from misaligning byte offsets and slicing commands mid-word.

## \- \*\*Automated Dev Pipeline:\*\* `publish.bat` now verifies tests, auto-syncs `VERSION`, and opens `RELEASE\_NOTES.md` for custom release notes without waiting on local compilation.

## 

## \---

## 

## \### 🚀 Что нового / Русский

## 

## Точечный хотфикс ночного режима уведомлений и работы пакетных скриптов Windows.

## 

## \- \*\*Устранение спама в «Тихий час» (DND):\*\* При откладывании уведомлений в ночную очередь флаг срабатывания правила не фиксировался, из-за чего автопилот каждые 5 минут добавлял ту же раздачу заново до утра. Теперь замок выставляется сразу при постановке в очередь, а события дедуплицируются по связке «правило + раздача».

## \- \*\*Исправление батников под Windows:\*\* В `apply\_patch.py` закреплено сохранение `.bat` и `.cmd` файлов строго с DOS-окончаниями строк `\\r\\n`, чтобы `cmd.exe` не сбивал позицию чтения и не ломал команды.

## \- \*\*Автоматизация релизов:\*\* `publish.bat` запускает тесты, обновляет `VERSION` под введенный тег и открывает `RELEASE\_NOTES.md` для патчноутов без ожидания локальной компиляции.

