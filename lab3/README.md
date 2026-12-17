# Лабораторна робота 3 — IoT-конвеєр на serverless (AWS)

Емулятор датчиків надсилає вимірювання через REST → HTTP API Gateway → Lambda-приймач → черга SQS →
Lambda-обробник → PostgreSQL (RDS) і DynamoDB. Історія читається через `GET /sensors/{sensor_id}/history`.
Знімки камери йдуть напряму в S3 за підписаним URL.

**Публічна адреса приймача:** `terraform output api_base_url` (вигляд `https://<id>.execute-api.eu-north-1.amazonaws.com`).
Вставте актуальне значення сюди перед здачею: `https://<API_ID>.execute-api.eu-north-1.amazonaws.com`

## Архітектура

```mermaid
flowchart LR
    E[Емулятор<br/>temp / humidity / lux / camera] -->|POST /measurements<br/>x-api-key| G[API Gateway<br/>HTTP API]
    E -->|POST /upload-url| G
    E -->|PUT image, presigned URL| S3[(S3 images)]
    G --> I[Lambda ingest]
    G --> U[Lambda upload-url]
    G --> H[Lambda history]
    I -->|SendMessage| Q[[SQS measurements]]
    Q -->|event source mapping<br/>batch 10| P[Lambda processor]
    Q -. 3 невдалі спроби .-> D[[SQS DLQ]]
    P --> PG[(RDS PostgreSQL)]
    P --> DDB[(DynamoDB raw)]
    P -. HeadObject .-> S3
    H --> PG
    H --> DDB
    H -. presigned GET .-> S3
    U -. presigned PUT .-> S3
```

Докладно: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Структура

```text
lab3/
├── emulator/            емулятор (Python), Dockerfile, mock_receiver.py, config.example.json
├── functions/
│   ├── src/             ingest, processor, history, upload_url + validation, rules, db, common
│   ├── build.py         збирає пакет Lambda у functions/build/
│   └── requirements.txt
├── terraform/           уся інфраструктура (VPC, RDS, SQS+DLQ, Lambda, API, DynamoDB, S3, IAM)
├── tests/               pytest (32 тести)
└── docs/                ARCHITECTURE, INGEST, PROCESSING, DATA, DLQ, NOSQL, BLOB
```

## Розгортання

Потрібні: Terraform ≥ 1.5, AWS CLI з налаштованими обліковими даними, Python ≥ 3.10.

```bash
python functions/build.py                 # 1. зібрати пакет Lambda
cd terraform
terraform init
terraform apply                           # 2. ~10 хв (основний час — створення RDS)
terraform output api_base_url
terraform output -raw api_key             # ключ для x-api-key (не комітити!)
```

## Запуск емулятора

```bash
cd emulator
pip install -r requirements.txt
cp config.example.json config.json        # config.json у .gitignore
export API_BASE_URL=$(cd ../terraform && terraform output -raw api_base_url)
export API_KEY=$(cd ../terraform && terraform output -raw api_key)
python emulator.py --duration 300         # 5 хвилин
```

PowerShell: `$env:API_BASE_URL = ...; $env:API_KEY = ...`. Докладніше — [`emulator/README.md`](emulator/README.md).

## Демонстрація на захисті

```bash
# логи обробника в реальному часі
aws logs tail /aws/lambda/cloud-lab3-processor --follow --region eu-north-1

# історія з PostgreSQL / DynamoDB
curl -H "x-api-key: $API_KEY" "$API_BASE_URL/sensors/temp-01/history?limit=5"
curl -H "x-api-key: $API_KEY" "$API_BASE_URL/sensors/temp-01/history?limit=5&source=dynamodb"

# кількість повідомлень у черзі та DLQ
aws sqs get-queue-attributes --queue-url $(terraform output -raw queue_url) --attribute-names All
```

Демонстрація DLQ — у [`docs/DLQ.md`](docs/DLQ.md).

## Тести

```bash
pip install pytest pg8000 boto3 requests
python -m pytest tests
```

## Після захисту

```bash
cd terraform && terraform destroy
```

RDS — єдиний ресурс, що коштує, навіть коли система простоює (≈ $0.016/год для `db.t4g.micro` + сховище).
Lambda, SQS, API Gateway, DynamoDB (on-demand) і S3 при простої коштують практично нуль.

## Документація

| Файл | Зміст |
|------|-------|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | схема конвеєра, призначення компонентів, безпека |
| [`docs/INGEST.md`](docs/INGEST.md) | схема повідомлення, `curl`, чому приймач лише складає в чергу |
| [`docs/PROCESSING.md`](docs/PROCESSING.md) | дизайн обробки, ідемпотентність, збої, вартість |
| [`docs/DATA.md`](docs/DATA.md) | схема таблиці, індекс, API історії, з'єднання з БД |
| [`docs/DLQ.md`](docs/DLQ.md) | черга недоставлених повідомлень (бонус) |
| [`docs/NOSQL.md`](docs/NOSQL.md) | DynamoDB vs PostgreSQL (бонус) |
| [`docs/BLOB.md`](docs/BLOB.md) | камера, S3, підписані URL (бонус) |
