FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Houseplant, the ClickHouse migration runner the schema manager drives as a subprocess
# (app/schema/houseplant.py). Its own venv: it pins python-dotenv, pyyaml and typer below
# what ct-api uses.
RUN python -m venv /opt/houseplant && /opt/houseplant/bin/pip install --no-cache-dir houseplant==0.2.5

COPY app/ ./app/
COPY alembic/ ./alembic/
COPY alembic.ini .
COPY seed.py .

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
