# Збереження і читання історії (завдання 4)

## Таблиця

Одна таблиця `measurements` у PostgreSQL. Функція створює її сама при першому підключенні.

```sql
CREATE TABLE measurements (
    message_id     text PRIMARY KEY,        -- id повідомлення SQS, для ідемпотентності
    sensor_id      text NOT NULL,
    sensor_type    text NOT NULL,
    value          double precision NOT NULL,
    unit           text NOT NULL,
    value_norm     double precision NOT NULL, -- після перерахунку одиниць
    delta_prev     double precision,          -- різниця з попереднім вимірюванням
    is_anomaly     boolean NOT NULL DEFAULT false,
    anomaly_reason text,
    lat            double precision NOT NULL,
    lon            double precision NOT NULL,
    measured_at    timestamptz NOT NULL,
    received_at    timestamptz NOT NULL DEFAULT now(),
    object_key     text                       -- тільки для камери
);
CREATE INDEX idx_measurements_sensor_time ON measurements (sensor_id, measured_at DESC);
```

**Чому одна таблиця, а не по одній на тип.** У всіх датчиків однакові поля (значення, одиниця, час, координати), різниця лише в `object_key` у камери. Новий тип не потребує міграції, а запит «усе за період» не вимагає `UNION` кількох таблиць. Окремі таблиці мали б сенс, якби поля типів сильно відрізнялися.

**Індекс** `(sensor_id, measured_at DESC)` підходить під запит історії: база йде по індексу вже в потрібному порядку й зупиняється на `LIMIT` без сортування.

## Запит історії

`GET /sensors/{sensor_id}/history?from=...&to=...&limit=...`

За замовчуванням `to` — зараз, `from` — на 24 години раніше, `limit` — 100 (максимум 1000). Відповідь — масив від найновіших вимірювань до найстаріших.

```bash
curl -H "x-api-key: $API_KEY" \
  "$API_BASE_URL/sensors/temp-01/history?from=2026-12-17T20:00:00Z&to=2026-12-17T21:00:00Z&limit=2"
```

```json
[
  {"sensor_id": "temp-01", "sensor_type": "temperature", "value": 22.41, "unit": "C",
   "value_normalized": 22.41, "delta_prev": 0.07, "is_anomaly": false, "anomaly_reason": null,
   "location": {"lat": 49.8397, "lon": 24.0297}, "measured_at": "2026-12-17T20:15:03.123456Z"},
  {"sensor_id": "temp-01", "sensor_type": "temperature", "value": 22.34, "unit": "C",
   "value_normalized": 22.34, "delta_prev": -0.11, "is_anomaly": false, "anomaly_reason": null,
   "location": {"lat": 49.8397, "lon": 24.0297}, "measured_at": "2026-12-17T20:15:03.073412Z"}
]
```

## Як функція підключається до бази

RDS стоїть у приватній мережі (VPC), функції `processor` і `history` теж у ній. Адресу й пароль передає Terraform через змінні середовища. Драйвер `pg8000`. З'єднання відкривається один раз на контейнер функції й використовується повторно, перед викликом перевіряється запитом `SELECT 1`.

## Чому кількість з'єднань — проблема для serverless

Кожна копія функції тримає своє з'єднання, а під навантаженням Lambda створює багато копій одночасно. Мала база дозволяє лише кілька десятків з'єднань, тому їх легко вичерпати. У постійно запущеного застосунку з лабораторної 1 був один пул із фіксованим числом з'єднань, тут такого пулу немає.

Що зроблено: `processor_max_concurrency = 5` обмежує кількість одночасних обробників (отже, і з'єднань), а одне з'єднання обробляє цілий батч. Для більшого навантаження потрібен RDS Proxy або база, що не тримає з'єднань, як DynamoDB.
