"""Parser for structured LLM summary responses (`title` + `feed_lead` + `deep_breakdown`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_FENCE_SEARCH_RE = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL | re.IGNORECASE)
_JSON_FENCE_RE = re.compile(r"```json\b", re.IGNORECASE)


class SummaryParseError(ValueError):
    """Raised when a model returns malformed or incomplete JSON for a dual summary."""


@dataclass(frozen=True, slots=True)
class ParsedSummary:
    """Normalized structured summary extracted from an LLM response."""

    title: str | None
    feed_lead: str
    deep_breakdown: str | None


def _normalize_title(raw_title: Any) -> str | None:
    if not isinstance(raw_title, str):
        return None
    normalized = " ".join(raw_title.split())
    return normalized or None


def _looks_like_json_payload(text: str) -> bool:
    if text.startswith("{"):
        return True
    if text.startswith("[") and ('"' in text or "{" in text):
        return True
    if _JSON_FENCE_RE.search(text):
        return True
    if '"feed_lead"' in text or '"deep_breakdown"' in text:
        return True
    return False


def _try_parse_json(candidate: str) -> tuple[bool, Any]:
    try:
        return True, json.loads(candidate)
    except (ValueError, json.JSONDecodeError):
        return False, None


def _extract_embedded_json_object(text: str) -> tuple[bool, Any]:
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        start = text.find("{", pos)
        if start == -1:
            return False, None
        try:
            obj, _ = decoder.raw_decode(text, start)
        except (ValueError, json.JSONDecodeError):
            pos = start + 1
            continue
        if isinstance(obj, dict):
            return True, obj
        pos = start + 1


def parse_summary_output(raw_text: str) -> ParsedSummary:
    """Parse LLM summary output into `ParsedSummary(title, feed_lead, deep_breakdown)`.

    Accepts:
    - Raw JSON object `{"title": "...", "feed_lead": "...", "deep_breakdown": "..."}`
      (`title` and `deep_breakdown` are optional for backwards compatibility).
    - JSON wrapped in markdown fences (optionally surrounded by explanatory prose).
    - JSON object embedded in explanatory prose.
    - Legacy plain-text summary (no JSON markers) -> `ParsedSummary(None, raw_text.strip(), None)`.

    Raises `SummaryParseError` if the output looks like JSON (broken/truncated JSON,
    non-object JSON, or JSON object missing a non-empty `feed_lead`) so raw JSON
    never leaks into `FeedItem.summary` / `ContentCluster.summary`.
    """
    stripped = raw_text.strip()
    if not stripped:
        return ParsedSummary(title=None, feed_lead="", deep_breakdown=None)

    parsed_ok, parsed = _try_parse_json(stripped)

    if not parsed_ok:
        for fence_match in _FENCE_SEARCH_RE.finditer(stripped):
            inner = fence_match.group(1).strip()
            if not inner:
                continue
            parsed_ok, parsed = _try_parse_json(inner)
            if parsed_ok:
                break

    if not parsed_ok and "{" in stripped:
        parsed_ok, parsed = _extract_embedded_json_object(stripped)

    if not parsed_ok:
        if _looks_like_json_payload(stripped):
            raise SummaryParseError("Модель вернула некорректный JSON-ответ для выжимки.")
        return ParsedSummary(title=None, feed_lead=stripped, deep_breakdown=None)

    if not isinstance(parsed, dict):
        raise SummaryParseError("JSON-ответ модели для выжимки должен быть объектом.")

    feed_lead = parsed.get("feed_lead")
    if not isinstance(feed_lead, str) or not feed_lead.strip():
        raise SummaryParseError("JSON-ответ модели не содержит непустое поле feed_lead.")

    deep_raw = parsed.get("deep_breakdown")
    deep_breakdown = (
        deep_raw.strip() if isinstance(deep_raw, str) and deep_raw.strip() else None
    )
    title = _normalize_title(parsed.get("title"))
    return ParsedSummary(title=title, feed_lead=feed_lead.strip(), deep_breakdown=deep_breakdown)


def parse_dual_summary_output(raw_text: str) -> tuple[str, str | None]:
    """Backwards-compatible wrapper returning `(feed_lead, deep_breakdown)`."""
    parsed = parse_summary_output(raw_text)
    return parsed.feed_lead, parsed.deep_breakdown
