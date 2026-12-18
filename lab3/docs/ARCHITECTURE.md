# Архітектура

```mermaid
flowchart LR
    E[Емулятор] -->|1. POST /measurements| G[API Gateway]
    G --> I[Lambda ingest]
    I -->|2. SendMessage| Q[[SQS]]
    Q -->|3. до 10 повідомлень| P[Lambda processor]
    P -->|4. INSERT| PG[(PostgreSQL)]
    P -->|4. PutItem| DDB[(DynamoDB)]
    Q -.->|3 невдалі спроби| D[[DLQ]]
    C[Клієнт] -->|5. GET history| G --> H[Lambda history]
    H --> PG
    H --> DDB
    E -->|камера: POST /upload-url| G --> U[Lambda upload-url]
    E -->|камера: PUT за presigned URL| S3[(S3)]
```

## Компоненти

| Компонент | Сервіс AWS | Роль |
|---|---|---|
| Емулятор | локально, Docker | генерує вимірювання датчиків |
| Шлюз | API Gateway (HTTP API) | публічна адреса, маршрути, ліміт запитів |
| Приймач `ingest` | Lambda | перевіряє ключ і формат, кладе в чергу, відповідає 202/400/401 |
| Черга | SQS | буфер між приймачем і обробкою, повторна доставка |
| DLQ | SQS | повідомлення, які не вдалося обробити за 3 спроби |
| Обробник `processor` | Lambda, тригер від черги | правила за типом датчика, ідемпотентний запис у обидві бази |
| Історія `history` | Lambda | `GET /sensors/{id}/history` |
| База | RDS PostgreSQL | таблиця `measurements` + індекс |
| Сирі дані | DynamoDB | ключ `sensor_id` + `measured_at` |
| Знімки | `upload-url` + S3 | підписані URL, приватний бакет |

## Безпека

- Ключ `x-api-key` перевіряє кожна функція. Його генерує Terraform, у репозиторії його немає.
- RDS стоїть у приватних підмережах і приймає з'єднання лише від функцій.
- У кожної функції своя IAM-роль з мінімальними правами.
- Бакет S3 приватний, доступ тільки за підписаними URL.
