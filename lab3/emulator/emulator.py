#!/usr/bin/env python3
"""Емулятор IoT-датчиків.

Кожен датчик має власну частоту (20..100 мс для звичайних датчиків, 10..30 с для камери),
координати й тип вимірювання. Кожне вимірювання — окремий HTTP POST на приймач з заголовком
x-api-key. Раз на log_interval_s і при зупинці пише в журнал кількість надісланих
повідомлень та помилок.

Конфігурація: config.json (шлях — CONFIG_PATH або --config), частину значень можна
перевизначити змінними середовища: API_BASE_URL, API_KEY, DURATION_SECONDS.
"""
import argparse
import json
import logging
import math
import os
import random
import signal
import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

log = logging.getLogger("emulator")

SENSOR_INTERVAL_MS = (20, 100)   # обмеження з умови лабораторної
CAMERA_INTERVAL_S = (10, 30)
UNITS = {"temperature": "C", "humidity": "%", "illuminance": "lx", "camera": "B"}


# --------------------------------------------------------------------------- config
def load_config(path):
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["api_base_url"] = os.environ.get("API_BASE_URL", cfg.get("api_base_url", "")).rstrip("/")
    cfg["api_key"] = os.environ.get("API_KEY", cfg.get("api_key", ""))
    if os.environ.get("DURATION_SECONDS"):
        cfg["duration_seconds"] = float(os.environ["DURATION_SECONDS"])
    cfg.setdefault("duration_seconds", 0)
    cfg.setdefault("log_interval_s", 5)
    cfg.setdefault("workers", 32)
    cfg.setdefault("max_in_flight", 200)
    cfg.setdefault("anomaly_probability", 0.005)

    if not cfg["api_base_url"]:
        raise SystemExit("api_base_url is not set (config.json or API_BASE_URL)")
    if not cfg["api_key"]:
        raise SystemExit("api_key is not set (config.json or API_KEY)")

    for s in cfg["sensors"]:
        if s["type"] not in UNITS:
            raise SystemExit("sensor %s: unknown type %s" % (s["id"], s["type"]))
        s.setdefault("unit", UNITS[s["type"]])
        s.setdefault("enabled", True)
        if s["type"] == "camera":
            lo, hi = CAMERA_INTERVAL_S
            if not lo <= s["interval_s"] <= hi:
                raise SystemExit("sensor %s: interval_s must be in [%d, %d]" % (s["id"], lo, hi))
        else:
            lo, hi = SENSOR_INTERVAL_MS
            if not lo <= s["interval_ms"] <= hi:
                raise SystemExit("sensor %s: interval_ms must be in [%d, %d]" % (s["id"], lo, hi))
    return cfg


# --------------------------------------------------------------------------- stats
class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.sent = {}
        self.errors = {}
        self.dropped = {}

    def _inc(self, table, sensor_id):
        with self.lock:
            table[sensor_id] = table.get(sensor_id, 0) + 1

    def ok(self, sid): self._inc(self.sent, sid)
    def error(self, sid): self._inc(self.errors, sid)
    def drop(self, sid): self._inc(self.dropped, sid)

    def line(self):
        with self.lock:
            per = ", ".join(
                "%s=%d/%d" % (sid, self.sent.get(sid, 0), self.errors.get(sid, 0))
                for sid in sorted(set(self.sent) | set(self.errors))
            )
            return "sent=%d errors=%d dropped=%d [sensor=sent/errors: %s]" % (
                sum(self.sent.values()), sum(self.errors.values()), sum(self.dropped.values()), per)


# --------------------------------------------------------------------------- value generators
class Generator:
    """Випадкове блукання в межах діапазону + рідкісні аномальні сплески."""

    PARAMS = {  # start, step, min, max, spike
        "temperature": (22.0, 0.15, 5.0, 40.0, 25.0),
        "humidity": (45.0, 0.6, 20.0, 80.0, 60.0),
        "illuminance": (400.0, 40.0, 0.0, 2000.0, 90000.0),
    }

    def __init__(self, sensor_type, anomaly_probability):
        self.t = sensor_type
        self.p_anomaly = anomaly_probability
        start, self.step, self.lo, self.hi, self.spike = self.PARAMS[sensor_type]
        self.value = start

    def next(self):
        self.value = min(self.hi, max(self.lo, self.value + random.uniform(-self.step, self.step)))
        if random.random() < self.p_anomaly:
            return self.value + self.spike  # імітація збою датчика
        return self.value


def make_png(width=160, height=120):
    """Невеликий PNG (RGB) без зовнішніх залежностей."""
    shift = random.randint(0, 255)
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0
        for x in range(width):
            rows += bytes(((x * 2 + shift) % 256, (y * 2 + shift // 2) % 256, (x + y + shift) % 256))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
            + chunk(b"IEND", b""))


# --------------------------------------------------------------------------- sending
_local = threading.local()


def session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def base_message(sensor, value, unit):
    return {
        "sensor_id": sensor["id"],
        "sensor_type": sensor["type"],
        "value": round(value, 3),
        "unit": unit,
        "location": sensor["location"],
        "measured_at": utc_now(),
    }


def post_measurement(cfg, message):
    r = session().post(
        cfg["api_base_url"] + "/measurements",
        json=message,
        headers={"x-api-key": cfg["api_key"]},
        timeout=10,
    )
    if r.status_code != 202:
        raise RuntimeError("HTTP %d: %s" % (r.status_code, r.text[:200]))


def send_scalar(cfg, stats, sensor, value):
    try:
        post_measurement(cfg, base_message(sensor, value, sensor["unit"]))
        stats.ok(sensor["id"])
    except Exception as exc:
        stats.error(sensor["id"])
        log.debug("send failed for %s: %s", sensor["id"], exc)


def send_image(cfg, stats, sensor):
    """Знімок йде в S3 напряму за підписаним URL; у чергу — лише повідомлення з посиланням."""
    try:
        png = make_png()
        r = session().post(
            cfg["api_base_url"] + "/upload-url",
            json={"sensor_id": sensor["id"], "content_type": "image/png"},
            headers={"x-api-key": cfg["api_key"]},
            timeout=10,
        )
        if r.status_code != 200:
            raise RuntimeError("upload-url HTTP %d: %s" % (r.status_code, r.text[:200]))
        up = r.json()
        put = session().put(up["upload_url"], data=png, headers=up["headers"], timeout=20)
        if put.status_code not in (200, 201):
            raise RuntimeError("PUT image HTTP %d: %s" % (put.status_code, put.text[:200]))
        msg = base_message(sensor, len(png), "B")
        msg["object_key"] = up["object_key"]
        post_measurement(cfg, msg)
        stats.ok(sensor["id"])
        log.info("camera %s uploaded %s (%d bytes)", sensor["id"], up["object_key"], len(png))
    except Exception as exc:
        stats.error(sensor["id"])
        log.warning("camera %s failed: %s", sensor["id"], exc)


# --------------------------------------------------------------------------- scheduling
def sensor_loop(cfg, stats, sensor, pool, in_flight, stop):
    is_camera = sensor["type"] == "camera"
    interval = sensor["interval_s"] if is_camera else sensor["interval_ms"] / 1000.0
    gen = None if is_camera else Generator(sensor["type"], cfg["anomaly_probability"])
    next_tick = time.monotonic()

    def job(value):
        try:
            if is_camera:
                send_image(cfg, stats, sensor)
            else:
                send_scalar(cfg, stats, sensor, value)
        finally:
            in_flight.release()

    while not stop.is_set():
        value = None if is_camera else gen.next()
        if in_flight.acquire(blocking=False):
            pool.submit(job, value)
        else:
            stats.drop(sensor["id"])  # приймач не встигає — не накопичуємо чергу запитів
        next_tick += interval
        delay = next_tick - time.monotonic()
        if delay > 0:
            stop.wait(delay)
        else:
            next_tick = time.monotonic()  # відстали — не «наздоганяємо» пачкою


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=os.environ.get("CONFIG_PATH", "config.json"))
    parser.add_argument("--duration", type=float, help="seconds to run (0 = until Ctrl+C)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    duration = args.duration if args.duration is not None else cfg["duration_seconds"]

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    stats = Stats()
    in_flight = threading.BoundedSemaphore(cfg["max_in_flight"])
    sensors = [s for s in cfg["sensors"] if s["enabled"]]
    log.info("starting %d sensors -> %s (duration: %s)", len(sensors), cfg["api_base_url"],
             "unlimited" if not duration else "%ds" % duration)

    pool = ThreadPoolExecutor(max_workers=cfg["workers"])
    threads = [threading.Thread(target=sensor_loop, args=(cfg, stats, s, pool, in_flight, stop), daemon=True)
               for s in sensors]
    for t in threads:
        t.start()

    started = time.monotonic()
    while not stop.wait(cfg["log_interval_s"]):
        log.info(stats.line())
        if duration and time.monotonic() - started >= duration:
            break
    stop.set()
    for t in threads:
        t.join(timeout=2)
    pool.shutdown(wait=True)
    log.info("FINAL %s", stats.line())


if __name__ == "__main__":
    main()
