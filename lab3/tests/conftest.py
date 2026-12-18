import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

os.environ.update({
    "AWS_DEFAULT_REGION": "eu-north-1", "AWS_REGION": "eu-north-1",
    "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test",
    "API_KEY": "secret", "QUEUE_URL": "http://sqs.local/queue",
    "IMAGE_BUCKET": "test-bucket", "RAW_TABLE": "raw",
    "DB_HOST": "x", "DB_NAME": "x", "DB_USER": "x", "DB_PASSWORD": "x",
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "functions" / "src"))

sqlite3.register_adapter(datetime, lambda d: d.isoformat(sep=" "))
sqlite3.register_converter("timestamptz", lambda b: datetime.fromisoformat(b.decode()))

TABLE = """
CREATE TABLE measurements (
    message_id text PRIMARY KEY, sensor_id text NOT NULL, sensor_type text NOT NULL,
    value real NOT NULL, unit text NOT NULL, value_norm real NOT NULL, delta_prev real,
    is_anomaly boolean NOT NULL DEFAULT 0, anomaly_reason text, lat real NOT NULL, lon real NOT NULL,
    measured_at timestamptz NOT NULL, received_at text, object_key text
)"""


class SqliteConn:
    """Підміняє pg8000-з'єднання: перекладає %s -> ? (синтаксис ON CONFLICT спільний з PostgreSQL)."""

    def __init__(self):
        self.raw = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES, check_same_thread=False)
        self.raw.execute(TABLE)

    def cursor(self):
        outer = self
        class Cur:
            def __init__(self): self.c = outer.raw.cursor()
            def execute(self, sql, params=()): self.c.execute(sql.replace("%s", "?"), params); return self
            def fetchone(self): return self.c.fetchone()
            def fetchall(self): return self.c.fetchall()
        return Cur()

    def commit(self): self.raw.commit()
    def rollback(self): self.raw.rollback()


@pytest.fixture
def conn():
    return SqliteConn()


def make_msg(**over):
    msg = {
        "sensor_id": "temp-01", "sensor_type": "temperature", "value": 21.5, "unit": "C",
        "location": {"lat": 49.84, "lon": 24.03}, "measured_at": "2026-01-01T12:00:00.000000Z",
    }
    msg.update(over)
    return msg
