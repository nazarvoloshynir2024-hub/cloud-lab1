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
https://erxmp4zru2.execute-api.eu-north-1.amazonaws.com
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

- <img width="1437" height="273" alt="Знімок екрана 2026-12-18 о 01 17 33" src="https://github.com/user-attachments/assets/dd96a379-c157-4599-9e28-c3e1e376afc2" />
<img width="1280" height="171" alt="telegram-cloud-photo-size-2-5271911518364704551-y" src="https://github.com/user-attachments/assets/9ca64727-29e2-4f27-855a-3ccc1d373b2e" />
<img width="1280" height="257" alt="telegram-cloud-photo-size-2-5271911518364704552-y" src="https://github.com/user-attachments/assets/090aa411-b1d6-4800-a13d-6c96976d245c" />
<img width="2874" height="244" alt="telegram-cloud-document-2-5271911517904743073" src="https://github.com/user-attachments/assets/432e6de1-a09a-4811-8d0f-79115f02dc90" />




## Видалення ресурсів

Після здачі обов'язково: `terraform destroy` у папці `terraform/` (RDS коштує, навіть коли нічого не відбувається).
