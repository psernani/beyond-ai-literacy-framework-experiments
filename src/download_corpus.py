#!/usr/bin/env python3
"""Download and cache official EUR-Lex documents listed in a JSONL manifest."""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import requests

from utils.io_utils import (
    JSONLValidationError,
    project_relative,
    read_jsonl,
    write_jsonl,
)

LOGGER = logging.getLogger("download_corpus")
XML_URL = (
    "https://eur-lex.europa.eu/legal-content/{language}/TXT/XML/?uri=CELEX:{celex}"
)
CELLAR_NOTICE_URL = "https://publications.europa.eu/resource/celex/{celex}"
LANGUAGE_3 = {"EN": "ENG", "IT": "ITA"}


def valid_payload(content: bytes, response_type: str, fmt: str) -> bool:
    """Reject empty responses and obvious error/interstitial pages."""
    if len(content) < 500:
        return False
    prefix = content[:4000].lower()
    if any(token in prefix for token in (b"access denied", b"not found", b"captcha")):
        return False
    # EUR-Lex can return a large CELLAR metadata NOTICE from the TXT/XML URL.
    # It is valid XML but contains no normative document body and must trigger HTML fallback.
    if fmt == "xml" and re.search(rb"<\s*(?:[\w.-]+:)?notice\b", prefix):
        return False
    return (
        fmt == "xml"
        and (b"<?xml" in prefix or b"<" in prefix)
        and "html" not in response_type.lower()
    ) or (fmt == "html" and b"<html" in prefix)


def fetch(
    session: requests.Session,
    url: str,
    timeout: float,
    retries: int,
    sleep: float,
    headers: dict[str, str] | None = None,
) -> requests.Response | None:
    """Fetch with bounded retry and incremental backoff."""
    retryable_statuses = {202, 408, 429, 500, 502, 503, 504}
    for attempt in range(retries + 1):
        retry_after: float | None = None
        try:
            response = session.get(url, timeout=(timeout, timeout), headers=headers)
            if response.status_code == 200:
                return response
            LOGGER.warning("HTTP %s for %s", response.status_code, url)
            if response.status_code not in retryable_statuses:
                return None
            header = response.headers.get("Retry-After")
            if header:
                try:
                    retry_after = max(0.0, float(header))
                except ValueError:
                    try:
                        retry_at = parsedate_to_datetime(header)
                        retry_after = max(
                            0.0,
                            (retry_at - datetime.now(retry_at.tzinfo)).total_seconds(),
                        )
                    except (TypeError, ValueError, OverflowError):
                        LOGGER.warning("Invalid Retry-After header %r for %s", header, url)
        except requests.RequestException as exc:
            LOGGER.warning(
                "Request failed (%d/%d) for %s: %s", attempt + 1, retries + 1, url, exc
            )
        if attempt < retries:
            delay = retry_after if retry_after is not None else sleep * (attempt + 1)
            LOGGER.info(
                "Retrying in %.1f seconds (%d/%d)", delay, attempt + 2, retries + 1
            )
            time.sleep(delay)
    return None


def cellar_xhtml_url(
    session: requests.Session,
    celex: str,
    language: str,
    timeout: float,
    retries: int,
    sleep: float,
) -> str | None:
    """Resolve the official XHTML manifestation from a Cellar object notice."""
    notice_url = CELLAR_NOTICE_URL.format(celex=celex)
    response = fetch(
        session,
        notice_url,
        timeout,
        retries,
        sleep,
        {
            "Accept": "application/xml;notice=object",
            "Accept-Language": LANGUAGE_3[language].lower(),
        },
    )
    if response is None:
        return None
    try:
        notice = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as exc:
        LOGGER.warning("Invalid Cellar notice for %s/%s: %s", celex, language, exc)
        return None
    candidates = [
        value.text
        for value in notice.findall(
            ".//EXPRESSION_MANIFESTED_BY_MANIFESTATION/SAMEAS/URI/VALUE"
        )
        if value.text and value.text.lower().endswith(".xhtml")
    ]
    if not candidates:
        LOGGER.warning("No XHTML manifestation in Cellar notice for %s/%s", celex, language)
        return None
    return sorted(candidates)[0].replace("http://", "https://", 1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=Path("data/corpus_manifest.jsonl")
    )
    parser.add_argument("--output", type=Path, default=Path("data/raw_documents.jsonl"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--languages", nargs="+", choices=["EN", "IT"])
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--sleep", type=float, default=1.0)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(levelname)s %(message)s",
    )
    if args.timeout <= 0 or args.retries < 0 or args.sleep < 0:
        LOGGER.error("timeout must be positive; retries and sleep cannot be negative")
        return 2
    try:
        manifest = read_jsonl(args.manifest)
    except JSONLValidationError as exc:
        LOGGER.error("%s", exc)
        return 1
    args.raw_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "framework-evaluation-research/0.1"
    records: list[dict[str, Any]] = []
    failures: list[str] = []
    for document in sorted(manifest, key=lambda x: x["document_id"]):
        languages = sorted(
            set(document["languages"]) & set(args.languages or document["languages"])
        )
        for language in languages:
            success = False
            for fmt in ("html", "xml"):
                suffix = "xml" if fmt == "xml" else "html"
                raw_path = (
                    args.raw_dir / f"{document['document_id']}_{language}.{suffix}"
                )
                if fmt == "xml":
                    url = XML_URL.format(
                        language=language, celex=document["celex"]
                    )
                else:
                    url = CELLAR_NOTICE_URL.format(celex=document["celex"])
                content: bytes | None = None
                content_type = "application/xml" if fmt == "xml" else "text/html"
                retrieved_at = (
                    datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                )
                if raw_path.exists() and not args.overwrite:
                    cached = raw_path.read_bytes()
                    if valid_payload(cached, content_type, fmt):
                        content = cached
                        retrieved_at = (
                            datetime.fromtimestamp(
                                raw_path.stat().st_mtime, timezone.utc
                            )
                            .isoformat()
                            .replace("+00:00", "Z")
                        )
                        LOGGER.info("Using cache %s", raw_path)
                if content is None:
                    if fmt == "html":
                        resolved = cellar_xhtml_url(
                            session,
                            document["celex"],
                            language,
                            args.timeout,
                            args.retries,
                            args.sleep,
                        )
                        if resolved is None:
                            LOGGER.warning(
                                "Cannot resolve Cellar XHTML for %s/%s; trying fallback",
                                document["document_id"],
                                language,
                            )
                            continue
                        url = resolved
                    response = fetch(
                        session,
                        url,
                        args.timeout,
                        args.retries,
                        args.sleep,
                        (
                            {"Accept": "text/html,application/xhtml+xml"}
                            if fmt == "html"
                            else None
                        ),
                    )
                    if response and valid_payload(
                        response.content, response.headers.get("Content-Type", ""), fmt
                    ):
                        content = response.content
                        content_type = response.headers.get(
                            "Content-Type", content_type
                        ).split(";", 1)[0]
                        temporary = raw_path.with_suffix(raw_path.suffix + ".tmp")
                        temporary.write_bytes(content)
                        temporary.replace(raw_path)
                    else:
                        LOGGER.warning(
                            "Invalid or unavailable %s for %s/%s; trying fallback",
                            fmt,
                            document["document_id"],
                            language,
                        )
                        continue
                record = {
                    "schema_version": "1.0",
                    "document_id": document["document_id"],
                    "celex": document["celex"],
                    "title": document["title"],
                    "language": language,
                    "requested_articles": document["articles"],
                    "source_url": url,
                    "retrieved_at": retrieved_at,
                    "content_type": content_type,
                    "format": fmt,
                    "raw_path": project_relative(raw_path),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "byte_count": len(content),
                }
                records.append(record)
                success = True
                if args.sleep:
                    time.sleep(args.sleep)
                break
            if not success:
                failures.append(f"{document['document_id']}/{language}")
    records.sort(key=lambda x: (x["document_id"], x["language"]))
    write_jsonl(args.output, records)
    LOGGER.info(
        "Wrote %d successful records; %d failed: %s",
        len(records),
        len(failures),
        ", ".join(failures) or "none",
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
