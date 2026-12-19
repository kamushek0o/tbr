# 🗺️ tbr PRO — Карта проекта

- main.py — Точка входа (запуск GUI и Web-сервера).
- core/ — Основная логика (analytics, autopilot, system, qb, ops).
- gui/ — Интерфейс на Tkinter (трей, главное окно).
- web/ — Flask-бэкенд и PWA интерфейс (шаблоны, статика).
- utils/ — Конфиг и общие хелперы.
- tests_smoke.py — Основной набор тестов: python tests_smoke.py.
- ARCHITECTURE.md — Техническая спецификация и контракты.
- VERSION — Текущая версия проекта.

**Запуск:** python main.py (или --headless для сервера).
**Тесты:** python tests_smoke.py или pytest -q --tb=short.