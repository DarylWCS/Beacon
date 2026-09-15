import pytest
from sqlalchemy import select

from app.models.api_client import ApiClient


@pytest.mark.asyncio
async def test_api_client_defaults(db_session):
    c = ApiClient(name="anylogistix", key_prefix="ctq_abcd1234",
                  key_hash="a" * 64, scopes=["dataset:*", "sql"])
    db_session.add(c)
    await db_session.commit()
    row = (await db_session.execute(
        select(ApiClient).where(ApiClient.name == "anylogistix"))).scalar_one()
    assert row.enabled is True
    assert row.rate_limit_per_min == 120
    assert row.max_result_rows == 100_000
    assert row.revoked_at is None
    assert row.scopes == ["dataset:*", "sql"]
