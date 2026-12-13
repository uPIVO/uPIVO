from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.ai.analysis_policy import AnalysisPolicy, load_analysis_policy, validate_analysis_policy
from app.ai.base import LLMError
from app.ai.dto import (
    CommunityOpinionInput,
    CommunityOpinionResult,
    ContentUnitInput,
    SummaryResult,
    SummaryUsage,
)
from app.ai.summary_parser import SummaryParseError, parse_summary_output
from app.core.config import Settings

_PROVIDER = "openrouter"


class OpenRouterAdapter:
    def __init__(
        self,
        settings: Settings,
        *,
        model: str | None = None,
        policy: AnalysisPolicy | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        provider = settings.llm_provider.strip().lower()
        if provider != _PROVIDER:
            raise LLMError("Для суммаризации настроен неподдерживаемый провайдер.")

        base_url = settings.llm_base_url.strip()
        try:
            parsed_url = httpx.URL(base_url)
        except httpx.InvalidURL:
            raise LLMError("Некорректный адрес OpenRouter.") from None
        if (
            parsed_url.scheme != "https"
            or not parsed_url.host
            or parsed_url.username
            or parsed_url.password
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise LLMError("Некорректный адрес OpenRouter.")

        configured_model = settings.llm_model if model is None else model
        if not isinstance(configured_model, str) or not configured_model.strip():
            raise LLMError("Не задан или некорректен пресет модели для суммаризации.")
        selected_policy = load_analysis_policy() if policy is None else policy
        self.policy = validate_analysis_policy(selected_policy)

        self.provider = _PROVIDER
        self.base_url = str(parsed_url).rstrip("/")
        self.preset = configured_model.strip()
        self.timeout_seconds = float(settings.llm_timeout_seconds)
        self._api_key = settings.llm_api_key
        self._client = client
        self._owns_client = False

    async def __aenter__(self) -> OpenRouterAdapter:
        if self._client is None:
            self._client = self._new_client()
            self._owns_client = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
            self._owns_client = False

    def fingerprint_for(self, unit: ContentUnitInput) -> str:
        material = {
            "fingerprint_version": 1,
            "provider": self.provider,
            "base_url": self.base_url,
            "preset": self.preset,
            "prompt_version": self.policy.summary.prompt_version,
            "system_prompt": self.policy.summary.system_prompt,
            "user_prompt_prefix": self.policy.summary.user_prompt_prefix,
            "content_unit": self._serialize_unit(unit),
        }
        encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return f"v1:{hashlib.sha256(encoded.encode('utf-8')).hexdigest()}"

    def validate_configuration(self) -> None:
        if not self._api_key.get_secret_value().strip():
            raise LLMError("Не задан API-ключ OpenRouter.")

    async def summarize(self, unit: ContentUnitInput) -> SummaryResult:
        self.validate_configuration()

        if self._client is not None:
            return await self._request_summary(self._client, unit)

        async with self._new_client() as client:
            return await self._request_summary(client, unit)

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout_seconds)

    async def _request_summary(
        self, client: httpx.AsyncClient, unit: ContentUnitInput
    ) -> SummaryResult:
        request_body = {
            "model": self.preset,
            "messages": [
                {"role": "system", "content": self.policy.summary.system_prompt},
                {
                    "role": "user",
                    "content": self.policy.summary.user_prompt_prefix + self._serialize_unit(unit),
                },
            ],
        }
        try:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key.get_secret_value().strip()}",
                    "Content-Type": "application/json",
                },
                json=request_body,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException:
            raise LLMError("Истекло время ожидания ответа OpenRouter.") from None
        except httpx.RequestError:
            raise LLMError("Не удалось подключиться к OpenRouter.") from None

        if response.status_code == 429:
            raise LLMError("OpenRouter ограничил частоту запросов (HTTP 429).")
        if response.status_code < 200 or response.status_code >= 300:
            raise LLMError(f"OpenRouter вернул ошибку HTTP {response.status_code}.")

        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError):
            raise LLMError("OpenRouter вернул некорректный JSON-ответ.") from None

        raw_summary = self._read_summary(payload)
        try:
            parsed = parse_summary_output(raw_summary)
        except SummaryParseError as exc:
            raise LLMError(f"OpenRouter вернул некорректный формат выжимки: {exc}") from None
        usage, cost = self._read_usage(payload)
        return SummaryResult(
            summary=parsed.feed_lead,
            title=parsed.title,
            deep_summary=parsed.deep_breakdown,
            fingerprint=self.fingerprint_for(unit),
            provider=self.provider,
            preset=self.preset,
            usage=usage,
            cost_usd=cost,
        )

    @staticmethod
    def _serialize_unit(unit: ContentUnitInput) -> str:
        try:
            return json.dumps(
                unit.model_dump(mode="json", exclude_none=False),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError):
            raise LLMError("Не удалось сериализовать данные единицы контента.") from None

    @staticmethod
    def _read_summary(payload: Any) -> str:
        if not isinstance(payload, dict):
            raise LLMError("OpenRouter вернул некорректный ответ.")
        if payload.get("error") is not None:
            raise LLMError("OpenRouter вернул ответ с ошибкой.")

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError("OpenRouter не вернул выжимку.")
        choice = choices[0]
        finish_reason = choice.get("finish_reason")
        if finish_reason is not None and finish_reason != "stop":
            raise LLMError("OpenRouter не завершил генерацию выжимки.")

        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMError("OpenRouter вернул некорректную выжимку.")
        if message.get("error") is not None:
            raise LLMError("OpenRouter вернул ошибку в сообщении.")
        if not isinstance(message.get("content"), str):
            raise LLMError("OpenRouter вернул некорректную выжимку.")
        summary = message["content"].strip()
        if not summary:
            raise LLMError("OpenRouter вернул пустую выжимку.")
        return summary

    @staticmethod
    def _read_usage(payload: Any) -> tuple[SummaryUsage | None, Decimal | None]:
        if not isinstance(payload, dict):
            return None, None
        raw_usage = payload.get("usage")
        if not isinstance(raw_usage, dict):
            return None, None

        token_values: dict[str, int] = {}
        for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = raw_usage.get(field)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                token_values[field] = value
        usage = SummaryUsage(**token_values) if token_values else None

        raw_cost = raw_usage.get("cost")
        cost: Decimal | None = None
        if isinstance(raw_cost, (int, float, str, Decimal)) and not isinstance(raw_cost, bool):
            try:
                parsed_cost = Decimal(str(raw_cost))
            except InvalidOperation:
                parsed_cost = Decimal("NaN")
            if parsed_cost.is_finite() and parsed_cost >= 0:
                cost = parsed_cost
        return usage, cost

    def community_opinion_fingerprint_for(self, value: CommunityOpinionInput) -> str:
        co_policy = self.policy.community_opinion
        prompt_version = co_policy.prompt_version if co_policy else "community-opinion-v1"
        material = {
            "provider": self.provider,
            "preset": self.preset,
            "prompt_version": prompt_version,
            "input": value.model_dump(mode="json", exclude_none=False),
        }
        encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    async def summarize_community_opinion(
        self, value: CommunityOpinionInput
    ) -> CommunityOpinionResult:
        self.validate_configuration()
        if self._client is not None:
            return await self._request_community_opinion(self._client, value)
        async with self._new_client() as client:
            return await self._request_community_opinion(client, value)

    async def _request_community_opinion(
        self, client: httpx.AsyncClient, value: CommunityOpinionInput
    ) -> CommunityOpinionResult:
        co_policy = self.policy.community_opinion
        if co_policy is None:
            raise LLMError("В analysis_policy.toml отсутствует раздел [community_opinion].")
        serialized = json.dumps(
            value.model_dump(mode="json", exclude_none=False),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        request_body = {
            "model": self.preset,
            "messages": [
                {"role": "system", "content": co_policy.system_prompt},
                {"role": "user", "content": co_policy.user_prompt_prefix + serialized},
            ],
        }
        try:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key.get_secret_value().strip()}",
                    "Content-Type": "application/json",
                },
                json=request_body,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            raise LLMError(
                f"Ошибка запроса OpenRouter для «Мнение общества»: {type(exc).__name__}"
            ) from None

        summary = self._read_summary(payload)
        usage, cost = self._read_usage(payload)
        return CommunityOpinionResult(
            summary=summary,
            fingerprint=self.community_opinion_fingerprint_for(value),
            provider=self.provider,
            model=self.preset,
            usage=usage,
            cost_usd=cost,
        )
