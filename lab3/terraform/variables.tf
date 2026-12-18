variable "aws_region" {
  type        = string
  default     = "eu-north-1"
  description = "AWS region"
}

variable "db_instance_class" {
  type        = string
  default     = "db.t4g.micro"
  description = "RDS instance class"
}

variable "max_receive_count" {
  type        = number
  default     = 3
  description = "Скільки разів SQS доставляє повідомлення, перш ніж перемістити його в DLQ"
}

variable "visibility_timeout_seconds" {
  type        = number
  default     = 120
  description = "Visibility timeout основної черги; має бути >= таймауту processor (20 с), рекомендовано 6x. Для швидкої демонстрації DLQ можна знизити до 30"
}

variable "processor_max_concurrency" {
  type        = number
  default     = 5
  description = "Максимум одночасних виконань processor (захищає RDS від забагатьох з'єднань; мін. 2)"
}

variable "api_rate_limit" {
  type        = number
  default     = 200
  description = "Ліміт запитів/с на stage HTTP API"
}

variable "api_burst_limit" {
  type        = number
  default     = 400
  description = "Burst-ліміт HTTP API"
}

variable "log_retention_days" {
  type        = number
  default     = 7
  description = "Строк зберігання логів Lambda"
}
