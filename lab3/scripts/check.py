"""Швидка перевірка бази через API історії: скільки записів, скільки аномалій, чи порядок спадний.
Запуск:  export API_BASE_URL=... API_KEY=...  python scripts/check.py
"""
import json
import os
import urllib.request

BASE = os.environ["API_BASE_URL"].rstrip("/")
KEY = os.environ["API_KEY"]

for sensor in ("temp-01", "hum-01", "lux-01"):
    req = urllib.request.Request(
        f"{BASE}/sensors/{sensor}/history?limit=1000", headers={"x-api-key": KEY}
    )
    rows = json.load(urllib.request.urlopen(req, timeout=60))
    times = [r["measured_at"] for r in rows]
    anomalies = [r for r in rows if r.get("is_anomaly")]
    print(f"{sensor}: записів {len(rows)}, аномалій {len(anomalies)}, "
          f"порядок спадний: {times == sorted(times, reverse=True)}")
    for r in anomalies[:3]:
        print("   приклад аномалії:", r["value"], r["unit"], r["anomaly_reason"])
