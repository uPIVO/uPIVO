"""Shared text cleanup, sentence-safe truncation, and reading-time utilities."""

from __future__ import annotations

import math
import re

_SENTENCE_END_RE = re.compile(r'[.!?]+(?:["»\)]*)(?=\s|$)')


def clean_plain_text(text: str | None) -> str:
    """Collapse arbitrary whitespace into single spaces and strip ends."""
    if not text:
        return ""
    return " ".join(text.split())


def truncate_complete_sentences(text: str | None, max_len: int = 250) -> str:
    """Shorten text without cutting mid-word.

    Prefers the last complete sentence ending (`.`, `!`, `?`) within `max_len`.
    Only if the first sentence itself exceeds `max_len`, truncates at a word
    boundary and appends `…`.
    """
    normalized = clean_plain_text(text)
    if not normalized or max_len <= 0:
        return "" if max_len <= 0 else normalized
    if len(normalized) <= max_len:
        return normalized

    last_sentence_end = 0
    for match in _SENTENCE_END_RE.finditer(normalized):
        if match.end() <= max_len:
            last_sentence_end = match.end()
        else:
            break

    if last_sentence_end > 0:
        return normalized[:last_sentence_end].strip()

    limit = max(1, max_len - 1)
    if limit < len(normalized) and normalized[limit].isspace():
        prefix = normalized[:limit].rstrip(" ,;:-—")
    else:
        space_idx = normalized[:limit].rfind(" ")
        if space_idx > 0:
            prefix = normalized[:space_idx].rstrip(" ,;:-—")
        else:
            prefix = normalized[:limit]

    if not prefix:
        prefix = normalized[:limit]
    return f"{prefix}…"


def estimate_reading_time_minutes(text: str | None, words_per_minute: int = 180) -> int:
    """Estimate reading time in minutes (minimum 1)."""
    words = len((text or "").split())
    if words <= 0:
        return 1
    return max(1, math.ceil(words / max(1, words_per_minute)))
