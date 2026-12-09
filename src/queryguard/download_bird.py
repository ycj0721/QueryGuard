"""Fetch official BIRD Mini-Dev questions; databases are a separate official archive."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import requests


QUESTIONS_URL = "https://huggingface.co/datasets/birdsql/bird_mini_dev/resolve/main/data/mini_dev_sqlite.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("data/bird/mini_dev_sqlite.json"))
    parser.add_argument("--url", default=QUESTIONS_URL, help="Official or trusted mirror JSONL URL")
    args = parser.parse_args()
    response = requests.get(args.url, timeout=60)
    response.raise_for_status()
    samples = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Downloaded {len(samples)} official SQLite questions to {args.output}")
    print("DB distribution:", dict(Counter(s["db_id"] for s in samples).most_common()))


if __name__ == "__main__":
    main()
