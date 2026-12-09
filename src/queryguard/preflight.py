"""Check that BIRD gold SQL executes on the selected SQLite databases."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .core import Policy, execute, schema, validate_sql


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", type=Path, default=Path("data/bird/mini_dev_sqlite.json"))
    parser.add_argument("--db-root", type=Path, default=Path("data/bird/dev_databases"))
    parser.add_argument("--db-ids", nargs="+", default=["thrombosis_prediction", "toxicology"])
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    samples = json.loads(args.questions.read_text(encoding="utf-8"))
    samples = [s for s in samples if s["db_id"] in set(args.db_ids)][:args.limit]
    policy = Policy(sensitive_columns=(), detail_tables=(), allow_detail=True, max_rows=10000, timeout_seconds=10)
    errors = []
    for index, sample in enumerate(samples):
        db_id = sample["db_id"]
        db = args.db_root / db_id / f"{db_id}.sqlite"
        try:
            sql = validate_sql(sample["SQL"], schema(db), policy)
            execute(db, sql, policy)
        except Exception as exc:
            errors.append({"index": index, "question_id": sample.get("question_id"), "error": str(exc)})
    print(json.dumps({"checked": len(samples), "gold_errors": errors}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
