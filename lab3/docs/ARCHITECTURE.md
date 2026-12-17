# Архітектура

```mermaid
flowchart LR
    E[Емулятор] -->|1. POST /measurements| G[API Gateway HTTP API]
    G --> I[Lambda ingest]
    I -->|2. SendMessage| Q[[SQS measurements]]
    Q -->|3. batch ≤ 10| P[Lambda processor]
    P -->|4a. INSERT ON CONFLICT DO NOTHING| PG[(RDS PostgreSQL)]
    P -->|4b. PutItem raw| DDB[(DynamoDB)]
    Q -.->|після 3 невдалих спроб| D[[SQS DLQ]]
    C[Клієнт] -->|5. GET /sensors/id/history| G
    G --> H[Lambda history]
    H --> PG
    H --> DDB
    E -->|камера: POST /upload-url| G --> U[Lambda upload-url]
    E -->|камера: PUT за presigned URL| S3[(S3)]
    P -.->|HeadObject| S3
    H -.->|presigned GET| S3
```

## Компоненти

| Компонент | Сервіс AWS | Призначення |
|-----------|-----------|-------------|
| Емулятор | процес / Docker | єдиний не-serverless компонент; генерує вимірювання |
| Шлюз | API Gateway HTTP API | публічна адреса, маршрутизація, throttling (200 запитів/с, burst 400), TLS |
| `ingest` | Lambda (128 МБ, поза VPC) | перевіряє `x-api-key`, валідує JSON, кладе в чергу, відповідає `202`/`400`/`401` |
| Черга | SQS standard | буфер між приймачем і обробкою; гарантія at-least-once |
| `processor` | Lambda (256 МБ, у VPC) | тригер від черги; правила за типом датчика; запис у PostgreSQL і DynamoDB |
| DLQ | SQS standard | повідомлення, які не вдалося обробити за 3 спроби |
| База | RDS PostgreSQL 16 (`db.t4g.micro`, приватні підмережі) | оброблені вимірювання, історія |
| Сирі дані | DynamoDB on-demand | первинні повідомлення, ключ `sensor_id` + `measured_at` |
| `history` | Lambda (256 МБ, у VPC) | `GET /sensors/{id}/history` з PostgreSQL або DynamoDB |
| `upload-url` | Lambda | видає підписаний URL для завантаження знімка |
| Знімки | S3 (приватний бакет) | бінарні дані камери |

## Безпека

- **Автентифікація запитів:** ключ `x-api-key` перевіряється в кожній функції порівнянням за постійний час
  (`hmac.compare_digest`). Ключ генерує Terraform (`random_password`), у репозиторії його немає.
- **Мережа:** RDS у приватних підмережах без публічної адреси, Security Group пускає лише Lambda SG.
  Lambda в VPC ходять у DynamoDB і S3 через безкоштовні gateway-ендпоінти, NAT не потрібен
  (тригер SQS виконується поза VPC, самі функції в SQS не звертаються).
- **IAM:** окрема роль на кожну функцію з мінімальними правами (`ingest` — лише `sqs:SendMessage`,
  `upload-url` — лише `s3:PutObject` у `images/*` тощо).
- **S3:** `block_public_access`, шифрування AES-256, життєвий цикл 7 днів, доступ лише за підписаними URL.
- **Секрети** (пароль БД, ключ API) — у змінних середовища Lambda, заданих Terraform, і в `terraform.tfstate`
  (у `.gitignore`). Для production — Secrets Manager (потребує інтерфейсного ендпоінта VPC ≈ $7/міс,
  тому тут не використано).
- **TLS до БД:** RDS PostgreSQL 15+ вимагає TLS; з'єднання шифроване, сертифікат сервера не перевіряється
  (CA-бандл RDS не входить у Lambda).

## Потік одного вимірювання

1. Емулятор формує JSON і робить `POST /measurements` із `x-api-key`.
2. `ingest` валідує, `SendMessage` у SQS, повертає `202 {"message_id": "…"}`.
3. Event source mapping збирає до 10 повідомлень (або чекає ≤ 1 с) і викликає `processor`.
4. `processor` для кожного повідомлення: повторна валідація → правила за типом → `INSERT … ON CONFLICT DO NOTHING`
   у PostgreSQL → `PutItem` у DynamoDB → `COMMIT`. Успішні повідомлення SQS видаляє сам.
5. Невдалі повідомлення повертаються в чергу (`batchItemFailures`); після 3 спроб переходять у DLQ.
6. `history` читає з PostgreSQL (за замовчуванням) або DynamoDB (`?source=dynamodb`).

Деталі: [INGEST](INGEST.md) · [PROCESSING](PROCESSING.md) · [DATA](DATA.md) · [DLQ](DLQ.md) · [NOSQL](NOSQL.md) · [BLOB](BLOB.md).
