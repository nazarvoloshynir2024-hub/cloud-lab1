output "api_base_url" {
  description = "Публічна адреса приймача та API історії"
  value       = aws_apigatewayv2_api.main.api_endpoint
}

output "ingest_url" {
  value = "${aws_apigatewayv2_api.main.api_endpoint}/measurements"
}

output "history_url_example" {
  value = "${aws_apigatewayv2_api.main.api_endpoint}/sensors/temp-01/history?limit=20"
}

output "api_key" {
  description = "Ключ для заголовка x-api-key: terraform output -raw api_key"
  value       = random_password.api_key.result
  sensitive   = true
}

output "queue_url" {
  value = aws_sqs_queue.main.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "db_endpoint" {
  value = aws_db_instance.postgres.address
}

output "raw_table" {
  value = aws_dynamodb_table.raw.name
}

output "images_bucket" {
  value = aws_s3_bucket.images.bucket
}
