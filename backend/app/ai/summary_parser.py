"""Parser for dual-part LLM summary responses (`feed_lead` + `deep_breakdown`)."""

from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


def parse_dual_summary_output(raw_text: str) -> tuple[str, str | None]:
    """Parse LLM summary output into `(feed_lead, deep_breakdown)`.

    Safely strips optional ```json ... ``` fences. If the payload parses as a
    JSON object with a non-empty string `feed_lead`, returns
    `(feed_lead.strip(), deep_breakdown.strip() or None)`.
    Otherwise falls back to `(raw_text.strip(), None)` for legacy/plain text
    responses.
    """
    stripped = raw_text.strip()
    if not stripped:
        return "", None

    candidate = stripped
    fence_match = _FENCE_RE.match(stripped)
    if fence_match:
        candidate = fence_match.group(1).strip()

    try:
        parsed = json.loads(candidate)
    except (ValueError, json.JSONDecodeError):
        return stripped, None

    if not isinstance(parsed, dict):
        return stripped, None

    feed_lead = parsed.get("feed_lead")
    if not isinstance(feed_lead, str) or not feed_lead.strip():
        return stripped, None

    deep_raw = parsed.get("deep_breakdown")
    deep_breakdown = (
        deep_raw.strip() if isinstance(deep_raw, str) and deep_raw.strip() else None
    )
    return feed_lead.strip(), deep_breakdown
