import asyncio
from google.cloud.sql.connector import Connector
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.config import settings

_connector: Connector | None = None


async def _get_conn():
    global _connector
    if _connector is None:
        _connector = Connector(loop=asyncio.get_running_loop())
    return await _connector.connect_async(
        settings.cloud_sql_instance,
        "asyncpg",
        user=settings.db_user,
        password=settings.db_password,
        db=settings.db_name,
    )


if settings.uses_plain_postgres:
    # Docker / Azure: direct asyncpg connection, no Cloud SQL Connector involved.
    engine = create_async_engine(
        settings.database_url,
        connect_args=settings.asyncpg_connect_args,
        echo=settings.echo_sql,
        pool_pre_ping=True,
    )
else:
    engine = create_async_engine(
        "postgresql+asyncpg://",
        async_creator=_get_conn,
        echo=settings.echo_sql,
    )

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    async with async_session() as session:
        yield session


async def close_connector():
    global _connector
    if _connector is not None:
        await _connector.close_async()
        _connector = None
