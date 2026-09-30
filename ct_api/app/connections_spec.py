"""Single source of truth for which fields each connection type has, and which
of those are secret. The UI mirrors this in ct_config/src/lib/connectionSpec.ts."""

CONN_SPECS: dict[str, dict] = {
    "db2": {
        "params": ["host", "port", "database", "user"],
        "secrets": ["password"],
    },
    "postgres": {
        "params": ["instance", "db", "user"],
        "secrets": ["password"],
    },
    "clickhouse": {
        "params": ["host", "port", "user", "database", "secure"],
        "secrets": ["password"],
    },
    "csv": {
        # A drop folder, not a server: `root` is the mounted directory a feed's
        # source_config.file is resolved against. Nothing secret to hold.
        "params": ["root"],
        "secrets": [],
    },
    "snowflake": {
        # private key stays a mounted file path (not stored); only passphrase is secret
        "params": ["account", "user", "warehouse", "role", "database", "private_key_path"],
        "secrets": ["passphrase"],
    },
}

CONN_TYPES: tuple[str, ...] = tuple(CONN_SPECS.keys())


def _spec(conn_type: str) -> dict:
    spec = CONN_SPECS.get(conn_type)
    if spec is None:
        raise ValueError(f"Unknown conn_type {conn_type!r}. Known: {sorted(CONN_SPECS)}")
    return spec


def split_fields(conn_type: str, values: dict) -> tuple[dict, dict]:
    """Split a flat field dict into (params, secrets), dropping unknown keys."""
    spec = _spec(conn_type)
    params = {k: values[k] for k in spec["params"] if k in values}
    secrets = {k: values[k] for k in spec["secrets"] if k in values}
    return params, secrets


def secret_field_names(conn_type: str) -> list[str]:
    return list(_spec(conn_type)["secrets"])
