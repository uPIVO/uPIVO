"""Криптографические примитивы для эфемерного импорта подписок (HKDF, Fernet, PKCE)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

_HKDF_SALT = b"upivo:source-import:tg-handshake:salt:v1"
_HKDF_INFO = b"upivo:source-import:tg-handshake:fernet:v1"
_PHONE_HKDF_SALT = b"upivo:source-import:phone-hash:salt:v1"
_PHONE_HKDF_INFO = b"upivo:source-import:phone-hash:hmac:v1"
_PHONE_NON_DIGIT_RE = re.compile(r"[^\d+]")


class HandshakeDecryptionError(ValueError):
    """Ошибка расшифровки или невалидный формат зашифрованного handshake."""


def derive_fernet_key(secret: str) -> bytes:
    """Выводит 32-байтовый urlsafe-base64 ключ Fernet через HKDF-SHA256."""
    if not secret or not secret.strip():
        raise ValueError("Секрет для HKDF не может быть пустым")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    return base64.urlsafe_b64encode(hkdf.derive(secret.encode("utf-8")))


def encrypt_json(payload: dict[str, Any], secret: str) -> str:
    """Шифрует JSON-словарь через Fernet с ключом, выведенным HKDF-SHA256."""
    fernet = Fernet(derive_fernet_key(secret))
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return fernet.encrypt(raw).decode("ascii")


def decrypt_json(token: str, secret: str) -> dict[str, Any]:
    """Расшифровывает Fernet-токен в JSON-словарь."""
    if not token or not isinstance(token, str):
        raise HandshakeDecryptionError("Пустой зашифрованный payload")
    fernet = Fernet(derive_fernet_key(secret))
    try:
        raw = fernet.decrypt(token.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, UnicodeDecodeError) as exc:
        raise HandshakeDecryptionError("Не удалось расшифровать handshake") from exc
    if not isinstance(parsed, dict):
        raise HandshakeDecryptionError("Некорректный формат расшифрованного handshake")
    return parsed


def normalize_phone(phone: str) -> str:
    """Нормализует телефон к формату +<цифры> для консистентного хеширования и Telethon."""
    cleaned = _PHONE_NON_DIGIT_RE.sub("", (phone or "").strip())
    digits = cleaned.lstrip("+")
    if not digits or not digits.isdigit() or len(digits) < 5 or len(digits) > 20:
        raise ValueError(
            "Укажите корректный номер телефона в международном формате, например +79991234567"
        )
    return f"+{digits}"


def _derive_phone_hmac_key(secret: str) -> bytes:
    """Выводит отдельный 32-байтовый ключ HMAC-SHA256 для хеширования телефонов."""
    if not secret or not secret.strip():
        raise ValueError("Секрет для HKDF не может быть пустым")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_PHONE_HKDF_SALT,
        info=_PHONE_HKDF_INFO,
    )
    return hkdf.derive(secret.encode("utf-8"))


def hash_phone(phone: str, *, secret: str | None = None) -> str:
    """Возвращает keyed HMAC-SHA256 hex-дайджест нормализованного номера телефона."""
    normalized = normalize_phone(phone)
    raw_secret = (
        secret if secret is not None else get_settings().auth_token_secret.get_secret_value()
    )
    key = _derive_phone_hmac_key(raw_secret)
    return hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_pkce_pair() -> tuple[str, str]:
    """Генерирует пару (code_verifier, code_challenge) для OAuth2 PKCE (S256)."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge
