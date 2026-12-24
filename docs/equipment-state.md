# equipment_state 1.0

Канал собирает состояние производственного комплекса после расчёта его
технологических каналов. Разместите его после всех источников значений.
Обработчик не записывает данные в БД и не сбрасывает счётчики.

## Пример канала с одним счётчиком

```python
from handlers.equipment_state import equipment_state

channel = {
    "name": "sedna_state",
    "handler": equipment_state,
    "meta": {
        "project_id": 3, "export": True, "device_db_id": 2010,
        "device_name": "sedna", "device_comment": "Линия заливки SEDNA",
        "device_type": "production_line",
        "profile_name": "equipment_state", "profile_version": "1.0",
    },
    "args": {
        "result": "@self.result",
        "state": "@2010.args.state",
        "state_since": "@2010.args.current_state_time",
        "metrics": {
            "production": {
                "value": "@sedna_counter.result_in", "dost": "@sedna_counter.dost",
                "kind": "counter", "value_type": "number", "counter_id": 2010,
                "title": "Количество заливок", "unit": "шт", "precision": 0,
            },
        },
    },
}
```

## Результат и качество

Подписка на `sedna_state.result` возвращает объект следующего вида.

```json
{
  "state": 3,
  "state_since": "2026-12-24T08:15:30",
  "metrics": {"production": {"value": 1248, "dost": true}}
}
```

Состояния: 0 — нет данных, 1 — отключено, 2 — включено, 3 — работа.
Время приходит из datetime исходного обработчика в ISO 8601 без смены
часового пояса. При отсутствии времени передаётся null.
Технологический канал управляет состоянием и таймаутами. Достоверность
отдельного показателя проверяется по его собственному dost. При потере
достоверности, пустом или неверном значении возвращаются null и false.
Ноль является корректным измерением. Список или кортеж с одним элементом
раскрывается, что позволяет использовать результат выбора дискретного входа.

Ключи metrics — идентификаторы без точек. state и state_since зарезервированы.
Пустой словарь допустим. Для каждого показателя обязательны value и dost
в форме @-ссылок, title, kind и value_type.

| kind | value_type | Правила |
|---|---|---|
| counter | number | Обязателен целочисленный counter_id. Текущее значение до сброса, без суммирования за смену |
| measurement | number | Конечное число |
| signal | boolean | Дискретное значение 0 или 1 |

unit и precision описывают единицу и точность. Значения в GC не округляются.
Полный локальный конфиг SEDNA также содержит fill_frequency и fill_active.

## Описание оборудования

Профиль реализован в ut_gather/handlers/equipment_state.py. Конфигурация канала
остаётся в scadaconfig.py. В main.py и emul.py проект передаёт в app_builder
параметр devices=equipment_devices(scada_config.channels_config). Сборщик
возвращает только дескрипторы. Источники и каналы повторно не создаются.
При добавлении комплекса достаточно описать канал с этим обработчиком.
GC публикует готовые описания через штатный API устройств.
device_name становится уникальным instance_key. Запрос при стандартном префиксе:
`GET /gc-api/device-descriptor?instance=sedna`. Действует штатная авторизация GC.
export=false исключает выдачу по ключу и из снимка проекта.

Схема 1. Поле state.point содержит точку подписки. Для каждой метрики
params[key].state_path и dost_path отсчитываются от результата канала.
Все параметры доступны для чтения. project_id и device_db_id находятся в meta.
contract_hash для этого профиля учитывает статическое описание, включая названия,
единицы и точность. Показания и внутренние имена источников в хеш не входят.
UTrack может использовать дескриптор при импорте в equipment_ui.json.
Отдельный файл дескриптора не требуется.
