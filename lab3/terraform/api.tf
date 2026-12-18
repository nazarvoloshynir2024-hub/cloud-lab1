# Публічний HTTP-шлюз (API Gateway HTTP API) -> Lambda
resource "aws_apigatewayv2_api" "main" {
  name          = "${local.prefix}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.main.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = var.api_rate_limit
    throttling_burst_limit = var.api_burst_limit
  }
}

locals {
  functions_by_name = {
    ingest     = aws_lambda_function.ingest
    history    = aws_lambda_function.history
    upload_url = aws_lambda_function.upload_url
  }

  # маршрут -> функція
  routes = {
    "POST /measurements"                = "ingest"
    "GET /sensors/{sensor_id}/history"  = "history"
    "POST /upload-url"                  = "upload_url"
  }
}

resource "aws_apigatewayv2_integration" "fn" {
  for_each               = local.functions_by_name
  api_id                 = aws_apigatewayv2_api.main.id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = each.value.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "fn" {
  for_each  = local.routes
  api_id    = aws_apigatewayv2_api.main.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.fn[each.value].id}"
}

resource "aws_lambda_permission" "apigw" {
  for_each      = local.functions_by_name
  statement_id  = "AllowInvokeFromApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = each.value.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.main.execution_arn}/*/*"
}
