# Емулятор датчиків

Чотири датчики, кожен у своєму потоці зі своєю частотою:

| id | тип | параметр | одиниця | частота (за замовчуванням) |
|----|-----|----------|---------|----------------------------|
| `temp-01` | temperature | температура | `C` (або `F`) | 50 мс |
| `hum-01` | humidity | відносна вологість | `%` | 70 мс |
| `lux-01` | illuminance | освітленість | `lx` | 100 мс |
| `cam-01` | camera | знімок (бонус 7) | `B` (розмір) | 15 с |

Частота звичайних датчиків: **20–100 мс** (`interval_ms`), камери: **10–30 с** (`interval_s`) —
вихід за діапазон зупиняє запуск із помилкою. Кожне вимірювання — окремий `POST /measurements`.
Раз на 5 с і при зупинці емулятор пише в журнал `sent=… errors=… dropped=…`
(`dropped` — вимірювання, пропущені, бо приймач не встигав відповідати).

Значення — випадкове блукання в реалістичних межах із рідкісними (0,5 %) сплесками-«збоями»,
щоб на обробці було видно аномалії.

## Конфігурація

Файл `config.json` (шлях — `--config` або `CONFIG_PATH`). Скопіюйте `config.example.json`.

| Ключ | Призначення | Змінна середовища |
|------|-------------|-------------------|
| `api_base_url` | адреса приймача без `/measurements` | `API_BASE_URL` |
| `api_key` | значення заголовка `x-api-key` | `API_KEY` |
| `duration_seconds` | скільки працювати (0 = до Ctrl+C) | `DURATION_SECONDS` |
| `sensors[]` | `id`, `type`, `unit`, `interval_ms`/`interval_s`, `location`, `enabled` | — |

Ключ краще передавати змінною середовища: `config.json` у `.gitignore`, але не варто тримати секрети у файлах.
Камеру вимикають через `"enabled": false` (для завдань 1–6 вона не потрібна).

## Запуск локально без хмари

```bash
pip install -r requirements.txt
python mock_receiver.py &                  # локальний приймач на :8080 (та сама валідація, що в Lambda)
cp config.example.json config.json
API_KEY=change-me python emulator.py --duration 30
```

## Запуск у Docker

```bash
docker build -t iot-emulator .
docker run --rm \
  -e API_BASE_URL=https://<id>.execute-api.eu-north-1.amazonaws.com \
  -e API_KEY=<ключ> \
  -e DURATION_SECONDS=300 \
  iot-emulator
```

Власний конфіг: `-v "$PWD/config.json:/app/config.json:ro"`.
До локального `mock_receiver.py` з контейнера: `-e API_BASE_URL=http://host.docker.internal:8080 -e API_KEY=change-me`.

## Формат повідомлення

```json
{
  "sensor_id": "temp-01",
  "sensor_type": "temperature",
  "value": 22.314,
  "unit": "C",
  "location": { "lat": 49.8397, "lon": 24.0297 },
  "measured_at": "2026-12-17T20:15:03.123456Z"
}
```

Для камери додатково `object_key` (ключ знімка в S3, отриманий із `POST /upload-url`) — див. [`../docs/BLOB.md`](../docs/BLOB.md).
