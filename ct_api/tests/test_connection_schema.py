import pytest
from pydantic import ValidationError
from app.schemas.connection import ConnectionCreate, ConnectionResponse


def test_create_valid():
    c = ConnectionCreate(
        name="db2-prod", conn_type="db2",
        fields={"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"},
    )
    assert c.conn_type == "db2"
    assert c.fields["password"] == "p"


def test_create_rejects_unknown_type():
    with pytest.raises(ValidationError):
        ConnectionCreate(name="x", conn_type="oracle", fields={})


def test_response_never_exposes_secret_values():
    fields = ConnectionResponse.model_fields
    assert "has_secret" in fields
    assert "secrets_encrypted" not in fields
    assert "fields" not in fields  # response uses params + has_secret, not raw fields
