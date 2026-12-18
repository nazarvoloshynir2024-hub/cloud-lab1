"""GET /sensors/{sensor_id}/history?from=&to=&limit=&source=sql|dynamodb

Відповідь — JSON-масив вимірювань у зворотному хронологічному порядку.
"""
import os
from datetime import datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

import db
from common import api_key_ok, logger, response, unauthorized
from validation import format_iso_utc, parse_iso_utc

RAW_TABLE = os.environ.get("RAW_TABLE", "")
IMAGE_BUCKET = os.environ.get("IMAGE_BUCKET", "")
URL_TTL_SECONDS = 15 * 60
DEFAULT_LIMIT, MAX_LIMIT = 100, 1000

_dynamo = boto3.resource("dynamodb")
_s3 = boto3.client(
    "s3",
    region_name=os.environ.get("AWS_REGION", "eu-north-1"),
    config=Config(signature_version="s3v4"),
)

HISTORY_SQL = """
SELECT sensor_id, sensor_type, value, unit, value_norm, delta_prev, is_anomaly,
       anomaly_reason, lat, lon, measured_at, object_key
FROM measurements
WHERE sensor_id = %s AND measured_at >= %s AND measured_at <= %s
ORDER BY measured_at DESC
LIMIT %s
"""


def _image_url(object_key):
    if not object_key or not IMAGE_BUCKET:
        return None
    return _s3.generate_presigned_url(
        "get_object", Params={"Bucket": IMAGE_BUCKET, "Key": object_key}, ExpiresIn=URL_TTL_SECONDS
    )


def _parse_params(event):
    q = event.get("queryStringParameters") or {}
    errors = []

    to = datetime.now(timezone.utc)
    if q.get("to"):
        try:
            to = parse_iso_utc(q["to"])
        except ValueError as exc:
            errors.append("to: " + str(exc))
    frm = to - timedelta(hours=24)
    if q.get("from"):
        try:
            frm = parse_iso_utc(q["from"])
        except ValueError as exc:
            errors.append("from: " + str(exc))

    limit = DEFAULT_LIMIT
    if q.get("limit"):
        try:
            limit = int(q["limit"])
            if not 1 <= limit <= MAX_LIMIT:
                raise ValueError
        except ValueError:
            errors.append("limit: integer in [1, %d]" % MAX_LIMIT)

    source = q.get("source", "sql")
    if source not in ("sql", "dynamodb"):
        errors.append("source: sql or dynamodb")
    if not errors and frm > to:
        errors.append("from must not be later than to")
    return frm, to, limit, source, errors


def _query_sql(sensor_id, frm, to, limit):
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(HISTORY_SQL, (sensor_id, frm, to, limit))
    rows = cur.fetchall()
    conn.rollback()
    items = []
    for (sid, stype, value, unit, norm, delta, anomaly, reason, lat, lon, measured_at, object_key) in rows:
        item = {
            "sensor_id": sid, "sensor_type": stype, "value": value, "unit": unit,
            "value_normalized": norm, "delta_prev": delta, "is_anomaly": anomaly,
            "anomaly_reason": reason, "location": {"lat": lat, "lon": lon},
            "measured_at": format_iso_utc(measured_at),
        }
        if object_key:
            item["object_key"] = object_key
            item["image_url"] = _image_url(object_key)
        items.append(item)
    return items


def _query_dynamodb(sensor_id, frm, to, limit):
    resp = _dynamo.Table(RAW_TABLE).query(
        KeyConditionExpression=Key("sensor_id").eq(sensor_id)
        & Key("measured_at").between(format_iso_utc(frm), format_iso_utc(to)),
        ScanIndexForward=False,  # від найновіших
        Limit=limit,
    )
    items = []
    for it in resp["Items"]:
        item = {
            "sensor_id": it["sensor_id"], "sensor_type": it["sensor_type"],
            "value": float(it["value"]), "unit": it["unit"],
            "location": {"lat": float(it["location"]["lat"]), "lon": float(it["location"]["lon"])},
            "measured_at": it["measured_at"],
        }
        if it.get("object_key"):
            item["object_key"] = it["object_key"]
            item["image_url"] = _image_url(it["object_key"])
        items.append(item)
    return items


def handler(event, context):
    if not api_key_ok(event):
        return unauthorized()

    sensor_id = (event.get("pathParameters") or {}).get("sensor_id", "")
    frm, to, limit, source, errors = _parse_params(event)
    if errors:
        return response(400, {"error": "validation_failed", "details": errors})

    try:
        items = _query_sql(sensor_id, frm, to, limit) if source == "sql" else _query_dynamodb(sensor_id, frm, to, limit)
    except Exception:
        logger.exception("history query failed")
        return response(500, {"error": "internal_error"})
    return response(200, items)
