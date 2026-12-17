# Лабораторна 3: обробка даних IoT-сенсорів serverless-засобами (AWS)

Емулятор датчиків надсилає вимірювання на публічний HTTP-приймач. Приймач кладе їх у чергу, функції з черги обробляють дані та записують у PostgreSQL і DynamoDB, а окрема функція віддає історію датчика. Знімки камери завантажуються напряму в S3.

## Архітектура

```
Емулятор ──POST /measurements──> Lambda ingest ──> SQS (черга) ──> Lambda processor ──> PostgreSQL (RDS)
                                                       │                    └──────────> DynamoDB
                                                       └─ 3 невдалі спроби ─> DLQ
          GET /sensors/{id}/history ──> Lambda history ──> PostgreSQL / DynamoDB
          камера: POST /upload-url ──> Lambda upload-url ──> знімок PUT напряму в S3
```

Схему й опис компонентів див. у [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Публічна адреса приймача

```
https://<API_ID>.execute-api.eu-north-1.amazonaws.com/measurements
```

(діє, поки інфраструктура не видалена; актуальну адресу дає `terraform output ingest_url`).
Ключ доступу в заголовку `x-api-key` видає `terraform output -raw api_key`, у репозиторії його немає.

## Структура проєкту

```
lab3/
├── emulator/      емулятор датчиків (Python, Dockerfile, README із запуском)
├── functions/     код Lambda-функцій: ingest, processor, history, upload_url,
│                  rules.py (правила), db.py (PostgreSQL), build.py (збірка пакета)
├── terraform/     уся інфраструктура: API, черга і DLQ, функції, RDS, DynamoDB, S3
├── scripts/       check.py: швидка перевірка бази через API історії
├── tests/         pytest
└── docs/          ARCHITECTURE, INGEST, PROCESSING, DATA, DLQ, NOSQL, BLOB
```

## Як розгорнути

```
python functions/build.py
cd terraform
terraform init
terraform apply
```

## Як запустити емулятор

```
cd emulator
pip install -r requirements.txt
cp config.example.json config.json
export API_BASE_URL=$(cd ../terraform && terraform output -raw api_base_url)
export API_KEY=$(cd ../terraform && terraform output -raw api_key)
python emulator.py --duration 300
```

Параметри (інтервали 20–100 мс, Docker) описано в [emulator/README.md](emulator/README.md).

## Перевірка історії

```
curl -H "x-api-key: $API_KEY" "$API_BASE_URL/sensors/temp-01/history?limit=5"
curl -H "x-api-key: $API_KEY" "$API_BASE_URL/sensors/temp-01/history?limit=5&source=dynamodb"
```

## Документація

- [ARCHITECTURE](docs/ARCHITECTURE.md), [INGEST](docs/INGEST.md), [PROCESSING](docs/PROCESSING.md), [DATA](docs/DATA.md)
- Бонуси: [DLQ](docs/DLQ.md), [NOSQL](docs/NOSQL.md), [BLOB](docs/BLOB.md)

## Видалення ресурсів

Після здачі обов'язково: `terraform destroy` у папці `terraform/` (RDS коштує, навіть коли нічого не відбувається).
