#!/usr/bin/env python3
"""Compute the main experiment metrics directly from Ollama outputs."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from utils.io_utils import read_jsonl

LABELS = ["none", "modality", "actor", "number", "condition", "exception", "citation"]


def rate(part, total):
    return part / total if total else None


def macro_f1(rows):
    scores = []
    for label in LABELS:
        tp = sum(gold == label and predicted == label for gold, predicted in rows)
        fp = sum(gold != label and predicted == label for gold, predicted in rows)
        fn = sum(gold == label and predicted != label for gold, predicted in rows)
        scores.append(2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0)
    return sum(scores) / len(scores)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("results/raw_outputs.jsonl"))
    parser.add_argument(
        "--gold", type=Path, default=Path("data/gold_annotations.jsonl")
    )
    parser.add_argument(
        "--answers", type=Path, default=Path("data/synthetic_answers.jsonl")
    )
    parser.add_argument("--output", type=Path, default=Path("results/metrics.json"))
    args = parser.parse_args()

    gold = {row["answer_id"]: row for row in read_jsonl(args.gold)}
    answers = {row["answer_id"]: row for row in read_jsonl(args.answers)}
    groups = defaultdict(list)

    for raw in read_jsonl(args.input):
        prediction = None
        try:
            prediction = json.loads(raw["response"])
        except (KeyError, json.JSONDecodeError, TypeError):
            pass
        annotation = gold[raw["answer_id"]]
        source = answers[raw["answer_id"]]["source_text"]
        groups[raw["condition"]].append((raw, prediction, annotation, source))

    metrics = {}
    for condition, records in groups.items():
        valid = [row for row in records if isinstance(row[1], dict)]
        decisions = [
            (
                row[2]["error_type"],
                row[1].get("error_type") if isinstance(row[1], dict) else None,
            )
            for row in records
        ]
        verdict_correct = sum(
            prediction.get("verdict") == annotation["expected_verdict"]
            for _, prediction, annotation, _ in valid
        )
        false_accusations = sum(
            annotation["expected_verdict"] == "correct"
            and prediction.get("verdict") == "incorrect"
            for _, prediction, annotation, _ in valid
        )
        correct_answers = sum(
            row[2]["expected_verdict"] == "correct" for row in records
        )
        criticisms = [
            (prediction, source)
            for _, prediction, _, source in valid
            if prediction.get("verdict") == "incorrect"
        ]
        supported = sum(
            isinstance(prediction.get("evidence_quote"), str)
            and prediction["evidence_quote"] in source
            for prediction, source in criticisms
        )
        repeated = defaultdict(list)
        for raw, prediction, _, _ in records:
            repeated[raw["answer_id"]].append(
                (prediction.get("verdict"), prediction.get("error_type"))
                if isinstance(prediction, dict)
                else None
            )
        consistent = sum(len(set(values)) == 1 for values in repeated.values())
        metrics[condition] = {
            "calls": len(records),
            "valid_json_rate": rate(len(valid), len(records)),
            "verdict_accuracy": rate(verdict_correct, len(records)),
            "macro_f1": macro_f1(decisions),
            "false_accusation_rate": rate(false_accusations, correct_answers),
            "supported_criticism_rate": rate(supported, len(criticisms)),
            "consistent_answer_rate": rate(consistent, len(repeated)),
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
