# Черга недоставлених повідомлень — DLQ (бонус 5)

## Налаштування

У `terraform/main.tf` основна черга має `redrive_policy` з `maxReceiveCount = 3` і посилається на окрему чергу `cloud-lab3-measurements-dlq`, де повідомлення зберігаються 14 днів. Після трьох невдалих спроб SQS сам переносить повідомлення в DLQ. Функція повертає `batchItemFailures`, тому в DLQ потрапляє лише погане повідомлення, а решта батча обробляється нормально.

## Демонстрація

Приймач не пропустить некоректні дані, тому погане повідомлення кладемо в чергу напряму:

```bash
cd terraform
QUEUE=$(terraform output -raw queue_url); DLQ=$(terraform output -raw dlq_url)

aws sqs send-message --queue-url "$QUEUE" --region eu-north-1 \
  --message-body '{"sensor_id":"temp-01","sensor_type":"temperature","value":"not-a-number"}'

aws logs tail /aws/lambda/cloud-lab3-processor --follow --region eu-north-1   # решта обробляється

aws sqs get-queue-attributes --queue-url "$DLQ" --region eu-north-1 \
  --attribute-names ApproximateNumberOfMessages
```

Очікуваний результат: у логах тричі з'являється помилка по цьому повідомленню, поруч безперервно йдуть звичайні `processed ...`, а в DLQ стає 1 повідомлення. Щоб не чекати 6 хвилин, перед показом можна запустити `terraform apply -var visibility_timeout_seconds=30`, тоді вийде за 1,5–2 хвилини.

## Хто розбирає DLQ

DLQ — це черга збоїв, за нею має стежити той, хто супроводжує систему. Добре було б додати сповіщення, коли в ній з'являється повідомлення (у цій роботі його немає). Далі треба подивитися причину в логах `processor`:

- якщо помилка в даних, виправити джерело, а повідомлення видалити;
- якщо збій був тимчасовим або в коді, виправити й повернути повідомлення в основну чергу (`aws sqs start-message-move-task` або кнопка *Start DLQ redrive* в консолі). Повторна обробка безпечна завдяки ідемпотентності.
