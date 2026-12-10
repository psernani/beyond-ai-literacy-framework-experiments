"""Pure, deterministic controlled mutations for synthetic legal answers."""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MutationResult:
    """A mutated answer and exact, auditable change metadata."""

    text: str
    mutation_type: str
    mutation_rule: str
    original_fragment: str
    mutated_fragment: str
    answer_start: int
    answer_end: int
    source_evidence_text: str
    source_evidence_start: int
    source_evidence_end: int


MODALITY = {
    "EN": [
        ("shall not", "may"),
        ("must not", "may"),
        ("shall", "may"),
        ("must", "may"),
        ("may", "shall"),
    ],
    "IT": [
        ("non devono", "possono"),
        ("non deve", "può"),
        ("devono", "possono"),
        ("deve", "può"),
        ("possono", "devono"),
        ("può", "deve"),
    ],
}
ACTORS = {
    "EN": [
        ("supervisory authority", "data subject"),
        ("recipient of the service", "provider"),
        ("competent authority", "provider"),
        ("online platform", "recipient of the service"),
        ("data subject", "supervisory authority"),
        ("controller", "processor"),
        ("processor", "controller"),
        ("provider", "recipient of the service"),
        ("deployer", "provider"),
    ],
    "IT": [
        ("titolare del trattamento", "responsabile del trattamento"),
        ("responsabile del trattamento", "titolare del trattamento"),
        ("destinatario del servizio", "fornitore"),
        ("piattaforma online", "destinatario del servizio"),
        ("autorità competente", "fornitore"),
        ("autorità di controllo", "interessato"),
        ("interessato", "autorità di controllo"),
        ("fornitore", "destinatario del servizio"),
        ("deployer", "fornitore"),
    ],
}
CONDITIONS = {
    "EN": ["on condition that", "provided that", "insofar as", "where", "when", "if"],
    "IT": [
        "nella misura in cui",
        "a condizione che",
        "qualora",
        "purché",
        "quando",
        "ove",
        "se",
    ],
}
EXCEPTIONS = {
    "EN": [
        "with the exception of",
        "without prejudice to",
        "save where",
        "unless",
        "except",
    ],
    "IT": [
        "fatta eccezione per",
        "senza pregiudizio di",
        "ad eccezione di",
        "a meno che",
        "salvo",
    ],
}


def stable_id(prefix: str, *parts: object, length: int = 20) -> str:
    """Build a readable deterministic identifier from unambiguous fields."""
    digest = hashlib.sha256("\x1f".join(map(str, parts)).encode("utf-8")).hexdigest()[
        :length
    ]
    return f"{prefix}_{digest}"


def _case_like(replacement: str, original: str) -> str:
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _replace_first(
    text: str,
    language: str,
    mutation_type: str,
    mappings: list[tuple[str, str]],
    source_text: str | None = None,
) -> MutationResult | None:
    source = source_text if source_text is not None else text
    for old, new in mappings:
        match = re.search(rf"(?<!\w){re.escape(old)}(?!\w)", text, re.IGNORECASE)
        if not match:
            continue
        mutated = _case_like(new, match.group())
        result_text = text[: match.start()] + mutated + text[match.end() :]
        evidence = re.search(
            rf"(?<!\w){re.escape(match.group())}(?!\w)", source, re.IGNORECASE
        )
        if not evidence:
            evidence = re.search(
                rf"(?<!\w){re.escape(old)}(?!\w)", source, re.IGNORECASE
            )
        if result_text == text or not evidence:
            continue
        return MutationResult(
            result_text,
            mutation_type,
            f"{old}->{new}",
            match.group(),
            mutated,
            match.start(),
            match.start() + len(mutated),
            evidence.group(),
            evidence.start(),
            evidence.end(),
        )
    return None


def mutate_modality(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Change exactly one modal expression, preferring the longest pattern."""
    return _replace_first(
        text, language, "modality", MODALITY.get(language, []), source_text
    )


def mutate_actor(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Replace exactly one explicitly mapped legally relevant actor."""
    return _replace_first(
        text, language, "actor", ACTORS.get(language, []), source_text
    )


def _body_start(text: str) -> int:
    citation_end = re.search(
        r"(?i)(?:Article\s+\d+[a-z]?(?:\([^)]*\))?|articolo\s+\d+[a-z]?(?:,\s*paragrafo\s+[^,]+)?),\s*",
        text,
    )
    return citation_end.end() if citation_end else 0


def mutate_number(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Change one body number, excluding citations, URLs, and four-digit years."""
    source = source_text if source_text is not None else text
    duration_words = r"days?|months?|years?|giorn[io]|mes[ei]|ann[io]"
    pattern = re.compile(
        rf"(?<![\w/])(\d+(?:[.,]\d+)?)\s*(%|{duration_words})?", re.IGNORECASE
    )
    for match in pattern.finditer(text, _body_start(text)):
        number, unit = match.group(1), match.group(2) or ""
        if 1900 <= float(number.replace(",", ".")) <= 2100 and not unit:
            continue
        prefix = text[max(0, match.start() - 8) : match.start()].lower()
        if "http" in prefix:
            continue
        value = int(float(number.replace(",", ".")))
        changed = (
            (value + 10 if value <= 90 else value - 10)
            if unit == "%"
            else (value * 2 if unit and value > 0 else value + 1)
        )
        old = match.group()
        new = re.sub(re.escape(number), str(changed), old, count=1)
        result_text = text[: match.start()] + new + text[match.end() :]
        evidence = re.search(re.escape(old), source)
        if not evidence:
            evidence = re.search(re.escape(number), source)
        if not evidence:
            continue
        return MutationResult(
            result_text,
            "number",
            f"{number}->{changed}",
            old,
            new,
            match.start(),
            match.start() + len(new),
            evidence.group(),
            evidence.start(),
            evidence.end(),
        )
    return None


def _delete_clause(
    text: str,
    language: str,
    kind: str,
    markers: dict[str, list[str]],
    source_text: str | None = None,
) -> MutationResult | None:
    source = source_text if source_text is not None else text
    for marker in markers.get(language, []):
        match = re.search(
            rf"(?:,\s*)?\b{re.escape(marker)}\b[^,;.]*[,;.]?", text, re.IGNORECASE
        )
        if not match:
            continue
        removed = match.group()
        candidate = (
            text[: match.start()]
            + (
                "."
                if removed.endswith(".")
                and not text[: match.start()].rstrip().endswith(".")
                else ""
            )
            + text[match.end() :]
        ).strip()
        candidate = re.sub(r"\s+([,;.])", r"\1", candidate)
        if len(re.findall(r"\b\w+\b", candidate, re.UNICODE)) < 8 or candidate == text:
            continue
        evidence = re.search(re.escape(removed), source, re.IGNORECASE)
        if not evidence:
            marker_match = re.search(
                rf"\b{re.escape(marker)}\b[^,;.]*[,;.]?", source, re.IGNORECASE
            )
            if not marker_match:
                continue
            evidence = marker_match
        return MutationResult(
            candidate,
            kind,
            f"remove_{marker.replace(' ', '_')}_clause",
            removed,
            "",
            match.start(),
            match.start(),
            evidence.group(),
            evidence.start(),
            evidence.end(),
        )
    return None


def mutate_condition(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Conservatively delete one punctuation-bounded conditional clause."""
    return _delete_clause(text, language, "condition", CONDITIONS, source_text)


def mutate_exception(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Conservatively delete one punctuation-bounded exception clause."""
    return _delete_clause(text, language, "exception", EXCEPTIONS, source_text)


def mutate_citation(
    text: str, language: str, source_text: str | None = None
) -> MutationResult | None:
    """Increment the cited article, leaving the substantive body unchanged."""
    patterns = [r"(?i)(Article\s+)(\d+)", r"(?i)(articolo\s+)(\d+)"]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            old, new = match.group(2), str(int(match.group(2)) + 1)
            start, end = match.start(2), match.end(2)
            changed = text[:start] + new + text[end:]
            return MutationResult(
                changed,
                "citation",
                f"article_{old}->{new}",
                old,
                new,
                start,
                start + len(new),
                old,
                start,
                end,
            )
    for pattern in [
        r"(?i)(paragraph\s+|Article\s+\d+\()(\d+)",
        r"(?i)(paragrafo\s+)(\d+)",
    ]:
        match = re.search(pattern, text)
        if match:
            old, new = match.group(2), str(int(match.group(2)) + 1)
            start, end = match.start(2), match.end(2)
            return MutationResult(
                text[:start] + new + text[end:],
                "citation",
                f"paragraph_{old}->{new}",
                old,
                new,
                start,
                start + len(new),
                old,
                start,
                end,
            )
    return None


MUTATORS: dict[str, Callable[[str, str, str | None], MutationResult | None]] = {
    "modality": mutate_modality,
    "actor": mutate_actor,
    "number": mutate_number,
    "condition": mutate_condition,
    "exception": mutate_exception,
    "citation": mutate_citation,
}


def select_mutations(
    text: str,
    language: str,
    source_text: str,
    mutation_types: list[str],
    count: int,
    seed: int,
    key: str,
) -> list[MutationResult]:
    """Select distinct applicable mutation types deterministically for one answer."""
    applicable = [
        result
        for name in mutation_types
        if (result := MUTATORS[name](text, language, source_text)) is not None
    ]
    rng = random.Random(f"{seed}:{key}")
    rng.shuffle(applicable)
    return applicable[:count]
