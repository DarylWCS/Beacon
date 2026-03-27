from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Cloud SQL instance connection name (e.g., project:region:instance)
    cloud_sql_instance: str = "csnx-test:us-central1:prodbox"
    db_name: str = "ct_config"
    db_user: str = "csnx"
    db_password: str = ""
    echo_sql: bool = False

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
