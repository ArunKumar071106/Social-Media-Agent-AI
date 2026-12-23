"""Encrypts access tokens before they reach the database. Create a key with: python -m app.crypto"""

import json

from cryptography.fernet import Fernet

from app.config import get_settings


def _box() -> Fernet:
    return Fernet(get_settings().token_encryption_key.encode())


def encrypt(tokens: dict) -> str:
    return _box().encrypt(json.dumps(tokens).encode()).decode()


def decrypt(value: str) -> dict:
    return json.loads(_box().decrypt(value.encode()))


if __name__ == "__main__":
    print(Fernet.generate_key().decode())
