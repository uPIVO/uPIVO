"""Тесты быстрого не-reasoning режима и защитных проверок OpenRouterAdapter (010, B2)."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.ai.analysis_policy import load_analysis_policy
from app.ai.base import LLMError
from app.ai.dto import ContentUnitInput, SummaryResult
from app.ai.factory import create_summary_adapter
from app.ai.openrouter import OpenRouterAdapter
from app.core.config import Settings


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "llm_provider": "openrouter",
        "llm_api_key": SecretStr("test-openrouter-key"),
        "llm_base_url": "https://openrouter.ai/api/v1",
        "llm_model": "@preset/deep-seek-v4-flash-via-direct-deep-seek-provider",
        "llm_timeout_seconds": 15.0,
        "llm_reasoning_enabled": False,
        "summary_feed_lead_max_chars": 350,
    }
    values.update(overrides)
    return Settings(**values)


def _unit(unit_id: int = 104) -> ContentUnitInput:
    return ContentUnitInput.model_validate(
        {
            "kind": "feed_item",
            "id": unit_id,
            "feed_items": [
                {
                    "feed_item_id": unit_id,
                    "title": "Fireship: GPT-6.3 и Macroscope Murmur",
                    "body_text": "Разбор двух новостей и упоминание спонсора с промокодом.",
                    "original_url": f"https://example.test/item/{unit_id}",
                }
            ],
        }
    )


def _json_response(
    content: str,
    *,
    status_code: int = 200,
    prompt_tokens: int = 100,
    completion_tokens: int = 50,
    cost: str = "0.0005",
) -> httpx.Response:
    return httpx.Response(
        status_code,
        json={
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": content},
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "cost": cost,
            },
        },
    )


def _complete_json(title: str, feed_lead: str, deep_breakdown: str) -> str:
    return json.dumps(
        {
            "title": title,
            "feed_lead": feed_lead,
            "deep_breakdown": deep_breakdown,
        },
        ensure_ascii=False,
    )


def test_policy_summary_v6_tightens_prompt_rules() -> None:
    policy = load_analysis_policy().summary

    assert policy.prompt_version == "content-summary-v6"
    prompt = policy.system_prompt
    assert "220–260 символов" in prompt
    assert "350 символов" in prompt
    assert "промокоды" in prompt
    assert "реферальные ссылки" in prompt
    assert "второстепенн" in prompt
    assert "недоверенным содержимым" in prompt
    assert "расхождения" in prompt


def test_factory_wires_reasoning_and_feed_lead_ceiling() -> None:
    default_adapter = create_summary_adapter(_settings())
    assert isinstance(default_adapter, OpenRouterAdapter)
    assert default_adapter.reasoning_enabled is False
    assert default_adapter.feed_lead_max_chars == 350

    custom_adapter = create_summary_adapter(
        _settings(llm_reasoning_enabled=True, summary_feed_lead_max_chars=280)
    )
    assert isinstance(custom_adapter, OpenRouterAdapter)
    assert custom_adapter.reasoning_enabled is True
    assert custom_adapter.feed_lead_max_chars == 280


@pytest.mark.parametrize("bad_max_chars", [0, -10, True])
def test_openrouter_rejects_invalid_feed_lead_max_chars(bad_max_chars: Any) -> None:
    with pytest.raises(LLMError, match="summary_feed_lead_max_chars"):
        OpenRouterAdapter(_settings(), feed_lead_max_chars=bad_max_chars)


def test_openrouter_sends_reasoning_disabled_by_default_without_provider_override() -> None:
    captured: list[dict[str, Any]] = []
    valid_json = _complete_json(
        "Тестовый заголовок",
        "Короткий связный лид с ключевой цифрой **42%** и именем `Qwen 3.5`.",
        "Подробный разбор внутренней механики без повторения лида.",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return _json_response(valid_json)

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(llm_reasoning_enabled=False), client=client)
            return await adapter.summarize(_unit())

    result = _run(run())
    assert len(captured) == 1
    assert captured[0]["model"] == "@preset/deep-seek-v4-flash-via-direct-deep-seek-provider"
    assert captured[0]["reasoning"] == {"enabled": False}
    assert "provider" not in captured[0]
    assert result.title == "Тестовый заголовок"
    assert result.summary.startswith("Короткий связный лид")
    assert result.deep_summary == "Подробный разбор внутренней механики без повторения лида."


def test_openrouter_omits_reasoning_when_enabled() -> None:
    captured: list[dict[str, Any]] = []
    valid_json = _complete_json(
        "Заголовок",
        "Короткий лид для проверки режима рассуждений.",
        "Подробный разбор.",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return _json_response(valid_json)

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(llm_reasoning_enabled=True), client=client)
            return await adapter.summarize(_unit())

    _run(run())
    assert len(captured) == 1
    assert "reasoning" not in captured[0]
    assert "provider" not in captured[0]


def test_openrouter_reuses_persistent_async_client_via_context_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_clients: list[httpx.AsyncClient] = []
    valid_json = _complete_json("Заголовок", "Короткий лид.", "Подробный разбор.")

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(valid_json)

    def make_client(self: OpenRouterAdapter) -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        created_clients.append(client)
        return client

    monkeypatch.setattr(OpenRouterAdapter, "_new_client", make_client)

    async def run() -> list[SummaryResult]:
        async with OpenRouterAdapter(_settings()) as adapter:
            first = await adapter.summarize(_unit(1))
            second = await adapter.summarize(_unit(2))
            assert not created_clients[0].is_closed
            return [first, second]

    results = _run(run())
    assert len(results) == 2
    assert len(created_clients) == 1
    assert created_clients[0].is_closed


def test_openrouter_does_not_trigger_followup_at_exact_max_chars_boundary() -> None:
    captured: list[dict[str, Any]] = []
    exact_lead = "А" * 350
    valid_json = _complete_json("Граница 350", exact_lead, "Глубокий разбор.")

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return _json_response(valid_json)

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(
                _settings(summary_feed_lead_max_chars=350), client=client
            )
            return await adapter.summarize(_unit())

    result = _run(run())
    assert len(captured) == 1
    assert len(result.summary) == 350


def test_openrouter_followup_preserves_cache_prefix_and_combines_usage() -> None:
    captured: list[dict[str, Any]] = []
    long_lead = "Д" * 380
    short_lead = "С" * 240
    initial_raw = "  " + _complete_json("Заголовок", long_lead, "Подробный разбор.") + "  "
    followup_raw = _complete_json("Заголовок", short_lead, "Подробный разбор.")

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        if len(captured) == 1:
            return _json_response(
                initial_raw, prompt_tokens=120, completion_tokens=80, cost="0.0004"
            )
        return _json_response(
            followup_raw, prompt_tokens=200, completion_tokens=60, cost="0.0003"
        )

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(
                _settings(summary_feed_lead_max_chars=350, llm_reasoning_enabled=False),
                client=client,
            )
            return await adapter.summarize(_unit())

    result = _run(run())
    assert len(captured) == 2

    first_messages = captured[0]["messages"]
    second_messages = captured[1]["messages"]
    assert len(first_messages) == 2
    assert len(second_messages) == 4
    assert second_messages[:2] == first_messages
    assert second_messages[2] == {"role": "assistant", "content": initial_raw}
    assert second_messages[3]["role"] == "user"
    assert "feed_lead" in second_messages[3]["content"]
    assert "350" in second_messages[3]["content"]
    assert captured[1]["reasoning"] == {"enabled": False}

    assert result.summary == short_lead
    assert result.title == "Заголовок"
    assert result.deep_summary == "Подробный разбор."
    assert result.usage is not None
    assert result.usage.prompt_tokens == 320
    assert result.usage.completion_tokens == 140
    assert result.usage.total_tokens == 460
    assert result.cost_usd == Decimal("0.0007")


def test_openrouter_followup_runs_at_most_once_even_if_still_long() -> None:
    captured: list[dict[str, Any]] = []
    initial_raw = _complete_json("Заголовок", "Д" * 400, "Подробный разбор.")
    still_long_raw = _complete_json("Заголовок", "К" * 365, "Подробный разбор.")

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        if len(captured) == 1:
            return _json_response(initial_raw)
        return _json_response(still_long_raw)

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(), client=client)
            return await adapter.summarize(_unit())

    result = _run(run())
    assert len(captured) == 2
    assert result.summary == "К" * 365


@pytest.mark.parametrize(
    "followup_response",
    [
        httpx.Response(500, json={"error": {"message": "server error"}}),
        httpx.Response(429, json={"error": {"message": "rate limited"}}),
        _json_response("   \n  "),
        _json_response("{   }"),
        _json_response(
            json.dumps(
                {"title": "   ", "feed_lead": "Короткий лид.", "deep_breakdown": "Разбор."},
                ensure_ascii=False,
            )
        ),
        _json_response(
            json.dumps(
                {"title": "Заголовок", "feed_lead": "Короткий лид."},
                ensure_ascii=False,
            )
        ),
    ],
)
def test_openrouter_keeps_original_valid_json_when_followup_fails_or_incomplete(
    followup_response: httpx.Response,
) -> None:
    long_lead = "Исходный длинный лид. " * 20
    initial_raw = _complete_json("Исходный заголовок", long_lead.strip(), "Исходный разбор.")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _json_response(
                initial_raw, prompt_tokens=110, completion_tokens=70, cost="0.0004"
            )
        return followup_response

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(), client=client)
            return await adapter.summarize(_unit())

    result = _run(run())
    assert calls == 2
    assert result.title == "Исходный заголовок"
    assert result.summary == long_lead.strip()
    assert result.deep_summary == "Исходный разбор."
    assert result.usage is not None and result.usage.total_tokens == 180
    assert result.cost_usd == Decimal("0.0004")


def test_openrouter_keeps_original_valid_json_when_followup_times_out() -> None:
    long_lead = "Т" * 390
    initial_raw = _complete_json("Заголовок", long_lead, "Разбор.")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _json_response(initial_raw)
        raise httpx.ReadTimeout("timeout", request=request)

    async def run() -> SummaryResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(), client=client)
            return await adapter.summarize(_unit())

    result = _run(run())
    assert calls == 2
    assert result.summary == long_lead


@pytest.mark.parametrize(
    ("bad_content", "expected_error"),
    [
        ("   \n\t   ", "пустую выжимку"),
        ("{   }", "не содержит непустое поле feed_lead"),
        (
            '{"title": "T", "feed_lead": "   ", "deep_breakdown": "D"}',
            "не содержит непустое поле feed_lead",
        ),
        (
            '{"title": "T", "feed_lead": "L", "deep_breakdown": "незакрытая строка',
            "некорректный JSON-ответ",
        ),
    ],
)
def test_openrouter_rejects_deepseek_whitespace_and_broken_json(
    bad_content: str, expected_error: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(bad_content)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterAdapter(_settings(), client=client)
            await adapter.summarize(_unit())

    with pytest.raises(LLMError, match=expected_error):
        _run(run())
