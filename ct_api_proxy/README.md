# ct-api-proxy

The public HTTPS endpoint of Control Tower's external APIs: one hostname, its own
certificate, nothing from Beacon or ct-config behind it (OData spec, decision 11).

| Path | Goes to | For |
|---|---|---|
| `/odata/v1/...` | `ct-odata:8004` | Power BI / Excel OData feed |
| `/v1/...` | `ct-query:8003` | JSON / CSV query API |
| anything else | 404 | `/healthz` of either service stays internal |

It is [Caddy](https://caddyserver.com/) with the `Caddyfile` in this folder, run by the
`ct-api-proxy` compose service. HTTP on port 80 redirects to HTTPS on 443.

## Settings (`.env` at the repo root)

| Variable | Default | Meaning |
|---|---|---|
| `API_PUBLIC_HOST` | `localhost` | The API's hostname, e.g. `api.example.com`. |
| `API_TLS` | `internal` | Where the certificate comes from (below). |
| `API_PROXY_HTTPS_PORT` / `API_PROXY_HTTP_PORT` | `443` / `80` | Host ports, if those are taken. |
| `ODATA_PUBLIC_URL` | `http://localhost:8004/odata/v1` | Set it to `https://<API_PUBLIC_HOST>/odata/v1`: ct-config shows it and puts it in the Power BI connection. |
| `ODATA_TOKEN_SECRET` | random per start | Signs OData paging tokens. Set it (`python -c "import secrets; print(secrets.token_hex(32))"`) so a restart does not break a refresh in progress. |

After changing them: `docker compose up -d ct-api-proxy ct-api ct-odata`.

## Certificates

**Local testing** (`API_TLS=internal`, the default). Caddy makes its own CA and a
certificate for `localhost`. Browsers and Power BI reject it until Windows trusts that CA:

```powershell
docker compose cp ct-api-proxy:/data/caddy/pki/authorities/local/root.crt caddy-local-root.crt
certutil -addstore -user Root caddy-local-root.crt      # current user only; remove later with certmgr.msc
```

**Public host with Let's Encrypt** (`API_TLS=you@example.com`). The DNS name in
`API_PUBLIC_HOST` must point at this machine and ports 80 and 443 must be reachable from
the internet; Caddy gets and renews the certificate itself and keeps it in the
`caddy-data` volume.

**A customer's certificate** (`API_TLS=/certs/cert.pem /certs/key.pem`). Put the
full-chain certificate and its key in `ct_api_proxy/certs/` (git ignores the folder's
contents). They are mounted read-only at `/certs`.

## Checks

```bash
curl -i https://<host>/odata/v1/            # 401 with WWW-Authenticate: Basic realm="Control Tower"
curl -i https://<host>/healthz              # 404: health stays internal
curl -i http://<host>/odata/v1/             # 308 redirect to https
```

ct-odata trusts `X-Forwarded-*` (`ODATA_TRUST_PROXY=true`) and is published on
`127.0.0.1:8004` only, so outside callers can reach it through this proxy alone and
cannot fake their address in the audit log.
