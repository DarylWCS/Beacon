import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Config API (internal)
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    client_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("CLIENT_REFRESH_INTERVAL_S", "30")))
    settings_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("SETTINGS_REFRESH_INTERVAL_S", "60")))
    catalog_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("CATALOG_REFRESH_INTERVAL_S", "60")))

    # HTTP
    api_host: str = field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: int(os.getenv("API_PORT", "8004")))
    # Base of @odata.context / nextLink, e.g. https://api.example.com/odata/v1. Blank:
    # built from the request (and X-Forwarded-* when trust_proxy is on).
    public_url: str = field(default_factory=lambda: os.getenv("ODATA_PUBLIC_URL", "").rstrip("/"))
    # Only behind ct-api-proxy: take scheme, host and client address from X-Forwarded-*.
    trust_proxy: bool = field(default_factory=lambda: os.getenv("ODATA_TRUST_PROXY", "false").lower() == "true")

    # Signs $skiptoken values. Blank: a random secret per process (tokens die on restart).
    token_secret: str = field(default_factory=lambda: os.getenv("ODATA_TOKEN_SECRET", ""))
    # Nightly catalogue check, HH:MM in the tenant's zone; blank turns it off.
    check_at: str = field(default_factory=lambda: os.getenv("ODATA_CHECK_AT", "02:45"))

    # ClickHouse fallback for the audit connection only (the data connection has none)
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8123")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true")

    # Limits / audit
    query_timeout_s: int = field(default_factory=lambda: int(os.getenv("QUERY_TIMEOUT_S", "120")))
    audit_flush_interval_s: float = field(default_factory=lambda: float(os.getenv("AUDIT_FLUSH_INTERVAL_S", "5")))
    audit_batch_size: int = field(default_factory=lambda: int(os.getenv("AUDIT_BATCH_SIZE", "200")))
