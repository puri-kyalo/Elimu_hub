"""Field-level encryption (Fernet/AES-128-CBC + HMAC) with key rotation. Pure: keys are passed in."""
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

PREFIX = "enc1:"


def _multi(keys):
    if not keys:
        raise RuntimeError("FIELD_ENCRYPTION_KEYS is empty; refusing to store sensitive data unencrypted.")
    return MultiFernet([Fernet(k if isinstance(k, bytes) else k.encode()) for k in keys])


def encrypt(value: str, keys) -> str:
    if value is None or value == "":
        return value
    if value.startswith(PREFIX):
        return value
    return PREFIX + _multi(keys).encrypt(value.encode()).decode()


def decrypt(value: str, keys) -> str:
    if not value or not value.startswith(PREFIX):
        return value  # blank, or legacy plaintext row not yet re-saved
    try:
        return _multi(keys).decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("Cannot decrypt field: wrong or missing key.") from exc


def rotate(value: str, keys) -> str:
    """Re-encrypt with the newest key (first in the list)."""
    return PREFIX + _multi(keys).rotate(value[len(PREFIX):].encode()).decode()
