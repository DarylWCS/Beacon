import pytest
from app.connections_spec import CONN_SPECS, CONN_TYPES, split_fields, secret_field_names


def test_known_types():
    assert set(CONN_TYPES) == {"db2", "postgres", "snowflake", "clickhouse", "csv"}


def test_split_fields_db2():
    values = {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}
    params, secrets = split_fields("db2", values)
    assert params == {"host": "h", "port": "50000", "database": "D", "user": "u"}
    assert secrets == {"password": "p"}


def test_split_fields_ignores_unknown_keys():
    params, secrets = split_fields("clickhouse", {"host": "h", "junk": 1, "password": "p"})
    assert "junk" not in params and "junk" not in secrets


def test_secret_field_names():
    assert secret_field_names("snowflake") == ["passphrase"]
    assert secret_field_names("db2") == ["password"]


def test_unknown_type_raises():
    with pytest.raises(ValueError):
        split_fields("oracle", {})
