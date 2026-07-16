import pytest
from sqlalchemy import select
from app.models.app_setting import AppSetting, EVENT_CH_KEY


@pytest.mark.asyncio
async def test_app_setting_insert_and_read(db_session):
    db_session.add(AppSetting(key=EVENT_CH_KEY, value="conn-123"))
    await db_session.commit()
    row = (await db_session.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one()
    assert row.value == "conn-123"


def test_event_key_constant():
    assert EVENT_CH_KEY == "event_clickhouse_connection_id"
