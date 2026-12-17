# Емулятор датчиків

Чотири датчики, кожен у своєму потоці зі своєю частотою:

| id | тип | одиниця | інтервал |
|----|-----|---------|----------|
| `temp-01` | temperature | C | 50 мс |
| `hum-01` | humidity | % | 70 мс |
| `lux-01` | illuminance | lx | 100 мс |
| `cam-01` | camera (бонус) | B | 15 с |

Інтервал звичайних датчиків має бути в межах 20–100 мс, інакше емулятор не запуститься. Кожне вимірювання йде окремим `POST /measurements`. Кожні 5 секунд і при зупинці в журнал пишеться `sent=... errors=...`. Камеру для завдань 1–6 можна вимкнути через `"enabled": false`.

## Налаштування

Файл `config.json` (копія `config.example.json`) містить датчики та їхні інтервали. Адресу й ключ краще задавати змінними середовища:

- `API_BASE_URL` — адреса приймача без `/measurements`
- `API_KEY` — значення заголовка `x-api-key`
- `DURATION_SECONDS` — скільки працювати (0 — до Ctrl+C)

## Формат повідомлення

```json
{
  "sensor_id": "temp-01",
  "sensor_type": "temperature",
  "value": 22.314,
  "unit": "C",
  "location": {"lat": 49.8397, "lon": 24.0297},
  "measured_at": "2026-12-17T20:15:03.123456Z"
}
```

## Запуск без хмари

```bash
pip install -r requirements.txt
python mock_receiver.py &            # локальний приймач на :8080
cp config.example.json config.json
API_KEY=change-me python emulator.py --duration 30
```

## Запуск у Docker

```bash
docker build -t iot-emulator .
docker run --rm -e API_BASE_URL=https://<id>.execute-api.eu-north-1.amazonaws.com \
  -e API_KEY=<ключ> -e DURATION_SECONDS=300 iot-emulator
```

До локального приймача з контейнера: `-e API_BASE_URL=http://host.docker.internal:8080 -e API_KEY=change-me`.
