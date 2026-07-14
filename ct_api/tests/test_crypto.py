import importlib
import sys

import pytest
from cryptography.fernet import Fernet


def test_encrypt_decrypt_roundtrip(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CT_SECRET_KEY", key)

    # Force fresh import by removing from sys.modules
    for mod in ['app.config', 'app.crypto']:
        if mod in sys.modules:
            del sys.modules[mod]

    from app import config as config_mod  # noqa: F811
    from app import crypto  # noqa: F811

    token = crypto.encrypt_secrets({"password": "s3cret"})
    assert token != "s3cret"
    assert crypto.decrypt_secrets(token) == {"password": "s3cret"}


def test_decrypt_with_wrong_key_fails(monkeypatch):
    from app import crypto
    good = Fernet.generate_key()
    token = Fernet(good).encrypt(b'{"password": "x"}').decode()
    monkeypatch.setattr(crypto, "_fernet", lambda: Fernet(Fernet.generate_key()))
    with pytest.raises(Exception):
        crypto.decrypt_secrets(token)


def test_empty_dict_roundtrips(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CT_SECRET_KEY", key)

    # Force fresh import by removing from sys.modules
    for mod in ['app.config', 'app.crypto']:
        if mod in sys.modules:
            del sys.modules[mod]

    from app import config as config_mod  # noqa: F811
    from app import crypto  # noqa: F811

    token = crypto.encrypt_secrets({})
    assert crypto.decrypt_secrets(token) == {}
