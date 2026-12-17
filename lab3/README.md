# Лабораторна робота 3 — IoT-конвеєр на serverless (AWS)

Емулятор датчиків шле вимірювання через REST у чергу SQS, Lambda-функції обробляють їх і зберігають у PostgreSQL та DynamoDB, а окремий запит повертає історію. Знімки камери йдуть напряму в S3.

**Адреса приймача:** `https://<API_ID>.execute-api.eu-north-1.amazonaws.com` (після `terraform apply` береться з `terraform output api_base_url`)

```mermaid
flowchart LR
    E[Емулятор] -->|POST /measurements| G[API Gateway]
    G --> I[Lambda ingest] --> Q[[SQS]]
    Q --> P[Lambda processor]
    Q -.->|3 невдалі спроби| D[[DLQ]]
    P --> PG[(PostgreSQL)]
    P --> DDB[(DynamoDB)]
    G -->|GET /sensors/id/history| H[Lambda history] --> PG
    E -->|знімок за presigned URL| S3[(S3)]
```

## Структура

```text
emulator/    емулятор датчиків (Python) + Dockerfile
functions/   код Lambda-функцій
terraform/   вся інфраструктура
tests/       pytest
docs/        документація по завданнях
```

## Запуск

```bash
python functions/build.py                  # зібрати пакет Lambda
cd terraform && terraform init && terraform apply
cd ../emulator && pip install -r requirements.txt && cp config.example.json config.json
export API_BASE_URL=$(cd ../terraform && terraform output -raw api_base_url)
export API_KEY=$(cd ../terraform && terraform output -raw api_key)
python emulator.py --duration 300
```

Після захисту: `terraform destroy` (RDS коштує, навіть коли нічого не відбувається).

## Що зроблено

| № | Завдання | Підтвердження | Документ |
|---|----------|---------------|----------|
| 1 | Емулятор | ![](docs/images/01-emulator.png) | [emulator/README.md](emulator/README.md) |
| 2 | Приймання в чергу | ![](docs/images/02-ingest.png) | [INGEST](docs/INGEST.md) |
| 3 | Обробка функціями | ![](docs/images/03-processor-logs.png) | [PROCESSING](docs/PROCESSING.md) |
| 4 | Історія з бази | ![](docs/images/04-history.png) | [DATA](docs/DATA.md) |
| 5 | DLQ (бонус) | ![](docs/images/05-dlq.png) | [DLQ](docs/DLQ.md) |
| 6 | DynamoDB (бонус) | ![](docs/images/06-dynamodb.png) | [NOSQL](docs/NOSQL.md) |
| 7 | Знімки в S3 (бонус) | ![](docs/images/07-s3-image.png) | [BLOB](docs/BLOB.md) |

Загальна схема і призначення компонентів: [ARCHITECTURE](docs/ARCHITECTURE.md).
