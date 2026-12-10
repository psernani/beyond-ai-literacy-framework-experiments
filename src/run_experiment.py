#!/usr/bin/env python3
"""Run the three prompt conditions with a model served by Ollama."""

import argparse
import json
from pathlib import Path

import requests

from utils.io_utils import read_jsonl
from utils.prompt_utils import CONDITION_FILES, render_prompt


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True, help="Ollama model tag")
    parser.add_argument(
        "--answers", type=Path, default=Path("data/synthetic_answers.jsonl")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("results/raw_outputs.jsonl")
    )
    parser.add_argument("--prompts-dir", type=Path, default=Path("prompts"))
    parser.add_argument("--ollama-url", default="http://localhost:11434")
    parser.add_argument(
        "--conditions",
        nargs="+",
        choices=CONDITION_FILES,
        default=list(CONDITION_FILES),
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--max-tokens", type=int, default=500)
    parser.add_argument("--max-items", type=int)
    args = parser.parse_args()

    answers = read_jsonl(args.answers)
    if args.max_items:
        answers = answers[: args.max_items]
    templates = {
        condition: (args.prompts_dir / CONDITION_FILES[condition]).read_text(
            encoding="utf-8"
        )
        for condition in args.conditions
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as output:
        for answer in answers:
            for condition, template in templates.items():
                prompt = render_prompt(template, answer)
                for repetition in range(args.runs):
                    record = {
                        "answer_id": answer["answer_id"],
                        "condition": condition,
                        "model": args.model,
                        "repetition": repetition,
                    }
                    try:
                        response = requests.post(
                            f"{args.ollama_url.rstrip('/')}/api/chat",
                            json={
                                "model": args.model,
                                "messages": [{"role": "user", "content": prompt}],
                                "stream": False,
                                "options": {
                                    "temperature": args.temperature,
                                    "num_predict": args.max_tokens,
                                    "seed": 42 + repetition,
                                },
                            },
                            timeout=300,
                        )
                        response.raise_for_status()
                        record["response"] = response.json()["message"]["content"]
                    except Exception as error:
                        record["error"] = str(error)
                    output.write(json.dumps(record, ensure_ascii=False) + "\n")
                    output.flush()


if __name__ == "__main__":
    main()
