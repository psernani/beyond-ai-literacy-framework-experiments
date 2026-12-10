"""Conservative language-independent text utilities."""

from __future__ import annotations

import re


def normalize_whitespace(text: str) -> str:
    """Collapse Unicode whitespace without changing punctuation or wording."""
    return re.sub(r"\s+", " ", text).strip()


def word_count(text: str) -> int:
    """Count word-like tokens in English or Italian text."""
    return len(re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text, flags=re.UNICODE))


def split_sentences(text: str) -> list[str]:
    """Split conservatively at sentence punctuation followed by a capital/number."""
    clean = normalize_whitespace(text)
    if not clean:
        return []
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?;])\s+(?=[A-ZÀ-ÖØ-Þ0-9])", clean)
        if part.strip()
    ]
