# Geryon Recon 2.0.0 — Интеграция этапов

Этот документ описывает текущий интеграционный слой поверх совместимого контура 1.x.

## Приём результатов

Существующий `/result` сохраняет прежний контракт для агентов. Перед обновлением состояния задачи сервер:

1. проверяет, что задача существует и назначена отправившему агенту;
2. преобразует `done` / `failed` в `success` / `failed` в `ResultEnvelope`;
3. назначает стабильный UUID из task ID;
4. сохраняет канонический результат в таблицу `results`;
5. только после успешной записи обновляет legacy-состояние задачи.

Стабильный ID и сохранение исходного timestamp при повторной доставке обеспечивают идемпотентность. Повторное использование ID с изменённым payload считается конфликтом.

## Каталог модулей

`server/module_catalog.py` формирует единый серверный `ModuleCatalog` из поддерживаемых простых и составных задач. Он используется валидацией задач и API v2, а панель загружает варианты из `/api/v2/modules`. Внутренний `http_check` остаётся скрытым от ручного запуска.

Реестр функций на стороне агента пока остаётся отдельным: это исполнительная карта 1.x. Следующий протокольный шаг — передача manifest/version с агента и проверка фактических возможностей при назначении задач.

## Хранилище

`SQLiteResultStore` работает с тем же SQLite-файлом, но создаёт отдельные таблицы `schema_migrations` и `results`. Старые таблицы `bots` и `tasks` не переписываются. Запись сериализуется через `BEGIN IMMEDIATE`, чтобы конкурентная повторная доставка не создавала дублей. Настроен `busy_timeout`, а миграция `0002_result_indexes` добавляет индексы для задач, статусов и целей без пересоздания существующей таблицы. Составные задачи выбираются через параметризованный `IN (...)` запрос с SQL-пагинацией.

## Аналитика и граф

Сводка строит счётчики по модулям, статусам, целям и UTC-дням. Сравнение двух Task ID показывает добавленные, исчезнувшие и совпадающие пары «тип цели + значение + модуль».

Граф содержит цели и только явно размеченные `data.entities` и `data.relations`. Произвольные строки не превращаются в сущности; совпадение идентификаторов не является доказательством совпадения реальных объектов. Регистр нормализуется только у доменных имён и доменной части email; логины, ключи и неизвестные типы сохраняются без case-folding. Сводки и сравнение ограничены 10 000 записями с явным флагом `truncated`.

## Отчёты

Отчёт для задачи доступен в JSON, CSV, HTML и PDF; экспорт ограничен 10 000 записями. HTML экранирует значения, CSV нейтрализует формульные значения во всех текстовых полях. PDF использует ReportLab Platypus и Unicode TTF-шрифт; путь можно задать через `GERYON_REPORT_FONT`. В панели есть постраничная навигация по таблице результатов.

## Что ещё не является частью 2.0

- динамическая загрузка внешних модулей;
- новый агентский протокол с рекламируемыми версиями manifest;
- PostgreSQL и распределённая очередь;
- полноценный графовый движок с ручным разрешением сущностей;
- retention/архивация и фоновые задачи для очень больших отчётов.

Эти границы оставлены явными: текущая реализация не должна выдавать переходный совместимый слой за полностью завершённую распределённую платформу.


## Task / Result Protocol v2 (draft)

Добавлен отдельный транспорт для агентов, зарегистрированных с `protocol_version=2`:

- `POST /api/v2/agents/{agent_id}/tasks/next` выдаёт `TaskEnvelope` с модулем, версией модуля, целью, параметрами, временем выдачи, lease expiry и номером попытки.
- Lease длится 120 секунд; heartbeat и повторный запрос текущей задачи продлевают аренду.
- Истёкшая аренда возвращает задачу в очередь и увеличивает attempt; после трёх неудачных аренд задача завершается ошибкой. При восстановлении после перезапуска сервера прерванная v2-задача также получает следующий attempt, чтобы старый результат не завершил новую аренду.
- `POST /api/v2/agents/{agent_id}/results` принимает канонический `ResultEnvelope`, проверяет агента, задачу, lease, модуль, версию и цель.
- ResultEnvelope содержит номер attempt; result_id детерминирован для пары task/agent/attempt. Повторная отправка того же result_id с тем же payload идемпотентна; конфликтующий payload отклоняется, устаревшая попытка получает HTTP 409.
- Новый агентский цикл использует v2 polling и отправку canonical result; capability list объявляет task-envelope-v2, result-envelope-v2 и lease-renewal. Протокол 1.x остаётся на прежних heartbeat и /result.
- Модульный интерфейс выполнения пока совместимый с 1.x; Task/Result transport отделён от него.

Результат-envelope сохраняет `schema_version=1`: это версия структуры канонического результата, не версия транспортного протокола. Для транспортной версии используется отдельный `protocol_version=2` в TaskEnvelope и маршрутах API.


## Module SDK and task lifecycle

- Added `ModuleContext`, `ModuleResult` and explicit `ModuleRegistry`; existing 1.x callables are adapted through `agent/module_registry.py`.
- Agent protocol-v2 execution now uses the registry. Module functions keep their existing signatures until migrated individually.
- Manifest input/output schemas support a documented JSON Schema subset and are validated before/after handler execution.
- Added explicit task transitions, lifecycle event history (bounded to the latest 200 events), operator cancellation and manual retry.
- Added task detail/events APIs and panel controls for cancel, retry, event history and cancelled-task filtering.
- Composite cancellation/retry operates on active or failed/cancelled child tasks and recalculates parent state.
- Module manifests now expose input/output schema, timeout metadata, capabilities and safety profile; individual manifest endpoint is available.
- Lifecycle and SDK behavior are covered by dedicated unit/API tests.
