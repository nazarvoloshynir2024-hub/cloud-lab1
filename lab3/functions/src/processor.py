"""Обробник черги SQS (диспетчер: розгалужує обробку за sensor_type).

* Ідемпотентність: message_id (SQS messageId) — PRIMARY KEY, INSERT ... ON CONFLICT DO NOTHING.
  Повторна доставка того самого повідомлення не створює дубля; запис у DynamoDB — PutItem
  за тим самим ключем (sensor_id, measured_at), тобто теж ідемпотентний.
* Часткові збої: повертаємо batchItemFailures — SQS повторить лише невдалі повідомлення,
  а після maxReceiveCount спроб перемістить їх у DLQ.
"""
import json
import os
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

import db
import rules
from common import logger
from validation import parse_iso_utc, validate_measurement

RAW_TABLE = os.environ.get("RAW_TABLE", "")
IMAGE_BUCKET = os.environ.get("IMAGE_BUCKET", "")

_dynamo = boto3.resource("dynamodb")
_s3 = boto3.client("s3")

PREV_SQL = (
    "SELECT value_norm FROM measurements "
    "WHERE sensor_id = %s AND measured_at < %s ORDER BY measured_at DESC LIMIT 1"
)

INSERT_SQL = """
INSERT INTO measurements
    (message_id, sensor_id, sensor_type, value, unit, value_norm, delta_prev,
     is_anomaly, anomaly_reason, lat, lon, measured_at, object_key)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (message_id) DO NOTHING
"""


def _check_camera_object(msg, result):
    """Для камери: знімок має існувати в S3 і мати заявлений розмір."""
    try:
        head = _s3.head_object(Bucket=IMAGE_BUCKET, Key=msg["object_key"])
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("404", "NoSuchKey", "NotFound"):
            result.anomalies.append("object_missing")
            return
        raise  # інші помилки (403/5xx) — спроба буде повторена
    if int(head["ContentLength"]) != int(msg["value"]):
        result.anomalies.append("size_mismatch")


def _put_raw(msg, raw_body, message_id):
    """Первинні дані -> DynamoDB (ключ розділу sensor_id, ключ сортування measured_at)."""
    if not RAW_TABLE:
        return
    item = {
        "sensor_id": msg["sensor_id"],
        "measured_at": msg["measured_at"],
        "message_id": message_id,
        "sensor_type": msg["sensor_type"],
        "value": Decimal(str(msg["value"])),
        "unit": msg["unit"],
        "location": {"lat": Decimal(str(msg["location"]["lat"])), "lon": Decimal(str(msg["location"]["lon"]))},
        "raw_body": raw_body,
    }
    if "object_key" in msg:
        item["object_key"] = msg["object_key"]
    _dynamo.Table(RAW_TABLE).put_item(Item=item)


def process_record(conn, record):
    message_id = record["messageId"]
    raw_body = record["body"]

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise ValueError("message body is not valid JSON") from exc
    msg, errors = validate_measurement(payload)
    if errors:
        raise ValueError("invalid message: " + "; ".join(errors))

    measured_at = parse_iso_utc(msg["measured_at"])
    cur = conn.cursor()

    previous = None
    if msg["sensor_type"] != "camera":
        cur.execute(PREV_SQL, (msg["sensor_id"], measured_at))
        row = cur.fetchone()
        previous = row[0] if row else None

    result = rules.evaluate(msg, previous)
    if msg["sensor_type"] == "camera":
        _check_camera_object(msg, result)

    cur.execute(
        INSERT_SQL,
        (
            message_id, msg["sensor_id"], msg["sensor_type"], msg["value"], msg["unit"],
            result.value_norm, result.delta_prev, result.is_anomaly, result.anomaly_reason,
            msg["location"]["lat"], msg["location"]["lon"], measured_at, msg.get("object_key"),
        ),
    )
    _put_raw(msg, raw_body, message_id)
    conn.commit()

    logger.info(
        "processed message_id=%s sensor=%s type=%s value=%s norm=%s delta=%s anomaly=%s",
        message_id, msg["sensor_id"], msg["sensor_type"], msg["value"],
        result.value_norm, result.delta_prev, result.anomaly_reason or "-",
    )


def handler(event, context):
    failures = []
    conn = db.get_connection()
    for record in event["Records"]:
        try:
            process_record(conn, record)
        except Exception:
            logger.exception("failed to process message_id=%s (will be retried / sent to DLQ)", record.get("messageId"))
            failures.append({"itemIdentifier": record["messageId"]})
            try:
                conn.rollback()
            except Exception:
                db.reset_connection()
                conn = db.get_connection()
    return {"batchItemFailures": failures}
