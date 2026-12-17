import json

import pytest
from botocore.exceptions import ClientError

import history
import ingest
import processor
import rules
import upload_url
import validation
from conftest import make_msg


# ------------------------------------------------------------------ validation
def test_valid_message_passes():
    clean, errors = validation.validate_measurement(make_msg())
    assert errors == [] and clean["measured_at"] == "2026-01-01T12:00:00.000000Z"


@pytest.mark.parametrize("over,fragment", [
    ({"sensor_type": "pressure"}, "sensor_type"),
    ({"value": "abc"}, "value"),
    ({"value": True}, "value"),
    ({"unit": "K"}, "unit"),
    ({"location": {"lat": 100, "lon": 0}}, "location.lat"),
    ({"measured_at": "2026-01-01T12:00:00"}, "measured_at"),          # без зони
    ({"measured_at": "2026-01-01T12:00:00+02:00"}, "measured_at"),    # не UTC
    ({"measured_at": "yesterday"}, "measured_at"),
    ({"sensor_id": ""}, "sensor_id"),
    ({"object_key": "images/temp-01/x.png"}, "object_key"),           # лише для камери
])
def test_invalid_messages(over, fragment):
    clean, errors = validation.validate_measurement(make_msg(**over))
    assert clean is None and any(fragment in e for e in errors)


def test_camera_requires_object_key_with_sensor_prefix():
    cam = make_msg(sensor_id="cam-01", sensor_type="camera", value=1000, unit="B")
    assert validation.validate_measurement(cam)[1]
    cam["object_key"] = "images/cam-02/a.png"
    assert validation.validate_measurement(cam)[1]
    cam["object_key"] = "images/cam-01/a.png"
    assert validation.validate_measurement(cam)[1] == []


# ------------------------------------------------------------------ rules
def test_fahrenheit_converted_to_celsius():
    r = rules.evaluate(make_msg(value=212.0, unit="F"), None)
    assert r.value_norm == 100.0 and "out_of_range" in r.anomalies


def test_temperature_jump_and_delta():
    r = rules.evaluate(make_msg(value=30.0), 22.0)
    assert r.delta_prev == 8.0 and r.anomalies == ["sudden_jump"]
    assert rules.evaluate(make_msg(value=22.4), 22.0).anomalies == []


def test_humidity_out_of_range():
    m = make_msg(sensor_type="humidity", unit="%", value=130)
    assert rules.evaluate(m, None).anomaly_reason == "out_of_range"


def test_illuminance_negative_is_anomaly():
    m = make_msg(sensor_type="illuminance", unit="lx", value=-5)
    assert rules.evaluate(m, None).is_anomaly


# ------------------------------------------------------------------ ingest
class FakeSqs:
    def __init__(self, fail=False): self.sent, self.fail = [], fail
    def send_message(self, QueueUrl, MessageBody):
        if self.fail: raise RuntimeError("boom")
        self.sent.append(MessageBody); return {"MessageId": "mid-1"}


def event(body, key="secret", **extra):
    return {"headers": {"x-api-key": key} if key else {}, "body": body if isinstance(body, str) else json.dumps(body), **extra}


def test_ingest_accepts_and_enqueues(monkeypatch):
    fake = FakeSqs(); monkeypatch.setattr(ingest, "sqs", fake)
    resp = ingest.handler(event(make_msg()), None)
    assert resp["statusCode"] == 202 and json.loads(resp["body"]) == {"message_id": "mid-1"}
    assert json.loads(fake.sent[0])["sensor_id"] == "temp-01"


def test_ingest_rejects(monkeypatch):
    fake = FakeSqs(); monkeypatch.setattr(ingest, "sqs", fake)
    assert ingest.handler(event(make_msg(), key="wrong"), None)["statusCode"] == 401
    assert ingest.handler(event(make_msg(), key=None), None)["statusCode"] == 401
    assert ingest.handler(event("{not json"), None)["statusCode"] == 400
    bad = ingest.handler(event(make_msg(value="x")), None)
    assert bad["statusCode"] == 400 and "value" in bad["body"]
    assert fake.sent == []  # нічого не потрапило в чергу


def test_ingest_queue_failure_is_503(monkeypatch):
    monkeypatch.setattr(ingest, "sqs", FakeSqs(fail=True))
    assert ingest.handler(event(make_msg()), None)["statusCode"] == 503


# ------------------------------------------------------------------ processor
class FakeTable:
    def __init__(self): self.items = {}
    def put_item(self, Item): self.items[(Item["sensor_id"], Item["measured_at"])] = Item


class FakeDynamo:
    def __init__(self): self.table = FakeTable()
    def Table(self, name): return self.table


def sqs_record(mid, msg):
    return {"messageId": mid, "body": msg if isinstance(msg, str) else json.dumps(msg)}


@pytest.fixture
def wired(monkeypatch, conn):
    dyn = FakeDynamo()
    monkeypatch.setattr(processor, "_dynamo", dyn)
    monkeypatch.setattr(processor.db, "get_connection", lambda: conn)
    return conn, dyn


def count(conn):
    return conn.cursor().execute("SELECT count(*) FROM measurements").fetchone()[0]


def test_processor_is_idempotent(wired):
    conn, dyn = wired
    ev = {"Records": [sqs_record("m1", make_msg())]}
    assert processor.handler(ev, None) == {"batchItemFailures": []}
    assert processor.handler(ev, None) == {"batchItemFailures": []}  # повторна доставка
    assert count(conn) == 1 and len(dyn.table.items) == 1


def test_processor_computes_delta_from_previous(wired):
    conn, _ = wired
    processor.handler({"Records": [
        sqs_record("m1", make_msg(value=20.0, measured_at="2026-01-01T12:00:00.000000Z"))]}, None)
    processor.handler({"Records": [
        sqs_record("m2", make_msg(value=28.0, measured_at="2026-01-01T12:00:01.000000Z"))]}, None)
    row = conn.cursor().execute(
        "SELECT delta_prev, is_anomaly, anomaly_reason FROM measurements WHERE message_id='m2'").fetchone()
    assert row == (8.0, 1, "sudden_jump")


def test_processor_reports_only_bad_messages(wired):
    conn, _ = wired
    ev = {"Records": [
        sqs_record("good", make_msg()),
        sqs_record("garbage", "{not json"),
        sqs_record("invalid", make_msg(value="abc")),
    ]}
    out = processor.handler(ev, None)
    assert sorted(f["itemIdentifier"] for f in out["batchItemFailures"]) == ["garbage", "invalid"]
    assert count(conn) == 1  # коректне повідомлення збережене, обробка не зупинилась


def test_camera_object_checks(wired, monkeypatch):
    conn, _ = wired

    class S3:
        def __init__(self, length=None): self.length = length
        def head_object(self, Bucket, Key):
            if self.length is None:
                raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
            return {"ContentLength": self.length}

    cam = make_msg(sensor_id="cam-01", sensor_type="camera", value=5000, unit="B",
                   object_key="images/cam-01/a.png")
    for mid, s3 in (("ok", S3(5000)), ("missing", S3(None)), ("wrong", S3(10))):
        monkeypatch.setattr(processor, "_s3", s3)
        c = dict(cam, measured_at="2026-01-01T12:00:0%d.000000Z" % len(mid))
        processor.handler({"Records": [sqs_record(mid, c)]}, None)
    reasons = dict(conn.cursor().execute("SELECT message_id, anomaly_reason FROM measurements").fetchall())
    assert reasons == {"ok": None, "missing": "object_missing", "wrong": "size_mismatch"}


# ------------------------------------------------------------------ history
def test_history_sql_returns_reverse_chronological_array(wired, monkeypatch):
    conn, _ = wired
    monkeypatch.setattr(history.db, "get_connection", lambda: conn)
    for i in range(5):
        processor.handler({"Records": [sqs_record("m%d" % i, make_msg(
            value=20 + i * 0.1, measured_at="2026-01-01T12:00:0%d.000000Z" % i))]}, None)
    ev = {"headers": {"x-api-key": "secret"}, "pathParameters": {"sensor_id": "temp-01"},
          "queryStringParameters": {"from": "2026-01-01T12:00:00Z", "to": "2026-01-01T12:00:03Z", "limit": "2"}}
    resp = history.handler(ev, None)
    body = json.loads(resp["body"])
    assert resp["statusCode"] == 200 and isinstance(body, list)
    assert [b["measured_at"] for b in body] == ["2026-01-01T12:00:03.000000Z", "2026-01-01T12:00:02.000000Z"]


@pytest.mark.parametrize("q", [{"from": "bad"}, {"limit": "0"}, {"limit": "5000"}, {"source": "x"},
                               {"from": "2026-02-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"}])
def test_history_validates_params(q):
    ev = {"headers": {"x-api-key": "secret"}, "pathParameters": {"sensor_id": "t"}, "queryStringParameters": q}
    assert history.handler(ev, None)["statusCode"] == 400


def test_history_requires_api_key():
    assert history.handler({"headers": {}, "pathParameters": {"sensor_id": "t"}}, None)["statusCode"] == 401


# ------------------------------------------------------------------ upload url
def test_upload_url_is_presigned_put():
    resp = upload_url.handler({"headers": {"x-api-key": "secret"},
                               "body": json.dumps({"sensor_id": "cam-01", "content_type": "image/png"})}, None)
    body = json.loads(resp["body"])
    assert resp["statusCode"] == 200 and body["object_key"].startswith("images/cam-01/")
    assert "X-Amz-Signature=" in body["upload_url"] and "X-Amz-Expires=300" in body["upload_url"]


def test_image_url_in_history_is_presigned_get():
    url = history._image_url("images/cam-01/a.png")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=900" in url
