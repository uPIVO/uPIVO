"""Тесты HMAC-SHA256 подписи и проверки candidate_token."""

from __future__ import annotations

import base64
import json

import pytest

from app.models.enums import SourceType
from app.services.source_discovery.tokens import (
    CANDIDATE_TOKEN_TTL_SECONDS,
    EXPIRED_OR_INVALID_TOKEN_MESSAGE,
    InvalidCandidateTokenError,
    sign_candidate_token,
    verify_candidate_token,
)

SECRET = "a-very-strong-test-secret-key-at-least-32-chars"


def test_sign_and_verify_public_token() -> None:
    now = 1_700_000_000
    token = sign_candidate_token(
        platform=SourceType.HABR,
        external_id="hubs:python",
        canonical_url="https://habr.com/ru/rss/hubs/python/articles/",
        title="Python",
        scope="public",
        secret=SECRET,
        now=now,
    )
    payload = verify_candidate_token(
        token,
        secret=SECRET,
        allowed_scopes={"42", "public"},
        now=now + 60,
    )
    assert payload.platform is SourceType.HABR
    assert payload.external_id == "hubs:python"
    assert payload.canonical_url == "https://habr.com/ru/rss/hubs/python/articles/"
    assert payload.title == "Python"
    assert payload.scope == "public"
    assert payload.exp == now + CANDIDATE_TOKEN_TTL_SECONDS


def test_user_scoped_token_rejected_for_another_user() -> None:
    now = 1_700_000_000
    token = sign_candidate_token(
        platform=SourceType.TELEGRAM,
        external_id="durov",
        canonical_url="https://t.me/durov",
        title="Durov",
        scope="10",
        secret=SECRET,
        now=now,
    )
    with pytest.raises(InvalidCandidateTokenError, match=EXPIRED_OR_INVALID_TOKEN_MESSAGE):
        verify_candidate_token(
            token,
            secret=SECRET,
            allowed_scopes={"20", "public"},
            now=now + 10,
        )

    ok = verify_candidate_token(
        token,
        secret=SECRET,
        allowed_scopes={"10", "public"},
        now=now + 10,
    )
    assert ok.external_id == "durov"


def test_expired_token_rejected() -> None:
    now = 1_700_000_000
    token = sign_candidate_token(
        platform=SourceType.REDDIT,
        external_id="python",
        canonical_url="https://www.reddit.com/r/python",
        title="r/Python",
        scope="public",
        secret=SECRET,
        ttl_seconds=60,
        now=now,
    )
    with pytest.raises(InvalidCandidateTokenError, match=EXPIRED_OR_INVALID_TOKEN_MESSAGE):
        verify_candidate_token(
            token,
            secret=SECRET,
            allowed_scopes={"public"},
            now=now + 60,
        )


def test_tampered_payload_and_wrong_secret_rejected() -> None:
    now = 1_700_000_000
    token = sign_candidate_token(
        platform=SourceType.YOUTUBE,
        external_id="UCsBjURrPoezykLs9EqgamOA",
        canonical_url="https://www.youtube.com/channel/UCsBjURrPoezykLs9EqgamOA",
        title="Fireship",
        scope="public",
        secret=SECRET,
        now=now,
    )
    encoded, sig = token.split(".")
    padding = "=" * (-len(encoded) % 4)
    data = json.loads(base64.urlsafe_b64decode(encoded + padding).decode("utf-8"))
    data["external_id"] = "UC_forged_channel_id_000"
    forged_payload = base64.urlsafe_b64encode(
        json.dumps(data, separators=(",", ":")).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    forged_token = f"{forged_payload}.{sig}"

    with pytest.raises(InvalidCandidateTokenError):
        verify_candidate_token(forged_token, secret=SECRET, allowed_scopes={"public"}, now=now + 1)

    with pytest.raises(InvalidCandidateTokenError):
        verify_candidate_token(
            token,
            secret="different-secret-key-at-least-32-characters-long",
            allowed_scopes={"public"},
            now=now + 1,
        )


def test_malformed_tokens_rejected() -> None:
    for bad in ("", "no-dot", "a.b.c", ".sig", "payload."):
        with pytest.raises(InvalidCandidateTokenError):
            verify_candidate_token(bad, secret=SECRET, allowed_scopes={"public"})


def test_candidate_token_uses_hkdf_domain_separation_not_raw_secret() -> None:
    import hashlib
    import hmac

    now = 1_700_000_000
    token = sign_candidate_token(
        platform=SourceType.HABR,
        external_id="habr:hub:python",
        canonical_url="https://habr.com/ru/rss/hubs/python/articles/",
        title="Python",
        scope="public",
        secret=SECRET,
        now=now,
    )
    encoded_payload, sig = token.split(".")
    raw_hmac_sig = (
        base64.urlsafe_b64encode(
            hmac.new(
                SECRET.encode("utf-8"),
                encoded_payload.encode("ascii"),
                hashlib.sha256,
            ).digest()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    assert sig != raw_hmac_sig
