# Збереження і читання історії (завдання 4)

## Схема

Одна таблиця `measurements` у PostgreSQL 16 (створюється функцією автоматично при першому підключенні,
`CREATE TABLE IF NOT EXISTS` під advisory lock — див. `functions/src/db.py`):

```sql
CREATE TABLE measurements (
    message_id     text PRIMARY KEY,           -- SQS messageId = ключ ідемпотентності
    sensor_id      text             NOT NULL,
    sensor_type    text             NOT NULL,  -- temperature | humidity | illuminance | camera
    value          double precision NOT NULL,  -- як надіслав датчик
    unit           text             NOT NULL,
    value_norm     double precision NOT NULL,  -- після перерахунку одиниць (C, %, lx, B)
    delta_prev     double precision,           -- відхилення від попереднього вимірювання
    is_anomaly     boolean          NOT NULL DEFAULT false,
    anomaly_reason text,                       -- out_of_range, sudden_jump, object_missing, size_mismatch
    lat            double precision NOT NULL,
    lon            double precision NOT NULL,
    measured_at    timestamptz      NOT NULL,
    received_at    timestamptz      NOT NULL DEFAULT now(),
    object_key     text                        -- лише для камери (ключ у S3)
);

CREATE INDEX idx_measurements_sensor_time ON measurements (sensor_id, measured_at DESC);
```

### Одна таблиця чи окрема на кожен тип?

Обрано **одну таблицю з полем `sensor_type`**.

| | Одна таблиця | Таблиця на тип |
|---|---|---|
| Структура вимірювань | у всіх типів однакова: значення, одиниця, час, координати | потрібна лише коли набори полів суттєво різні |
| Додати новий тип датчика | нічого міняти в схемі, лише правила в коді | нова таблиця, міграція, зміни в запитах |
| Запит історії одного датчика | один запит за індексом | потрібно знати, у якій таблиці шукати |
| Запит «усе за період / усі аномалії» | один `SELECT` | `UNION ALL` із N таблиць |
| Мінуси | розріджені колонки (`object_key` лише в камери); одна велика таблиця | дублювання схеми й індексів; складніший код функцій |

Розбивка на таблиці виправдана, коли типи мають різні набори атрибутів (наприклад, 20 специфічних полів у камери)
або різні політики зберігання. Тут різниця лише в одному полі, тому одна таблиця простіша.

### Індекс

`(sensor_id, measured_at DESC)` покриває запит історії `WHERE sensor_id = ? AND measured_at BETWEEN ? AND ?
ORDER BY measured_at DESC LIMIT ?`: PostgreSQL іде по індексу в потрібному порядку й зупиняється на `LIMIT`,
без сортування. Той самий індекс використовується для пошуку «попереднього вимірювання» в `processor`.

## Запит історії

`GET /sensors/{sensor_id}/history?from=<ISO 8601>&to=<ISO 8601>&limit=<1..1000>[&source=sql|dynamodb]`

- `to` за замовчуванням — зараз, `from` — `to` мінус 24 години, `limit` — 100 (максимум 1000).
- Потрібен заголовок `x-api-key`. Некоректні параметри → `400`.
- Відповідь — JSON-масив від найновіших до найстаріших.

```bash
curl -H "x-api-key: $API_KEY" \
  "$API_BASE_URL/sensors/temp-01/history?from=2026-12-17T20:00:00Z&to=2026-12-17T21:00:00Z&limit=2"
```

```json
[
  {
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 22.41,
    "unit": "C",
    "value_normalized": 22.41,
    "delta_prev": 0.07,
    "is_anomaly": false,
    "anomaly_reason": null,
    "location": { "lat": 49.8397, "lon": 24.0297 },
    "measured_at": "2026-12-17T20:15:03.123456Z"
  },
  {
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 22.34,
    "unit": "C",
    "value_normalized": 22.34,
    "delta_prev": -0.11,
    "is_anomaly": false,
    "anomaly_reason": null,
    "location": { "lat": 49.8397, "lon": 24.0297 },
    "measured_at": "2026-12-17T20:15:03.073412Z"
  }
]
```

Для камери елемент містить також `object_key` і `image_url` (підписаний URL на 15 хв) — див. [BLOB.md](BLOB.md).

## Як функція підключається до бази

- RDS у приватних підмережах VPC; функції `processor` і `history` теж у VPC (`vpc_config`), Security Group БД
  пускає порт 5432 лише від Security Group Lambda.
- Параметри підключення (`DB_HOST`, `DB_USER`, `DB_PASSWORD` …) передає Terraform у змінні середовища.
- Драйвер `pg8000` (чистий Python — без нативних бібліотек, пакет однаковий на будь-якій ОС).
- З'єднання відкривається **поза обробником** (глобальна змінна модуля) і **перевикористовується** між викликами
  того самого контейнера; перед використанням перевіряється `SELECT 1`, при розриві функція перепідключається.
- Підключення шифроване TLS (вимога RDS PostgreSQL 15+).

## Чому кількість одночасних з'єднань — обмеження для serverless-функцій

Кожен PostgreSQL-з'єднання — окремий процес сервера з власною пам'яттю; `db.t4g.micro` (1 ГБ) дозволяє
порядку 80–100 з'єднань. Lambda масштабується **кількістю одночасних виконань**: кожен контейнер функції тримає
своє з'єднання, тож при сплеску навантаження (сотні контейнерів) вичерпується ліміт `max_connections`, нові виклики
отримують `too many connections`, а закриття з'єднань при «замороженні» контейнерів лишає «висячі» сесії.
Постійно запущений застосунок із лабораторної 1 мав один пул із фіксованою кількістю з'єднань — тут цього пулу немає.

Як це розв'язано:

1. `processor_max_concurrency = 5` на event source mapping — не більше 5 одночасних обробників, тобто ≤ 5 з'єднань
   від обробки, незалежно від довжини черги (черга лише росте, БД не перевантажується).
2. Перевикористання з'єднання між викликами контейнера.
3. Пакетна обробка: один виклик = до 10 повідомлень на одному з'єднанні.

Рішення для більших навантажень: **RDS Proxy** (пул з'єднань між функціями й БД; платний, ≈ $22/міс мінімум),
Aurora Serverless v2 із Data API (HTTP замість з'єднань), або відмова від реляційної БД для запису на користь
DynamoDB (див. [NOSQL.md](NOSQL.md)).
