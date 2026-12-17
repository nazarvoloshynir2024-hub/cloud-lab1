# Черга недоставлених повідомлень — DLQ (бонус 5)

## Налаштування

Terraform (`terraform/main.tf`):

```hcl
resource "aws_sqs_queue" "dlq"  { name = "cloud-lab3-measurements-dlq"  message_retention_seconds = 1209600 }  # 14 днів
resource "aws_sqs_queue" "main" {
  name                       = "cloud-lab3-measurements"
  visibility_timeout_seconds = 120
  redrive_policy = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dlq.arn, maxReceiveCount = 3 })
}
```

- Після **3** невдалих доставок SQS сам переміщує повідомлення в DLQ.
- `processor` повертає `batchItemFailures`, тому в DLQ потрапляє лише «отруйне» повідомлення, а решта батча
  обробляється й видаляється.
- Політика `redrive_allow_policy` дозволяє брати повідомлення в цю DLQ лише з основної черги.

## Демонстрація

Валідатор приймача не пропустить погане повідомлення, тому «отруйне» кладемо в чергу напряму (як зробив би
інший, помилковий продюсер):

```bash
cd terraform
QUEUE=$(terraform output -raw queue_url); DLQ=$(terraform output -raw dlq_url)

# 1) повідомлення з некоректними даними
aws sqs send-message --queue-url "$QUEUE" --region eu-north-1 \
  --message-body '{"sensor_id":"temp-01","sensor_type":"temperature","value":"not-a-number"}'

# 2) паралельно емулятор продовжує слати нормальні дані — перевіряємо, що обробка не зупинилась
aws logs tail /aws/lambda/cloud-lab3-processor --follow --region eu-north-1 --filter-pattern '?processed ?failed'

# 3) через ≈ 6 хв (3 спроби × visibility timeout 120 с, остання спроба закінчується через ≈ 360 с) — повідомлення в DLQ
aws sqs get-queue-attributes --queue-url "$DLQ" --region eu-north-1 \
  --attribute-names ApproximateNumberOfMessages
aws sqs receive-message --queue-url "$DLQ" --region eu-north-1 --max-number-of-messages 1
```

Очікуваний результат: у логах `processor` тричі з'являється
`failed to process message_id=… (will be retried / sent to DLQ)` з причиною `invalid message: value: required finite number`,
поряд безперервно йдуть `processed message_id=…` для нормальних повідомлень, а `ApproximateNumberOfMessages` у DLQ = 1.

**Прискорити демонстрацію:** перед показом знизити visibility timeout до 30 с
(`terraform apply -var visibility_timeout_seconds=30`) — три спроби займуть ≈ 1,5–2 хв. Таймаут має бути ≥ таймауту
функції (20 с). Після демонстрації поверніть значення за замовчуванням.

## Хто і як має розбирати DLQ

DLQ — це не сміттєвий кошик, а черга **інцидентів**. Повідомлення в ній означає, що дані не оброблено,
і за ним має хтось стежити:

1. **Сповіщення.** Створити CloudWatch-alarm на метрику `ApproximateNumberOfMessagesVisible` DLQ > 0
   і слати в SNS (у цій роботі не налаштовано, щоб не ускладнювати; шаблон — SNS + alarm з лабораторної 2).
2. **Хто:** відповідальний за конвеєр (інженер, що супроводжує систему). Дії:
   - прочитати повідомлення (`receive-message`) і причину збою в логах `processor` за `message_id`;
   - **помилка в даних** (як у демонстрації) — виправити джерело (датчик/продюсер), повідомлення видалити або
     зберегти для аналізу;
   - **помилка в коді або тимчасовий збій** (БД була недоступна) — виправити/дочекатись відновлення й
     повернути повідомлення в основну чергу: `aws sqs start-message-move-task --source-arn <arn DLQ>`
     (або кнопка *Start DLQ redrive* в консолі SQS).
3. **Строк:** повідомлення живуть у DLQ 14 днів — розібрати треба до їх спливу.

Повторна обробка безпечна завдяки ідемпотентності ([PROCESSING.md](PROCESSING.md)).
