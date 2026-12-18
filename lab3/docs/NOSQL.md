# Нереляційна база для сирих даних — DynamoDB (бонус 6)

Кожне вимірювання `processor` записує ще й у DynamoDB в первинному вигляді.

- Таблиця `cloud-lab3-sensor-raw`, режим `PAY_PER_REQUEST`.
- Ключ розділу: `sensor_id`, ключ сортування: `measured_at` (рядок ISO 8601 фіксованої довжини, тому порядок за ключем збігається з хронологічним).

## Запит історії

PostgreSQL:

```sql
SELECT ... FROM measurements
WHERE sensor_id = 'temp-01' AND measured_at BETWEEN '...' AND '...'
ORDER BY measured_at DESC LIMIT 100;
```

DynamoDB (`GET .../history?source=dynamodb`):

```python
table.query(
    KeyConditionExpression=Key("sensor_id").eq("temp-01") & Key("measured_at").between(from_iso, to_iso),
    ScanIndexForward=False,   # від найновіших
    Limit=100,
)
```

У відповіді DynamoDB немає полів обробки (`is_anomaly`, `delta_prev`), бо там лежать сирі дані.

## Порівняння

- **Історія одного датчика за період** зручна в обох, у DynamoDB вона найшвидша, бо це пошук за ключем.
- **Запити поперек датчиків** (усі аномалії за добу, середнє, `GROUP BY`) у PostgreSQL це один `SELECT`. У DynamoDB вони неможливі без повного `Scan` (платиш за кожен прочитаний елемент) або додаткового індексу.
- **Запис при зростанні кількості датчиків.** PostgreSQL пише в один вузол, і з'єднань та диска стає мало. DynamoDB розкладає дані за `sensor_id` по партиціях, тож запис росте майже лінійно і не потребує з'єднань.
- **Вартість у простої.** RDS платний постійно, DynamoDB в on-demand майже ні.

## Висновок

Для потоку телеметрії краще DynamoDB: запис це «додати подію», а читання це «події датчика за період», саме на це база й розрахована. PostgreSQL варто лишити для звітів і аналітики по всіх датчиках. Тут обидві бази заповнюються синхронно, щоб їх можна було порівняти.
