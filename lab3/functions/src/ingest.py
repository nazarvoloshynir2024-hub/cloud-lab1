"""Приймач: POST /measurements -> валідація -> SQS (без обробки)."""
import base64
import json
import os

import boto3

from common import api_key_ok, logger, response, unauthorized
from validation import MAX_BODY_BYTES, validate_measurement

sqs = boto3.client("sqs")
QUEUE_URL = os.environ["QUEUE_URL"]


def handler(event, context):
    if not api_key_ok(event):
        return unauthorized()

    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", errors="replace")
    if len(raw.encode()) > MAX_BODY_BYTES:
        return response(400, {"error": "validation_failed", "details": ["body too large"]})

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return response(400, {"error": "validation_failed", "details": ["body is not valid JSON"]})

    clean, errors = validate_measurement(payload)
    if errors:
        return response(400, {"error": "validation_failed", "details": errors})

    try:
        sent = sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps(clean, separators=(",", ":")))
    except Exception:
        logger.exception("failed to enqueue message")
        return response(503, {"error": "queue_unavailable"})

    return response(202, {"message_id": sent["MessageId"]})
