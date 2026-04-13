# Dockerize Config API and Config UI

## Summary

Add `ct-api` (FastAPI) and `ct-config` (React/Vite) as Docker services to the existing `docker-compose.yml`, bringing all four services under a single `docker compose up`.

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────┐
│  ct-config  │────>│   ct-api     │────>│  Cloud SQL   │
│  (nginx)    │ /api│  (FastAPI)   │     │  (PostgreSQL)│
│  :5173      │     │  :8001       │     │  via connector│
└─────────────┘     └─────────────┘     └──────────────┘
                          ^
                          │ loads mappings
                    ┌─────────────┐     ┌─────────────┐
                    │ cdc-service  │────>│    redis     │
                    │ (Python)     │     │    :6379     │
                    └─────────────┘     └─────────────┘
```

All four services share the `ct_default` Docker network.

## Service: ct-api

- **Dockerfile:** `ct_api/Dockerfile` (new)
- **Base image:** `python:3.12-slim`
- **Database connection:** Google Cloud SQL Python Connector (`cloud-sql-python-connector[asyncpg]`) -- connects directly to Cloud SQL, no proxy needed.
- **Credentials:** Service account key `csnx-test-42670ac109b3.json` mounted as a read-only volume. `GOOGLE_APPLICATION_CREDENTIALS` env var points to the mount path.
- **Port:** 8001
- **Health check:** `GET /health`
- **Environment variables:**
  - `CLOUD_SQL_INSTANCE=csnx-test:us-central1:prodbox`
  - `DB_NAME=ct_config`
  - `DB_USER=csnx`
  - `DB_PASSWORD=<from .env or inline>`
  - `GOOGLE_APPLICATION_CREDENTIALS=/app/credentials.json`

## Service: ct-config

- **Dockerfile:** `ct_config/Dockerfile` (new)
- **Multi-stage build:**
  - Stage 1: `node:20-alpine` -- `npm ci && npm run build` produces `dist/`
  - Stage 2: `nginx:alpine` -- serves static files from `dist/`, reverse-proxies `/api/` to `ct-api:8001`
- **Nginx config:** `ct_config/nginx.conf` (new) -- serves SPA with `try_files $uri /index.html`, proxies `/api/` upstream.
- **Port:** 5173 (matches current dev setup)
- **Depends on:** `ct-api`

## Changes to existing services

- **cdc-service:** Change `CT_API_URL` from `http://host.docker.internal:8001/api/v1` to `http://ct-api:8001/api/v1` (internal Docker networking). Remove `extra_hosts` mapping since it's no longer needed.

## docker-compose.yml additions

```yaml
ct-api:
  build: ./ct_api
  ports:
    - "8001:8001"
  environment:
    CLOUD_SQL_INSTANCE: csnx-test:us-central1:prodbox
    DB_NAME: ct_config
    DB_USER: csnx
    DB_PASSWORD: ${DB_PASSWORD}
    GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json
  volumes:
    - ./csnx-test-42670ac109b3.json:/app/credentials.json:ro
  healthcheck:
    test: ["CMD", "curl", "-f", "http://localhost:8001/health"]
    interval: 10s
    timeout: 5s
    retries: 5
  restart: unless-stopped

ct-config:
  build: ./ct_config
  ports:
    - "5173:5173"
  depends_on:
    ct-api:
      condition: service_healthy
  restart: unless-stopped
```

Update `cdc-service`:
```yaml
cdc-service:
  environment:
    CT_API_URL: http://ct-api:8001/api/v1
  depends_on:
    redis:
      condition: service_healthy
    ct-api:
      condition: service_healthy
```

## New files

| File | Purpose |
|------|---------|
| `ct_api/Dockerfile` | Python 3.12 container for FastAPI |
| `ct_config/Dockerfile` | Multi-stage Node build + nginx |
| `ct_config/nginx.conf` | SPA serving + API reverse proxy |

## Files modified

| File | Change |
|------|--------|
| `docker-compose.yml` | Add ct-api and ct-config services, update cdc-service |
| `.gitignore` | Already updated to exclude JSON key files |
