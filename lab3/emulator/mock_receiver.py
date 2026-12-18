#!/usr/bin/env python3
"""Локальний приймач для розробки емулятора без хмари.

Робить те саме, що Lambda-приймач (та сама валідація з functions/src/validation.py):
POST /measurements -> 202 / 400 / 401, POST /upload-url, PUT /_blob/<key>.
Запуск:  python mock_receiver.py   (порт 8080, ключ за замовчуванням "change-me")
"""
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "functions" / "src"))
from validation import validate_measurement  # noqa: E402

API_KEY = os.environ.get("API_KEY", "change-me")
PORT = int(os.environ.get("PORT", "8080"))
lock = threading.Lock()
counters = {"accepted": 0, "rejected": 0, "blobs": 0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        return self.rfile.read(int(self.headers.get("content-length", 0)))

    def do_POST(self):
        raw = self._body()
        if self.headers.get("x-api-key") != API_KEY:
            return self._send(401, {"error": "invalid or missing x-api-key"})
        if self.path == "/measurements":
            try:
                clean, errors = validate_measurement(json.loads(raw))
            except json.JSONDecodeError:
                clean, errors = None, ["body is not valid JSON"]
            if errors:
                with lock:
                    counters["rejected"] += 1
                return self._send(400, {"error": "validation_failed", "details": errors})
            with lock:
                counters["accepted"] += 1
                n = counters["accepted"]
            if n % 200 == 0:
                print("accepted=%(accepted)d rejected=%(rejected)d blobs=%(blobs)d" % counters, flush=True)
            return self._send(202, {"message_id": str(uuid.uuid4())})
        if self.path == "/upload-url":
            body = json.loads(raw or b"{}")
            key = "images/%s/%s.png" % (body.get("sensor_id", "x"), uuid.uuid4().hex[:8])
            return self._send(200, {
                "object_key": key,
                "upload_url": "http://localhost:%d/_blob/%s" % (PORT, key),
                "method": "PUT",
                "headers": {"Content-Type": "image/png"},
                "expires_in": 300,
            })
        self._send(404, {"error": "not found"})

    def do_PUT(self):
        data = self._body()
        with lock:
            counters["blobs"] += 1
        self._send(200, {"stored_bytes": len(data)})


if __name__ == "__main__":
    print("mock receiver on http://localhost:%d (x-api-key=%s)" % (PORT, API_KEY), flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
