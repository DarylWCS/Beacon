FROM python:3.12-slim

# tzdata so APScheduler's CronTrigger can resolve TZ env var to a real zone
# (otherwise zoneinfo silently falls back to UTC).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "service.py"]
