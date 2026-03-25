from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://csnx:password@127.0.0.1:5432/ct_config"
    echo_sql: bool = False

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
