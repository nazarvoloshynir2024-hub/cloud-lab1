"""Бізнес-правила обробки для кожного типу датчика (чисті функції, без I/O).

temperature : перерахунок одиниць (F -> C) + перевірка діапазону + різкий стрибок
humidity    : перевірка діапазону 0..100 % + різкий стрибок
illuminance : перевірка діапазону + різкий стрибок
camera      : перевірка розміру знімка (<= 1 МБ); існування об'єкта в S3
              перевіряє processor.py (там потрібен I/O)
"""
from dataclasses import dataclass


@dataclass
class Result:
    value_norm: float          # значення в нормалізованій одиниці (C, %, lx, B)
    delta_prev: float | None   # відхилення від попереднього вимірювання цього датчика
    anomalies: list            # коди аномалій (порожній список = все гаразд)

    @property
    def is_anomaly(self):
        return bool(self.anomalies)

    @property
    def anomaly_reason(self):
        return ",".join(self.anomalies) if self.anomalies else None


RANGES = {
    "temperature": (-60.0, 70.0),      # °C
    "humidity": (0.0, 100.0),          # %
    "illuminance": (0.0, 130000.0),    # lx (пряме сонце ~100 000)
    "camera": (1.0, 1048576.0),        # байти
}

# Максимально допустима зміна між двома сусідніми вимірюваннями.
MAX_JUMP = {
    "temperature": 5.0,
    "humidity": 20.0,
    "illuminance": 50000.0,
}


def _normalize(sensor_type, value, unit):
    if sensor_type == "temperature" and unit == "F":
        return round((value - 32.0) * 5.0 / 9.0, 3)
    return value


def evaluate(msg, previous_value):
    """msg — провалідоване повідомлення; previous_value — попереднє value_norm цього датчика або None."""
    sensor_type = msg["sensor_type"]
    value_norm = _normalize(sensor_type, msg["value"], msg["unit"])
    lo, hi = RANGES[sensor_type]

    anomalies = []
    if not lo <= value_norm <= hi:
        anomalies.append("out_of_range")

    delta = None
    if previous_value is not None and sensor_type in MAX_JUMP:
        delta = round(value_norm - previous_value, 3)
        if abs(delta) > MAX_JUMP[sensor_type]:
            anomalies.append("sudden_jump")

    return Result(value_norm=value_norm, delta_prev=delta, anomalies=anomalies)
