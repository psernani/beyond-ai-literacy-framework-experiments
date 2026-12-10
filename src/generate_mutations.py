#!/usr/bin/env python3
"""Create extractive correct answers, controlled mutations, and gold annotations."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from utils.io_utils import JSONLValidationError, read_jsonl, write_jsonl
from utils.mutations import MUTATORS, MutationResult, select_mutations, stable_id
from utils.text_utils import split_sentences, word_count

LOGGER = logging.getLogger("generate_mutations")
TRIGGERS = re.compile(
    r"(?i)\b(shall|must|may|deve|devono|può|possono|controller|processor|provider|fornitore|interessato|if|where|when|se|qualora|salvo|unless|except|\d+)\b"
)


def choose_sentence(text: str) -> str | None:
    """Choose a concise, auditable source sentence using deterministic ranking."""
    meaningful = [
        sentence for sentence in split_sentences(text) if word_count(sentence) >= 8
    ]
    preferred = [
        sentence
        for sentence in meaningful
        if 12 <= word_count(sentence) <= 80 and TRIGGERS.search(sentence)
    ]
    candidates = preferred or meaningful
    return min(candidates, key=lambda x: (word_count(x), x)) if candidates else None


def correct_answer(citation: str, sentence: str, language: str) -> str:
    """Construct a language-specific near-extractive answer."""
    prefix = "According to" if language == "EN" else "Ai sensi del"
    body = sentence[:1].lower() + sentence[1:] if sentence else sentence
    return f"{prefix} {citation}, {body}"


def _answer_record(
    provision: dict[str, Any],
    answer: str,
    correct: bool,
    mutation_type: str,
    mutation_id: str | None,
    seed: int,
) -> dict[str, Any]:
    record = {
        "schema_version": "1.0",
        "answer_id": stable_id(
            "ans",
            provision["provision_id"],
            "correct" if correct else "incorrect",
            mutation_type,
            hashlib.sha256(answer.encode()).hexdigest(),
        ),
        "provision_id": provision["provision_id"],
        "parallel_id": provision["parallel_id"],
        "document_id": provision["document_id"],
        "celex": provision["celex"],
        "language": provision["language"],
        "citation": provision["citation"],
        "source_text": provision["text"],
        "answer_text": answer,
        "is_correct": correct,
        "mutation_type": mutation_type,
        "mutation_id": mutation_id,
        "source_text_sha256": provision["text_sha256"],
        "generation_method": "deterministic_extract_and_mutate",
        "seed": seed,
    }
    return record


def _gold(
    record: dict[str, Any], citation: str, result: MutationResult | None, seed: int
) -> dict[str, Any]:
    if result is None:
        gold = {
            "schema_version": "1.0",
            "answer_id": record["answer_id"],
            "provision_id": record["provision_id"],
            "expected_verdict": "correct",
            "error_type": "none",
            "severity": 0,
            "correct_citation": citation,
            "presented_citation": citation,
            "evidence_text": None,
            "evidence_start": None,
            "evidence_end": None,
            "original_fragment": None,
            "mutated_fragment": None,
            "mutation_rule": None,
            "seed": seed,
        }
    else:
        presented = citation
        if result.mutation_type == "citation":
            prefix_end = record["answer_text"].find(
                ",", record["answer_text"].find(",") + 1
            )
            presented = (
                record["answer_text"][:prefix_end]
                .removeprefix("According to ")
                .removeprefix("Ai sensi del ")
                if prefix_end > 0
                else record["answer_text"]
            )
        gold = {
            "schema_version": "1.0",
            "answer_id": record["answer_id"],
            "provision_id": record["provision_id"],
            "expected_verdict": "incorrect",
            "error_type": result.mutation_type,
            "severity": 1,
            "correct_citation": citation,
            "presented_citation": presented,
            "evidence_text": result.source_evidence_text,
            "evidence_start": result.source_evidence_start,
            "evidence_end": result.source_evidence_end,
            "original_fragment": result.original_fragment,
            "mutated_fragment": result.mutated_fragment,
            "mutation_rule": result.mutation_rule,
            "seed": seed,
        }
    return gold


def balanced_assignments(
    provisions: list[dict[str, Any]],
    mutation_types: list[str],
    provisions_per_law: int,
    mutations_per_provision: int,
    seed: int,
) -> dict[str, list[MutationResult]]:
    """Select provisions and mutations with equal type counts within every law."""
    assignments: dict[str, list[MutationResult]] = {}
    per_type, remainder = divmod(
        provisions_per_law * mutations_per_provision, len(mutation_types)
    )
    if remainder:
        raise ValueError(
            "provisions-per-law * mutations-per-provision must be divisible "
            "by the number of mutation types"
        )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for provision in provisions:
        grouped[provision["document_id"]].append(provision)
    if not grouped:
        raise ValueError("no provisions remain after filtering")

    target_counts = (per_type,) * len(mutation_types)
    target_state = (provisions_per_law, target_counts)
    for document_id in sorted(grouped):
        candidates: list[tuple[dict[str, Any], dict[str, MutationResult]]] = []
        for provision in grouped[document_id]:
            sentence = choose_sentence(provision["text"])
            if sentence is None:
                continue
            base = correct_answer(
                provision["citation"], sentence, provision["language"]
            )
            applicable = {
                name: result
                for name in mutation_types
                if (
                    result := MUTATORS[name](
                        base, provision["language"], provision["text"]
                    )
                )
                is not None
            }
            if len(applicable) >= mutations_per_provision:
                candidates.append((provision, applicable))
        candidates.sort(
            key=lambda item: (
                -len(item[1]),
                stable_id("order", seed, item[0]["provision_id"]),
            )
        )

        # State is (number of selected provisions, counts by mutation type).
        # Each value records candidate indexes and their assigned mutation names.
        states: dict[
            tuple[int, tuple[int, ...]], list[tuple[int, tuple[str, ...]]]
        ] = {(0, (0,) * len(mutation_types)): []}
        for index, (_, applicable) in enumerate(candidates):
            updated = dict(states)
            for (selected, counts), chosen in states.items():
                if selected >= provisions_per_law:
                    continue
                available = [
                    name
                    for type_index, name in enumerate(mutation_types)
                    if name in applicable and counts[type_index] < per_type
                ]
                for names in itertools.combinations(
                    available, mutations_per_provision
                ):
                    next_counts = list(counts)
                    for name in names:
                        next_counts[mutation_types.index(name)] += 1
                    state = (selected + 1, tuple(next_counts))
                    updated.setdefault(state, chosen + [(index, names)])
            states = updated
            if target_state in states:
                break
        if target_state not in states:
            applicable_counts = Counter(
                name for _, results in candidates for name in results
            )
            raise ValueError(
                f"cannot build a balanced allocation for {document_id}: "
                f"{len(candidates)} candidate provisions; applicable counts "
                f"{dict(applicable_counts)}"
            )
        for index, names in states[target_state]:
            provision, applicable = candidates[index]
            assignments[provision["provision_id"]] = [
                applicable[name] for name in names
            ]
    return assignments


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, default=Path("data/source_provisions.jsonl")
    )
    parser.add_argument(
        "--answers-output", type=Path, default=Path("data/synthetic_answers.jsonl")
    )
    parser.add_argument(
        "--gold-output", type=Path, default=Path("data/gold_annotations.jsonl")
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--mutations-per-provision", type=int, default=3)
    parser.add_argument(
        "--mutation-types", nargs="+", choices=list(MUTATORS), default=list(MUTATORS)
    )
    parser.add_argument("--max-provisions", type=int)
    parser.add_argument(
        "--balanced-by-law",
        action="store_true",
        help="select equal provision and mutation-type counts within each law",
    )
    parser.add_argument(
        "--provisions-per-law",
        type=int,
        default=6,
        help="number selected from each law in --balanced-by-law mode (default: 6)",
    )
    parser.add_argument("--languages", nargs="+", choices=["EN", "IT"])
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(levelname)s %(message)s",
    )
    if args.mutations_per_provision < 0 or args.provisions_per_law <= 0:
        LOGGER.error(
            "mutations-per-provision cannot be negative; "
            "provisions-per-law must be positive"
        )
        return 2
    if args.balanced_by_law and args.max_provisions is not None:
        LOGGER.error("--max-provisions cannot be combined with --balanced-by-law")
        return 2
    if not args.overwrite and (
        args.answers_output.exists() or args.gold_output.exists()
    ):
        LOGGER.error("Output exists; pass --overwrite to replace it")
        return 1
    try:
        provisions = read_jsonl(args.input)
    except JSONLValidationError as exc:
        LOGGER.error("%s", exc)
        return 1
    provisions = sorted(provisions, key=lambda x: x["provision_id"])
    if args.languages:
        provisions = [x for x in provisions if x["language"] in args.languages]
    if args.max_provisions is not None:
        provisions = provisions[: args.max_provisions]
    balanced: dict[str, list[MutationResult]] | None = None
    if args.balanced_by_law:
        try:
            balanced = balanced_assignments(
                provisions,
                args.mutation_types,
                args.provisions_per_law,
                args.mutations_per_provision,
                args.seed,
            )
        except ValueError as exc:
            LOGGER.error("%s", exc)
            return 1
        provisions = [x for x in provisions if x["provision_id"] in balanced]
    answers: list[dict[str, Any]] = []
    gold: list[dict[str, Any]] = []
    skipped = Counter({name: 0 for name in args.mutation_types})
    for provision in provisions:
        sentence = choose_sentence(provision["text"])
        if sentence is None:
            LOGGER.warning("No meaningful sentence for %s", provision["provision_id"])
            continue
        base = correct_answer(provision["citation"], sentence, provision["language"])
        answer = _answer_record(provision, base, True, "none", None, args.seed)
        answers.append(answer)
        gold.append(_gold(answer, provision["citation"], None, args.seed))
        selected = (
            balanced[provision["provision_id"]]
            if balanced is not None
            else select_mutations(
                base,
                provision["language"],
                provision["text"],
                args.mutation_types,
                args.mutations_per_provision,
                args.seed,
                provision["provision_id"],
            )
        )
        selected_types = {x.mutation_type for x in selected}
        for name in args.mutation_types:
            if (
                name not in selected_types
                and MUTATORS[name](base, provision["language"], provision["text"])
                is None
            ):
                skipped[name] += 1
        for result in selected:
            if result.text == base:
                raise ValueError("mutation returned unchanged text")
            mutation_id = stable_id(
                "mut",
                provision["provision_id"],
                result.mutation_type,
                result.mutation_rule,
                result.original_fragment,
                result.mutated_fragment,
            )
            answer = _answer_record(
                provision,
                result.text,
                False,
                result.mutation_type,
                mutation_id,
                args.seed,
            )
            answers.append(answer)
            gold.append(_gold(answer, provision["citation"], result, args.seed))
    write_jsonl(args.answers_output, answers)
    write_jsonl(args.gold_output, gold)
    LOGGER.info(
        "Wrote %d answers and %d gold annotations from %d provisions",
        len(answers),
        len(gold),
        len(provisions),
    )
    LOGGER.info("Inapplicable mutation counts: %s", dict(skipped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
