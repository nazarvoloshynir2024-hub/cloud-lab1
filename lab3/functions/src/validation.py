"""Валідація повідомлення вимірювання.

Використовується і приймачем (ingest), і обробником (processor): черга
не є довіреним джерелом, тому обробник перевіряє дані ще раз.
"""
import math
import re
from datetime import datetime, timezone

# Фіксований перелік типів датчиків і допустимі одиниці виміру для кожного.
SENSOR_TYPES = {
    "temperature": {"C", "F"},
    "humidity": {"%"},
    "illuminance": {"lx"},
    "camera": {"B"},  # value = розмір знімка в байтах
}

SENSOR_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_BODY_BYTES = 8 * 1024


def parse_iso_utc(value):
    """Розбирає ISO 8601 у datetime (UTC). Кидає ValueError, якщо формат/зона невірні."""
    if not isinstance(value, str):
        raise ValueError("must be a string")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("must be ISO 8601, e.g. 2026-01-01T12:00:00.123456Z") from exc
    if dt.tzinfo is None:
        raise ValueError("must contain a UTC offset (use 'Z')")
    if dt.utcoffset().total_seconds() != 0:
        raise ValueError("must be in UTC")
    return dt.astimezone(timezone.utc)


def format_iso_utc(dt):
    """Канонічний формат (фіксована ширина -> лексикографічне сортування = хронологічне)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def validate_measurement(payload):
    """Повертає (clean, errors). Якщо errors непорожній — clean == None."""
    errors = []
    if not isinstance(payload, dict):
        return None, ["body must be a JSON object"]

    sensor_id = payload.get("sensor_id")
    if not isinstance(sensor_id, str) or not SENSOR_ID_RE.match(sensor_id):
        errors.append("sensor_id: required string, 1-64 chars [A-Za-z0-9_.-]")

    sensor_type = payload.get("sensor_type")
    if sensor_type not in SENSOR_TYPES:
        errors.append("sensor_type: must be one of " + ", ".join(sorted(SENSOR_TYPES)))

    value = payload.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        errors.append("value: required finite number")

    unit = payload.get("unit")
    if not isinstance(unit, str) or not unit:
        errors.append("unit: required non-empty string")
    elif sensor_type in SENSOR_TYPES and unit not in SENSOR_TYPES[sensor_type]:
        errors.append(
            "unit: for %s must be one of %s" % (sensor_type, ", ".join(sorted(SENSOR_TYPES[sensor_type])))
        )

    location = payload.get("location")
    lat = lon = None
    if not isinstance(location, dict):
        errors.append("location: required object with lat and lon")
    else:
        lat, lon = location.get("lat"), location.get("lon")
        if isinstance(lat, bool) or not isinstance(lat, (int, float)) or not -90 <= lat <= 90:
            errors.append("location.lat: number in [-90, 90]")
        if isinstance(lon, bool) or not isinstance(lon, (int, float)) or not -180 <= lon <= 180:
            errors.append("location.lon: number in [-180, 180]")

    measured_at = None
    try:
        measured_at = parse_iso_utc(payload.get("measured_at"))
    except ValueError as exc:
        errors.append("measured_at: " + str(exc))

    object_key = payload.get("object_key")
    if sensor_type == "camera":
        prefix = "images/%s/" % sensor_id if isinstance(sensor_id, str) else "images/"
        if not isinstance(object_key, str) or not object_key.startswith(prefix) or len(object_key) > 300:
            errors.append("object_key: required for camera, must start with '%s'" % prefix)
    elif object_key is not None:
        errors.append("object_key: allowed only for camera sensors")

    if errors:
        return None, errors

    clean = {
        "sensor_id": sensor_id,
        "sensor_type": sensor_type,
        "value": float(value),
        "unit": unit,
        "location": {"lat": float(lat), "lon": float(lon)},
        "measured_at": format_iso_utc(measured_at),
    }
    if sensor_type == "camera":
        clean["object_key"] = object_key
    return clean, []
