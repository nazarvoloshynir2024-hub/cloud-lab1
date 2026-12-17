# Приймання даних (завдання 2)

Приймач — **мінімальна Lambda-функція** (`functions/src/ingest.py`) за HTTP API Gateway. Пряму інтеграцію
API Gateway → SQS не обрано, бо вона не вміє повертати `400` з описом помилок валідації:
вона лише перекладає запит у `SendMessage`.

## Схема повідомлення

`POST /measurements`, заголовок `x-api-key: <ключ>`, `Content-Type: application/json`

| Поле | Тип | Правила |
|------|-----|---------|
| `sensor_id` | рядок | 1–64 символи `[A-Za-z0-9_.-]` |
| `sensor_type` | рядок | `temperature`, `humidity`, `illuminance`, `camera` |
| `value` | число | скінченне (не `NaN`/`Infinity`, не `true`/`false`) |
| `unit` | рядок | для `temperature` — `C` або `F`; `humidity` — `%`; `illuminance` — `lx`; `camera` — `B` |
| `location` | об'єкт | `lat` ∈ [−90, 90], `lon` ∈ [−180, 180] |
| `measured_at` | рядок | ISO 8601 **в UTC** із зоною (`Z` або `+00:00`) |
| `object_key` | рядок | лише для `camera`, обов'язковий, починається з `images/<sensor_id>/` |

Тіло ≤ 8 КБ. Невідомі поля відкидаються: у чергу йде лише перевірений канонічний JSON.

## Відповіді

| Код | Коли | Тіло |
|-----|------|------|
| `202` | прийнято | `{"message_id": "<SQS MessageId>"}` |
| `400` | не JSON або помилки валідації | `{"error": "validation_failed", "details": ["value: required finite number", …]}` |
| `401` | немає/хибний `x-api-key` | `{"error": "invalid or missing x-api-key"}` |
| `503` | SQS недоступна | `{"error": "queue_unavailable"}` |
| `429` | перевищено throttling шлюзу | генерує API Gateway |

## Приклад

```bash
curl -i -X POST "$API_BASE_URL/measurements" \
  -H "x-api-key: $API_KEY" -H "Content-Type: application/json" \
  -d '{
    "sensor_id": "temp-01",
    "sensor_type": "temperature",
    "value": 22.5,
    "unit": "C",
    "location": {"lat": 49.8397, "lon": 24.0297},
    "measured_at": "2026-12-17T20:15:03.123456Z"
  }'
# HTTP/2 202
# {"message_id": "5fea7756-0ea4-451a-a703-a558b933e274"}
```

Помилка валідації:

```bash
curl -s -X POST "$API_BASE_URL/measurements" -H "x-api-key: $API_KEY" \
  -d '{"sensor_id": "temp-01", "sensor_type": "pressure", "value": "abc"}'
# {"error": "validation_failed", "details": ["sensor_type: must be one of camera, humidity, illuminance, temperature",
#   "value: required finite number", "unit: required non-empty string", "location: required object with lat and lon",
#   "measured_at: must be a string"]}
```

## Чому приймач не обробляє дані сам, а лише складає в чергу

1. **Швидка відповідь емулятору.** Приймач робить мінімум: перевірка + один `SendMessage` (десятки мілісекунд).
   Датчик не чекає на запис у базу і не залежить від її швидкості.
2. **Розв'язання за швидкістю.** Емулятор може слати до ~50 повідомлень/с, а база витримує менше одночасних
   з'єднань. Черга працює буфером: обробники беруть повідомлення у своєму темпі
   (`processor_max_concurrency` обмежує кількість одночасних з'єднань до БД).
3. **Стійкість до збоїв.** Якщо база недоступна, приймач усе одно приймає дані — повідомлення чекають у черзі
   (до 4 діб) і обробляться пізніше. Якби приймач писав у базу напряму, під час збою ми б відповідали `5xx`
   і втрачали вимірювання.
4. **Повторні спроби без участі клієнта.** Невдала обробка повторюється чергою, а після 3 спроб повідомлення
   потрапляє в DLQ — датчику не треба нічого повторювати.
5. **Окреме масштабування.** Приймач і обробник масштабуються й оплачуються незалежно, обробник можна
   змінювати (нові правила, нова БД), не чіпаючи публічний API.
