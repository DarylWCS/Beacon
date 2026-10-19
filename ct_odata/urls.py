"""Public URLs and the caller's address, behind ct-api-proxy or not.

@odata.context and @odata.nextLink must name the URL the client used, which behind the
proxy is https://<API_PUBLIC_HOST>/odata/v1, not ct-odata's own http://...:8004.
ODATA_PUBLIC_URL wins; else X-Forwarded-Proto / -Host when ODATA_TRUST_PROXY is on;
else the request's own URL. X-Forwarded-For is believed only from the proxy.
"""

from fastapi import Request

SERVICE_PATH = "/odata/v1"


def service_root(request: Request, cfg) -> str:
    if cfg.public_url:
        return cfg.public_url
    scheme, host = request.url.scheme, request.headers.get("host", request.url.netloc)
    if cfg.trust_proxy:
        scheme = request.headers.get("x-forwarded-proto", scheme).split(",")[0].strip()
        host = request.headers.get("x-forwarded-host", host).split(",")[0].strip()
    return f"{scheme}://{host}{SERVICE_PATH}"


def client_ip(request: Request, cfg) -> str:
    if cfg.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""
