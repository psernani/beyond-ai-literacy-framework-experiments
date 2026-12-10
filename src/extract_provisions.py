#!/usr/bin/env python3
"""Extract selected article provisions from cached EUR-Lex XML or HTML."""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
import sys
from pathlib import Path
from typing import Any

from lxml import etree, html

from utils.io_utils import JSONLValidationError, read_jsonl, write_jsonl
from utils.mutations import stable_id
from utils.text_utils import normalize_whitespace, word_count

LOGGER = logging.getLogger("extract_provisions")


def _nodes(document: etree._Element, fmt: str) -> list[etree._Element]:
    if fmt == "html":
        # Current EUR-Lex HTML uses stable art_N subdivision IDs. Selecting these
        # directly avoids an outer document container being mistaken for Article 1.
        identified = document.xpath(
            "//*[@id and starts-with(@id, 'art_') and not(contains(@id, '.'))]"
        )
        if identified:
            return identified
        return document.xpath(
            "//*[self::div or self::section or self::article][.//*[self::p or self::div]]"
        )
    return document.xpath(
        "//*[local-name()='ARTICLE' or local-name()='DIVISION' or local-name()='div']"
    )


def _article_number(node: etree._Element) -> str | None:
    candidates = node.xpath(
        ".//*[local-name()='TI.ART' or self::h1 or self::h2 or self::h3 or contains(@class,'title-article') or contains(@class,'oj-ti-art')][1]//text()"
    )
    text = normalize_whitespace(" ".join(candidates))
    match = re.search(r"(?i)\b(?:article|articolo)\s+(\d+[a-z]?)\b", text)
    return match.group(1) if match else None


def extract_articles(
    content: bytes, fmt: str, selected: list[str]
) -> dict[str, list[tuple[str, str]]]:
    """Use multiple namespace-tolerant strategies and return paragraph units."""
    parser = (
        html.HTMLParser(encoding="utf-8")
        if fmt == "html"
        else etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
    )
    document = (
        html.fromstring(content, parser=parser)
        if fmt == "html"
        else etree.fromstring(content, parser=parser)
    )
    result: dict[str, list[tuple[str, str]]] = {}
    for node in _nodes(document, fmt):
        article = _article_number(node)
        if article not in selected or article in result:
            continue
        if fmt == "html":
            paragraph_nodes = [
                child
                for child in node
                if child.tag.lower().endswith("div")
                and re.fullmatch(r"\d+[a-z]?[.]\d+", child.get("id", ""), re.IGNORECASE)
            ]
            if not paragraph_nodes:
                paragraph_nodes = node.xpath("./p[contains(@class,'oj-normal')]")
        else:
            paragraph_nodes = node.xpath(
                ".//*[local-name()='PARAG' or local-name()='P'][not(ancestor::*[local-name()='FT'])]"
            )
        units: list[tuple[str, str]] = []
        for index, paragraph_node in enumerate(paragraph_nodes, 1):
            text = normalize_whitespace(" ".join(paragraph_node.xpath(".//text()")))
            text = re.sub(r"\s*\(\d+\)\s*$", "", text)
            if text:
                explicit = re.match(r"^(\d+)\.\s+", text)
                units.append((explicit.group(1) if explicit else str(index), text))
        if not units:
            full = normalize_whitespace(" ".join(node.xpath(".//text()")))
            if full:
                units = [("all", full)]
        result[article] = units
    return result


def citation(record: dict[str, Any], article: str, paragraph: str) -> str:
    """Generate a deterministic bilingual citation."""
    year_number = {
        "32016R0679": "2016/679",
        "32022R2065": "2022/2065",
        "32024R1689": "2024/1689",
    }.get(record["celex"], record["celex"])
    if record["language"] == "IT":
        suffix = "" if paragraph == "all" else f", paragrafo {paragraph}"
        return f"Regolamento (UE) {year_number}, articolo {article}{suffix}"
    suffix = "" if paragraph == "all" else f"({paragraph})"
    return f"Regulation (EU) {year_number}, Article {article}{suffix}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/raw_documents.jsonl"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/source_provisions.jsonl")
    )
    parser.add_argument("--min-words", type=int, default=15)
    parser.add_argument("--max-words", type=int, default=300)
    parser.add_argument("--limit-per-language", type=int)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(levelname)s %(message)s",
    )
    try:
        inputs = read_jsonl(args.input)
    except JSONLValidationError as exc:
        LOGGER.error("%s", exc)
        return 1
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    missing = skipped = 0
    counts = {"EN": 0, "IT": 0}
    for raw in sorted(inputs, key=lambda x: (x["celex"], x["language"])):
        path = Path(raw["raw_path"])
        try:
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != raw["sha256"]:
                raise ValueError("document SHA-256 mismatch")
            articles = extract_articles(
                content, raw["format"], raw["requested_articles"]
            )
        except (OSError, ValueError, etree.Error) as exc:
            LOGGER.error("Cannot parse %s: %s", path, exc)
            if args.strict:
                return 1
            skipped += 1
            continue
        for article in raw["requested_articles"]:
            if article not in articles:
                LOGGER.warning(
                    "Article %s not found in %s/%s",
                    article,
                    raw["document_id"],
                    raw["language"],
                )
                missing += 1
            for paragraph, text in articles.get(article, []):
                words = word_count(text)
                if words < args.min_words or words > args.max_words:
                    skipped += 1
                    continue
                text_hash = hashlib.sha256(text.encode()).hexdigest()
                dedup = (raw["celex"], raw["language"], text_hash)
                if dedup in seen or (
                    args.limit_per_language is not None
                    and counts[raw["language"]] >= args.limit_per_language
                ):
                    skipped += 1
                    continue
                seen.add(dedup)
                record = {
                    "schema_version": "1.0",
                    "provision_id": stable_id(
                        "prov",
                        raw["celex"],
                        raw["language"],
                        article,
                        paragraph,
                        text_hash,
                    ),
                    "parallel_id": stable_id(
                        "parallel", raw["celex"], article, paragraph
                    ),
                    "document_id": raw["document_id"],
                    "celex": raw["celex"],
                    "title": raw["title"],
                    "language": raw["language"],
                    "article": article,
                    "paragraph": paragraph,
                    "citation": citation(raw, article, paragraph),
                    "text": text,
                    "word_count": words,
                    "source_url": raw["source_url"],
                    "document_sha256": raw["sha256"],
                    "text_sha256": text_hash,
                }
                output.append(record)
                counts[raw["language"]] += 1
    output.sort(
        key=lambda x: (
            x["celex"],
            x["language"],
            int(re.match(r"\d+", x["article"]).group()),
            x["paragraph"],
        )
    )
    write_jsonl(args.output, output)
    LOGGER.info(
        "Wrote %d provisions; skipped %d units; missing %d requested articles",
        len(output),
        skipped,
        missing,
    )
    return 1 if args.strict and missing else 0


if __name__ == "__main__":
    sys.exit(main())
