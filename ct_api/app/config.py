from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Cloud SQL instance connection name (e.g., project:region:instance). Used only
    # when pg_host is not set (the Cloud SQL Connector path, kept for rollback).
    cloud_sql_instance: str = "csnx-test:us-central1:prodbox"
    db_name: str = "ct_config"
    db_data_name: str = "ct_data"
    db_user: str = "csnx"
    db_password: str = ""

    # Plain Postgres (the Docker container now, Azure later). When PG_HOST is set the
    # services connect directly with asyncpg and the Cloud SQL Connector is not used.
    pg_host: str | None = None
    pg_port: int = 5432
    pg_sslmode: str = "disable"  # asyncpg ssl mode: disable | prefer | require | verify-ca | verify-full

    echo_sql: bool = False
    secret_key: str = Field(default="", validation_alias="CT_SECRET_KEY")  # base64 32-byte Fernet key; env CT_SECRET_KEY
    internal_token: str = Field(default="", validation_alias="CT_INTERNAL_TOKEN")  # gates /resolved endpoints; env CT_INTERNAL_TOKEN

    model_config = {"env_file": ".env", "extra": "ignore"}

    @property
    def uses_plain_postgres(self) -> bool:
        return bool(self.pg_host)

    def _url(self, database: str) -> str:
        # quote_plus: the password may contain characters that are URL-significant
        return (
            f"postgresql+asyncpg://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.pg_host}:{self.pg_port}/{database}"
        )

    @property
    def database_url(self) -> str:
        """ct_config URL for the plain path (and for Alembic, whose env.py reads it)."""
        return self._url(self.db_name)

    @property
    def ct_data_url(self) -> str:
        return self._url(self.db_data_name)

    @property
    def asyncpg_connect_args(self) -> dict:
        """ssl handed to asyncpg explicitly rather than via the URL query string."""
        return {"ssl": self.pg_sslmode}


settings = Settings()
