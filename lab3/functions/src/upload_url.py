"""POST /upload-url -> одноразовий підписаний URL (presigned PUT) для завантаження знімка в S3."""
import json
import os
import uuid
from datetime import datetime, timezone

import boto3
from botocore.config import Config

from common import api_key_ok, logger, response, unauthorized
from validation import SENSOR_ID_RE

IMAGE_BUCKET = os.environ["IMAGE_BUCKET"]
UPLOAD_TTL_SECONDS = 300
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}

region = os.environ.get("AWS_REGION", "eu-north-1")
_s3 = boto3.client(
    "s3",
    region_name=region,
    endpoint_url=f"https://s3.{region}.amazonaws.com",
    config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
)


def handler(event, context):
    if not api_key_ok(event):
        return unauthorized()
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return response(400, {"error": "validation_failed", "details": ["body is not valid JSON"]})

    sensor_id = body.get("sensor_id") if isinstance(body, dict) else None
    content_type = (body.get("content_type") if isinstance(body, dict) else None) or "image/jpeg"
    errors = []
    if not isinstance(sensor_id, str) or not SENSOR_ID_RE.match(sensor_id):
        errors.append("sensor_id: required string, 1-64 chars [A-Za-z0-9_.-]")
    if content_type not in EXTENSIONS:
        errors.append("content_type: one of " + ", ".join(sorted(EXTENSIONS)))
    if errors:
        return response(400, {"error": "validation_failed", "details": errors})

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    key = "images/%s/%s-%s.%s" % (sensor_id, stamp, uuid.uuid4().hex[:8], EXTENSIONS[content_type])
    try:
        url = _s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": IMAGE_BUCKET, "Key": key, "ContentType": content_type},
            ExpiresIn=UPLOAD_TTL_SECONDS,
        )
    except Exception:
        logger.exception("failed to presign")
        return response(500, {"error": "internal_error"})

    return response(200, {
        "object_key": key,
        "upload_url": url,
        "method": "PUT",
        "headers": {"Content-Type": content_type},
        "expires_in": UPLOAD_TTL_SECONDS,
    })
