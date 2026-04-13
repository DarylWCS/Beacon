# Dockerize Config API and Config UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add ct-api (FastAPI) and ct-config (React/Vite) as Docker services so all four services run via `docker compose up`.

**Architecture:** Two new Dockerfiles + nginx config. ct-api uses Cloud SQL Python Connector with a mounted service account key. ct-config is a multi-stage build (Node build -> nginx serve) with nginx reverse-proxying `/api/` to ct-api. cdc-service switches from `host.docker.internal` to internal Docker networking.

**Tech Stack:** Python 3.12, FastAPI, asyncpg, cloud-sql-python-connector, Node 20, Vite 6, nginx, Docker Compose

**Spec:** `docs/superpowers/specs/2026-04-13-dockerize-api-and-ui-design.md`

---

### Task 1: Create ct-api Dockerfile

**Files:**
- Create: `ct_api/Dockerfile`

- [ ] **Step 1: Create the Dockerfile**

```dockerfile
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY alembic/ ./alembic/
COPY alembic.ini .
COPY seed.py .

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
```

`curl` is needed for the Docker health check. No other system deps are required -- `asyncpg` and `cloud-sql-python-connector` are pure Python / pre-built wheels.

- [ ] **Step 2: Commit**

```bash
git add ct_api/Dockerfile
git commit -m "feat: add Dockerfile for Config API"
```

---

### Task 2: Create ct-config nginx config

**Files:**
- Create: `ct_config/nginx.conf`

- [ ] **Step 1: Create nginx.conf**

This config serves the Vite SPA and reverse-proxies `/api/` requests to the ct-api container.

```nginx
server {
    listen 5173;
    root /usr/share/nginx/html;
    index index.html;

    location /api/ {
        proxy_pass http://ct-api:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Key points:
- Port 5173 matches the existing dev server port
- `/api/` proxies to `ct-api:8001` using Docker service name resolution
- `try_files` ensures client-side routing works (all non-file paths serve `index.html`)

- [ ] **Step 2: Commit**

```bash
git add ct_config/nginx.conf
git commit -m "feat: add nginx config for Config UI container"
```

---

### Task 3: Create ct-config Dockerfile

**Files:**
- Create: `ct_config/Dockerfile`
- Create: `ct_config/.dockerignore`

- [ ] **Step 1: Create .dockerignore**

Prevents copying `node_modules` into the build context (they get installed fresh inside the container).

```
node_modules
dist
```

- [ ] **Step 2: Create the multi-stage Dockerfile**

```dockerfile
FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 5173
```

Stage 1 builds the Vite app. Stage 2 copies the static output into nginx alongside the custom config.

- [ ] **Step 3: Commit**

```bash
git add ct_config/Dockerfile ct_config/.dockerignore
git commit -m "feat: add Dockerfile for Config UI"
```

---

### Task 4: Update docker-compose.yml

**Files:**
- Modify: `docker-compose.yml`

- [ ] **Step 1: Add ct-api and ct-config services, update cdc-service**

The full updated `docker-compose.yml`:

```yaml
services:
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    volumes:
      - redis-data:/data
    command: redis-server --appendonly yes
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 5

  ct-api:
    build:
      context: ./ct_api
      dockerfile: Dockerfile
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
      start_period: 15s
    restart: unless-stopped

  ct-config:
    build:
      context: ./ct_config
      dockerfile: Dockerfile
    ports:
      - "5173:5173"
    depends_on:
      ct-api:
        condition: service_healthy
    restart: unless-stopped

  cdc-service:
    build:
      context: ./ct_csnx
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
      ct-api:
        condition: service_healthy
    environment:
      DB2_DSN: "DATABASE=CSNXCQA;HOSTNAME=34.60.17.146;PORT=50000;PROTOCOL=TCPIP;UID=db2inst1;PWD=WC55pwd1"
      REDIS_URL: redis://redis:6379
      OUTPUT_STREAM: ct.events
      CT_API_URL: http://ct-api:8001/api/v1
      CDC_CONTROL_SCHEMA: ASN
      CDC_SOURCE_TABLES: "CSNX.SCWT_ITEM_MOVEMENT,CSNX.SCWT_TASK,CSNX.SCWT_ADJUSTMENT,CSNX.SCWT_ASSIGN_DETAIL,CSNX.SCWT_ASSIGN_HEADER"
      CDC_POLL_INTERVAL_S: "1.0"
      MAPPING_REFRESH_INTERVAL_S: "30"
    restart: unless-stopped

volumes:
  redis-data:
```

Changes from the original:
- **Added `ct-api`:** Builds from `ct_api/Dockerfile`, mounts service account key, health check on `/health`
- **Added `ct-config`:** Builds from `ct_config/Dockerfile`, depends on ct-api being healthy
- **Updated `cdc-service`:**
  - `CT_API_URL` changed from `http://host.docker.internal:8001/api/v1` to `http://ct-api:8001/api/v1`
  - Added `ct-api` as a dependency (waits for healthy)
  - Removed `extra_hosts` (no longer needed)

The `DB_PASSWORD` is read from a `.env` file at the project root via Docker Compose's variable substitution (`${DB_PASSWORD}`).

- [ ] **Step 2: Create root .env file with the DB password**

Create `.env` in the project root (already gitignored):

```
DB_PASSWORD=<the actual password from ct_api's config>
```

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml
git commit -m "feat: add ct-api and ct-config to docker-compose, use internal networking for cdc-service"
```

---

### Task 5: Build and verify all services

- [ ] **Step 1: Bring down existing containers**

```bash
docker compose down
```

- [ ] **Step 2: Build and start all services**

```bash
docker compose up -d --build
```

Expected: All four services build and start. Watch for:
- `ct-api` image builds successfully (pip install, copy app)
- `ct-config` image builds successfully (npm ci, vite build, nginx)
- Redis starts and becomes healthy
- ct-api starts and becomes healthy (health check passes)
- ct-config starts after ct-api is healthy
- cdc-service starts after both redis and ct-api are healthy

- [ ] **Step 3: Verify all containers are running**

```bash
docker compose ps
```

Expected output shows 4 services, all "Up" with redis and ct-api showing "(healthy)".

- [ ] **Step 4: Test the API health endpoint**

```bash
curl http://localhost:8001/health
```

Expected: `{"status":"ok"}`

- [ ] **Step 5: Test the UI serves and proxies correctly**

```bash
curl -s http://localhost:5173/ | head -5
```

Expected: HTML containing `<title>Control Tower Config</title>`

```bash
curl -s http://localhost:5173/api/v1/event-types
```

Expected: JSON array (empty `[]` or populated data) -- confirms nginx proxies to ct-api successfully.

- [ ] **Step 6: Check cdc-service logs for successful mapping load**

```bash
docker compose logs cdc-service --tail 20
```

Expected: No more `ConnectionError` for `host.docker.internal:8001`. Should show successful mapping refresh (or "No active CDC mappings" if none are configured yet, but no connection errors).

- [ ] **Step 7: Open browser and verify UI**

Open http://localhost:5173 in a browser. Verify:
- Page loads with the Control Tower Config UI
- Navigation works (click sidebar items)
- Data loads from the API (event types, CDC mappings, etc.)
