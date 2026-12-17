import hmac
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body, default=str),
    }


def api_key_ok(event):
    """Перевіряє заголовок x-api-key (HTTP API v2 віддає назви заголовків у нижньому регістрі)."""
    headers = event.get("headers") or {}
    provided = headers.get("x-api-key", "")
    expected = os.environ["API_KEY"]
    # compare_digest — порівняння за постійний час (захист від timing-атак)
    return hmac.compare_digest(provided.encode(), expected.encode())


def unauthorized():
    return response(401, {"error": "invalid or missing x-api-key"})
