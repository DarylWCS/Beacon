"""Symmetric encryption for connection secrets, keyed by CT_SECRET_KEY."""
import json
from functools import lru_cache

from cryptography.fernet import Fernet

from app.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    if not settings.secret_key:
        raise RuntimeError("CT_SECRET_KEY is not set; cannot encrypt/decrypt secrets")
    return Fernet(settings.secret_key.encode())


def encrypt_secrets(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_secrets(token: str) -> dict:
    if not token:
        return {}
    return json.loads(_fernet().decrypt(token.encode()).decode())
