import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from conn_config import ConnConfig


def test_db2_builds_dsn():
    c = ConnConfig({"conn_type": "db2",
                    "params": {"host": "h", "port": "50000", "database": "D", "user": "u"},
                    "secrets": {"password": "pw"}})
    assert "HOSTNAME=h" in c.db2_dsn and "PWD=pw" in c.db2_dsn and "DATABASE=D" in c.db2_dsn


def test_clickhouse_attributes():
    c = ConnConfig({"conn_type": "clickhouse",
                    "params": {"host": "ch", "port": "8123", "user": "ct", "database": "ct_events", "secure": False},
                    "secrets": {"password": "pw"}})
    assert c.clickhouse_host == "ch"
    assert c.clickhouse_port == 8123
    assert c.clickhouse_secure is False
    assert c.clickhouse_password == "pw"


def test_postgres_attributes():
    c = ConnConfig({"conn_type": "postgres",
                    "params": {"instance": "p:r:i", "db": "ct_data", "user": "csnx"},
                    "secrets": {"password": "pgpw"}})
    assert c.cloud_sql_instance == "p:r:i"
    assert c.db_data_name == "ct_data"
    assert c.db_password == "pgpw"


def test_clickhouse_empty_port_falls_back_to_default():
    # F7: a cleared UI port arrives as "" and must not raise ValueError.
    c = ConnConfig({"conn_type": "clickhouse",
                    "params": {"host": "ch", "port": "", "user": "ct", "database": "d"},
                    "secrets": {}})
    assert c.clickhouse_port == 8123


def test_clickhouse_secure_defaults_false_when_absent():
    # F6: an omitted 'secure' param must NOT silently enable TLS.
    c = ConnConfig({"conn_type": "clickhouse",
                    "params": {"host": "ch", "port": "8123", "user": "ct", "database": "d"},
                    "secrets": {}})
    assert c.clickhouse_secure is False


def test_clickhouse_secure_string_false_is_false():
    # A stored/serialized 'false' string must be honored (plain bool() would be True).
    c = ConnConfig({"conn_type": "clickhouse",
                    "params": {"host": "ch", "port": "8123", "user": "ct", "database": "d", "secure": "false"},
                    "secrets": {}})
    assert c.clickhouse_secure is False


def test_clickhouse_secure_true_enables_tls():
    for val in (True, "true", "1"):
        c = ConnConfig({"conn_type": "clickhouse",
                        "params": {"host": "ch", "port": "8123", "user": "ct", "database": "d", "secure": val},
                        "secrets": {}})
        assert c.clickhouse_secure is True


def test_tenant_id_present_for_every_conn_type(monkeypatch):
    """The ClickHouse sink stamps tenant_id on every snapshot_append and cdc-seed
    row, so a feed pointed at a *connection* needs it here too."""
    monkeypatch.delenv("TENANT_ID", raising=False)
    for conn_type in ("db2", "postgres", "clickhouse", "snowflake"):
        assert ConnConfig({"conn_type": conn_type, "params": {}, "secrets": {}}).tenant_id == 1


def test_tenant_id_honors_env(monkeypatch):
    monkeypatch.setenv("TENANT_ID", "7")
    assert ConnConfig({"conn_type": "clickhouse", "params": {}, "secrets": {}}).tenant_id == 7
