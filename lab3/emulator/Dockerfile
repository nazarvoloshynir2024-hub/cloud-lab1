FROM python:3.12.6-slim-bookworm

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY emulator.py .
# Типова конфігурація; для власної змонтуйте файл і задайте CONFIG_PATH
COPY config.example.json /app/config.json

RUN useradd --create-home appuser
USER appuser

# API_BASE_URL, API_KEY і DURATION_SECONDS задаються змінними середовища
CMD ["python", "emulator.py"]
