from app.models.connection import Connection
from app.models.batch_feed import BatchFeed


def test_connection_columns():
    cols = set(Connection.__table__.columns.keys())
    assert {"id", "name", "conn_type", "params", "secrets_encrypted", "enabled"} <= cols


def test_connection_name_unique():
    uniques = [c.name for c in Connection.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    assert "connections_name_key" in uniques


def test_batch_feed_has_connection_fks():
    cols = set(BatchFeed.__table__.columns.keys())
    assert "source_connection_id" in cols
    assert "target_connection_id" in cols
