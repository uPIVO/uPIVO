"""HMAC-SHA256 подпись и проверка candidate_token для кандидатов источников."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Collection
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.models.enums import SourceType

CANDIDATE_TOKEN_TTL_SECONDS = 30 * 60
EXPIRED_OR_INVALID_TOKEN_MESSAGE = "Список устарел, обновите поиск и попробуйте снова"
_CANDIDATE_TOKEN_HKDF_SALT = b"upivo:source-discovery:candidate-token:salt:v1"
_CANDIDATE_TOKEN_HKDF_INFO = b"upivo:source-discovery:candidate-token:v1"


class InvalidCandidateTokenError(ValueError):
    """Невалидный, подделанный, просроченный или чужой candidate_token."""

    def __init__(self, message: str = EXPIRED_OR_INVALID_TOKEN_MESSAGE) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CandidateTokenPayload:
    """Проверенные данные кандидата, извлечённые из candidate_token."""

    platform: SourceType
    external_id: str
    canonical_url: str
    title: str
    scope: str
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def _derive_candidate_token_key(secret: str) -> bytes:
    """Выводит отдельный 32-байтовый ключ HMAC через HKDF-SHA256 с domain separation."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_CANDIDATE_TOKEN_HKDF_SALT,
        info=_CANDIDATE_TOKEN_HKDF_INFO,
    )
    return hkdf.derive(secret.encode("utf-8"))


def _compute_signature(encoded_payload: str, secret: str) -> str:
    derived_key = _derive_candidate_token_key(secret)
    digest = hmac.new(
        derived_key,
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _b64url_encode(digest)


def sign_candidate_token(
    *,
    platform: SourceType | str,
    external_id: str,
    canonical_url: str,
    title: str,
    scope: str,
    secret: str,
    ttl_seconds: int = CANDIDATE_TOKEN_TTL_SECONDS,
    now: int | None = None,
) -> str:
    """Подписывает данные кандидата через HMAC-SHA256 с привязкой к scope и сроку действия."""
    if not secret:
        raise ValueError("Секрет подписи candidate_token не может быть пустым")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds должен быть положительным")

    platform_value = platform.value if isinstance(platform, SourceType) else str(platform).strip()
    SourceType(platform_value)  # Валидируем допустимость платформы.

    current_ts = int(time.time()) if now is None else int(now)
    payload = {
        "platform": platform_value,
        "external_id": external_id.strip(),
        "canonical_url": canonical_url.strip(),
        "title": title.strip()[:255],
        "scope": scope.strip(),
        "exp": current_ts + int(ttl_seconds),
    }
    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    encoded_payload = _b64url_encode(raw_json.encode("utf-8"))
    signature = _compute_signature(encoded_payload, secret)
    return f"{encoded_payload}.{signature}"


def verify_candidate_token(
    token: str,
    *,
    secret: str,
    allowed_scopes: Collection[str],
    now: int | None = None,
) -> CandidateTokenPayload:
    """Проверяет подпись, TTL и scope токена кандидата; при ошибке кидает ValueError."""
    if not secret or not token or not isinstance(token, str) or "." not in token:
        raise InvalidCandidateTokenError()
    parts = token.split(".")
    if len(parts) != 2:
        raise InvalidCandidateTokenError()

    encoded_payload, provided_sig = parts
    if not encoded_payload or not provided_sig:
        raise InvalidCandidateTokenError()

    expected_sig = _compute_signature(encoded_payload, secret)
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise InvalidCandidateTokenError()

    try:
        decoded = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidCandidateTokenError() from exc

    if not isinstance(decoded, dict):
        raise InvalidCandidateTokenError()

    try:
        platform = SourceType(str(decoded["platform"]))
        external_id = str(decoded["external_id"]).strip()
        canonical_url = str(decoded["canonical_url"]).strip()
        title = str(decoded["title"]).strip()
        scope = str(decoded["scope"]).strip()
        exp = int(decoded["exp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidCandidateTokenError() from exc

    if not external_id or not canonical_url or not title or not scope:
        raise InvalidCandidateTokenError()

    current_ts = int(time.time()) if now is None else int(now)
    if exp <= current_ts:
        raise InvalidCandidateTokenError()

    if scope not in allowed_scopes:
        raise InvalidCandidateTokenError()

    return CandidateTokenPayload(
        platform=platform,
        external_id=external_id,
        canonical_url=canonical_url,
        title=title[:255],
        scope=scope,
        exp=exp,
    )
