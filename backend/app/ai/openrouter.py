from __future__ import annotations

import hashlib
import json
import logging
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
from app.ai.summary_parser import ParsedSummary, SummaryParseError, parse_summary_output
from app.core.config import Settings

logger = logging.getLogger(__name__)

_PROVIDER = "openrouter"
_FEED_LEAD_SHORTEN_INSTRUCTION = (
    "Поле `feed_lead` получилось слишком длинным. "
    "Сократи только `feed_lead` до 1–2 законченных предложений длиной 220–260 символов "
    "(строго не длиннее {max_chars} символов), сохранив ключевые факты, цифры "
    "и второстепенные сюжеты. "
    "Оставь `title` и `deep_breakdown` без изменений по смыслу и содержанию. "
    "Верни строго валидный JSON-объект вида "
    '{{"title": "...", "feed_lead": "...", "deep_breakdown": "..."}} '
    "без markdown-обёртки и комментариев."
)


class OpenRouterAdapter:
    def __init__(
        self,
        settings: Settings,
        *,
        model: str | None = None,
        policy: AnalysisPolicy | None = None,
        client: httpx.AsyncClient | None = None,
        reasoning_enabled: bool | None = None,
        feed_lead_max_chars: int | None = None,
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

        resolved_reasoning = (
            settings.llm_reasoning_enabled if reasoning_enabled is None else reasoning_enabled
        )
        if not isinstance(resolved_reasoning, bool):
            raise LLMError("Некорректное значение llm_reasoning_enabled.")

        resolved_max_chars = (
            settings.summary_feed_lead_max_chars
            if feed_lead_max_chars is None
            else feed_lead_max_chars
        )
        if (
            isinstance(resolved_max_chars, bool)
            or not isinstance(resolved_max_chars, int)
            or resolved_max_chars <= 0
        ):
            raise LLMError("Некорректное значение summary_feed_lead_max_chars.")

        self.provider = _PROVIDER
        self.base_url = str(parsed_url).rstrip("/")
        self.preset = configured_model.strip()
        self.timeout_seconds = float(settings.llm_timeout_seconds)
        self.reasoning_enabled = resolved_reasoning
        self.feed_lead_max_chars = resolved_max_chars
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

    def _build_summary_payload(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.preset,
            "messages": messages,
        }
        if not self.reasoning_enabled:
            payload["reasoning"] = {"enabled": False}
        return payload

    async def _post_chat_completion(
        self, client: httpx.AsyncClient, request_body: dict[str, Any]
    ) -> Any:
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
            return response.json()
        except (ValueError, json.JSONDecodeError):
            raise LLMError("OpenRouter вернул некорректный JSON-ответ.") from None

    async def _request_summary(
        self, client: httpx.AsyncClient, unit: ContentUnitInput
    ) -> SummaryResult:
        base_messages: list[dict[str, str]] = [
            {"role": "system", "content": self.policy.summary.system_prompt},
            {
                "role": "user",
                "content": self.policy.summary.user_prompt_prefix + self._serialize_unit(unit),
            },
        ]
        payload = await self._post_chat_completion(
            client, self._build_summary_payload(base_messages)
        )
        raw_content = self._read_message_content(payload)
        try:
            parsed = parse_summary_output(raw_content.strip())
        except SummaryParseError as exc:
            raise LLMError(f"OpenRouter вернул некорректный формат выжимки: {exc}") from None

        usage, cost = self._read_usage(payload)

        if len(parsed.feed_lead.strip()) > self.feed_lead_max_chars:
            parsed, usage, cost = await self._try_shorten_feed_lead(
                client=client,
                base_messages=base_messages,
                initial_raw_content=raw_content,
                initial_parsed=parsed,
                initial_usage=usage,
                initial_cost=cost,
            )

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

    async def _try_shorten_feed_lead(
        self,
        *,
        client: httpx.AsyncClient,
        base_messages: list[dict[str, str]],
        initial_raw_content: str,
        initial_parsed: ParsedSummary,
        initial_usage: SummaryUsage | None,
        initial_cost: Decimal | None,
    ) -> tuple[ParsedSummary, SummaryUsage | None, Decimal | None]:
        followup_messages = [
            *base_messages,
            {"role": "assistant", "content": initial_raw_content},
            {
                "role": "user",
                "content": _FEED_LEAD_SHORTEN_INSTRUCTION.format(
                    max_chars=self.feed_lead_max_chars
                ),
            },
        ]
        try:
            followup_payload = await self._post_chat_completion(
                client, self._build_summary_payload(followup_messages)
            )
            followup_raw = self._read_message_content(followup_payload)
            followup_parsed = parse_summary_output(followup_raw.strip())
            if not self._has_all_required_fields(followup_parsed):
                raise SummaryParseError(
                    "Ответ сокращения должен содержать непустые title, feed_lead и deep_breakdown."
                )
        except (LLMError, SummaryParseError) as exc:
            logger.warning(
                "Повторный запрос сокращения feed_lead (%d > %d символов) не удался, "
                "сохраняем исходный валидный ответ: %s",
                len(initial_parsed.feed_lead.strip()),
                self.feed_lead_max_chars,
                exc,
            )
            return initial_parsed, initial_usage, initial_cost

        followup_usage, followup_cost = self._read_usage(followup_payload)
        return (
            followup_parsed,
            self._combine_usage(initial_usage, followup_usage),
            self._combine_cost(initial_cost, followup_cost),
        )

    @staticmethod
    def _has_all_required_fields(parsed: ParsedSummary) -> bool:
        return bool(
            parsed.title
            and parsed.title.strip()
            and parsed.feed_lead
            and parsed.feed_lead.strip()
            and parsed.deep_breakdown
            and parsed.deep_breakdown.strip()
        )

    @staticmethod
    def _combine_usage(
        first: SummaryUsage | None, second: SummaryUsage | None
    ) -> SummaryUsage | None:
        if first is None:
            return second
        if second is None:
            return first
        return SummaryUsage(
            prompt_tokens=first.prompt_tokens + second.prompt_tokens
            if first.prompt_tokens is not None and second.prompt_tokens is not None
            else (first.prompt_tokens if first.prompt_tokens is not None else second.prompt_tokens),
            completion_tokens=first.completion_tokens + second.completion_tokens
            if first.completion_tokens is not None and second.completion_tokens is not None
            else (
                first.completion_tokens
                if first.completion_tokens is not None
                else second.completion_tokens
            ),
            total_tokens=first.total_tokens + second.total_tokens
            if first.total_tokens is not None and second.total_tokens is not None
            else (first.total_tokens if first.total_tokens is not None else second.total_tokens),
        )

    @staticmethod
    def _combine_cost(first: Decimal | None, second: Decimal | None) -> Decimal | None:
        if first is None:
            return second
        if second is None:
            return first
        return first + second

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
    def _read_message_content(payload: Any) -> str:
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
        content = message.get("content")
        if not isinstance(content, str):
            raise LLMError("OpenRouter вернул некорректную выжимку.")
        if not content.strip():
            raise LLMError("OpenRouter вернул пустую выжимку.")
        return content

    @classmethod
    def _read_summary(cls, payload: Any) -> str:
        return cls._read_message_content(payload).strip()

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
