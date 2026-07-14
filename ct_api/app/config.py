from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Cloud SQL instance connection name (e.g., project:region:instance)
    cloud_sql_instance: str = "csnx-test:us-central1:prodbox"
    db_name: str = "ct_config"
    db_user: str = "csnx"
    db_password: str = ""
    echo_sql: bool = False
    secret_key: str = Field(default="", validation_alias="CT_SECRET_KEY")  # base64 32-byte Fernet key; env CT_SECRET_KEY
    internal_token: str = Field(default="", validation_alias="CT_INTERNAL_TOKEN")  # gates /resolved endpoints; env CT_INTERNAL_TOKEN

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
