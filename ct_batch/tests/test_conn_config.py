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
