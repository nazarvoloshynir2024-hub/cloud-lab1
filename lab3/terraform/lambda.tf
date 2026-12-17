# Пакет збирається командою `python functions/build.py` ПЕРЕД terraform apply.
data "archive_file" "functions" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/build"
  output_path = "${path.module}/functions.zip"
}

locals {
  db_env = {
    DB_HOST     = aws_db_instance.postgres.address
    DB_PORT     = tostring(aws_db_instance.postgres.port)
    DB_NAME     = aws_db_instance.postgres.db_name
    DB_USER     = aws_db_instance.postgres.username
    DB_PASSWORD = random_password.db.result
  }
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = toset(["ingest", "processor", "history", "upload-url"])
  name              = "/aws/lambda/${local.prefix}-${each.key}"
  retention_in_days = var.log_retention_days
}

# ------------------------------ ingest (приймач) ------------------------------
resource "aws_iam_role" "ingest" {
  name               = "${local.prefix}-ingest-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "ingest_logs" {
  role       = aws_iam_role.ingest.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "ingest" {
  name = "send-to-queue"
  role = aws_iam_role.ingest.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.main.arn }]
  })
}

resource "aws_lambda_function" "ingest" {
  function_name    = "${local.prefix}-ingest"
  role             = aws_iam_role.ingest.arn
  handler          = "ingest.handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  filename         = data.archive_file.functions.output_path
  source_code_hash = data.archive_file.functions.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      QUEUE_URL = aws_sqs_queue.main.url
      API_KEY   = random_password.api_key.result
    }
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy_attachment.ingest_logs]
}

# ------------------------------ processor (диспетчер обробки) ------------------------------
resource "aws_iam_role" "processor" {
  name               = "${local.prefix}-processor-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "processor_vpc" {
  role       = aws_iam_role.processor.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "processor" {
  name = "queue-dynamodb-s3"
  role = aws_iam_role.processor.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.main.arn
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem"]
        Resource = aws_dynamodb_table.raw.arn
      },
      {
        # HeadObject потребує GetObject; ListBucket — щоб відсутній ключ давав 404, а не 403
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.images.arn}/images/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.images.arn
      }
    ]
  })
}

resource "aws_lambda_function" "processor" {
  function_name    = "${local.prefix}-processor"
  role             = aws_iam_role.processor.arn
  handler          = "processor.handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  filename         = data.archive_file.functions.output_path
  source_code_hash = data.archive_file.functions.output_base64sha256
  timeout          = 20
  memory_size      = 256

  vpc_config {
    subnet_ids         = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.lambda.id]
  }

  environment {
    variables = merge(local.db_env, {
      RAW_TABLE    = aws_dynamodb_table.raw.name
      IMAGE_BUCKET = aws_s3_bucket.images.bucket
    })
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy_attachment.processor_vpc]
}

# Тригер: нові повідомлення в черзі
resource "aws_lambda_event_source_mapping" "processor" {
  event_source_arn                   = aws_sqs_queue.main.arn
  function_name                      = aws_lambda_function.processor.arn
  batch_size                         = 10
  maximum_batching_window_in_seconds = 1
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.processor_max_concurrency
  }

  depends_on = [aws_iam_role_policy.processor]
}

# ------------------------------ history (читання історії) ------------------------------
resource "aws_iam_role" "history" {
  name               = "${local.prefix}-history-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "history_vpc" {
  role       = aws_iam_role.history.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "history" {
  name = "dynamodb-query-s3-presign"
  role = aws_iam_role.history.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = aws_dynamodb_table.raw.arn
      },
      {
        # підписаний GET-URL працює лише тоді, коли роль, що його підписала, має право читати об'єкт
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.images.arn}/images/*"
      }
    ]
  })
}

resource "aws_lambda_function" "history" {
  function_name    = "${local.prefix}-history"
  role             = aws_iam_role.history.arn
  handler          = "history.handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  filename         = data.archive_file.functions.output_path
  source_code_hash = data.archive_file.functions.output_base64sha256
  timeout          = 15
  memory_size      = 256

  vpc_config {
    subnet_ids         = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.lambda.id]
  }

  environment {
    variables = merge(local.db_env, {
      RAW_TABLE    = aws_dynamodb_table.raw.name
      IMAGE_BUCKET = aws_s3_bucket.images.bucket
      API_KEY      = random_password.api_key.result
    })
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy_attachment.history_vpc]
}

# ------------------------------ upload-url (підписані URL для знімків) ------------------------------
resource "aws_iam_role" "upload_url" {
  name               = "${local.prefix}-upload-url-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "upload_url_logs" {
  role       = aws_iam_role.upload_url.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "upload_url" {
  name = "s3-put-presign"
  role = aws_iam_role.upload_url.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.images.arn}/images/*" }]
  })
}

resource "aws_lambda_function" "upload_url" {
  function_name    = "${local.prefix}-upload-url"
  role             = aws_iam_role.upload_url.arn
  handler          = "upload_url.handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  filename         = data.archive_file.functions.output_path
  source_code_hash = data.archive_file.functions.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      IMAGE_BUCKET = aws_s3_bucket.images.bucket
      API_KEY      = random_password.api_key.result
    }
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy_attachment.upload_url_logs]
}
