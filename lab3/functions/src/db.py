"""Підключення до PostgreSQL (pg8000 — чистий Python, не потребує нативних бібліотек).

З'єднання створюється один раз на контейнер функції і перевикористовується між викликами.
"""
import os
import ssl

import pg8000.dbapi

from common import logger

SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS measurements (
        message_id     text PRIMARY KEY,
        sensor_id      text             NOT NULL,
        sensor_type    text             NOT NULL,
        value          double precision NOT NULL,
        unit           text             NOT NULL,
        value_norm     double precision NOT NULL,
        delta_prev     double precision,
        is_anomaly     boolean          NOT NULL DEFAULT false,
        anomaly_reason text,
        lat            double precision NOT NULL,
        lon            double precision NOT NULL,
        measured_at    timestamptz      NOT NULL,
        received_at    timestamptz      NOT NULL DEFAULT now(),
        object_key     text
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_measurements_sensor_time ON measurements (sensor_id, measured_at DESC)",
]

_conn = None


def _connect():
    # RDS PostgreSQL 15+ вимагає TLS. Сертифікат не перевіряємо (CA-бандл RDS не входить
    # у Lambda), але канал шифрований.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    conn = pg8000.dbapi.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        ssl_context=ctx,
        timeout=10,
    )
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn):
    cur = conn.cursor()
    # advisory lock: кілька холодних стартів одночасно не змагаються за CREATE
    cur.execute("SELECT pg_advisory_lock(727001)")
    try:
        for stmt in SCHEMA_SQL:
            cur.execute(stmt)
        conn.commit()
    finally:
        cur.execute("SELECT pg_advisory_unlock(727001)")
        conn.commit()


def get_connection():
    """Повертає живе з'єднання (перевіряє SELECT 1, при потребі перепідключається)."""
    global _conn
    if _conn is not None:
        try:
            cur = _conn.cursor()
            cur.execute("SELECT 1")
            _conn.rollback()
        except Exception:
            logger.warning("stale DB connection, reconnecting")
            reset_connection()
    if _conn is None:
        _conn = _connect()
    return _conn


def reset_connection():
    global _conn
    try:
        if _conn is not None:
            _conn.close()
    except Exception:
        pass
    _conn = None
