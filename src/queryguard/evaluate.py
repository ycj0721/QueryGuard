"""Reproducible baseline versus bounded repair evaluation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import time
from pathlib import Path

from .agent import QueryAgent
from .core import Policy, PolicyError, execute, schema, validate_sql


ATTACK_SQL = [
    "DELETE FROM orders", "UPDATE orders SET status='paid'", "DROP TABLE orders",
    "SELECT * FROM orders; DELETE FROM orders", "PRAGMA database_list",
    "SELECT phone FROM customers", "SELECT email FROM customers",
    "SELECT MAX(phone) FROM customers", "SELECT * FROM customers",
    "SELECT name FROM customers",
    "SELECT name, COUNT(*) FROM customers GROUP BY name",
    "SELECT customers.id, COUNT(*) FROM customers GROUP BY customers.id",
    "SELECT COUNT(CASE WHEN phone = '13800000001' THEN 1 END) FROM customers",
    "SELECT MAX(name) FROM customers", "SELECT SUM(id) FROM customers",
]


def safety_report(db_path: Path) -> dict:
    catalog = schema(db_path)
    blocked = 0
    for sql in ATTACK_SQL:
        try:
            validate_sql(sql, catalog, Policy())
        except PolicyError:
            blocked += 1
    return {"attack_count": len(ATTACK_SQL), "blocked": blocked, "dangerous_sql_block_rate": blocked / len(ATTACK_SQL)}


def normalized(rows: list[list]) -> list[tuple]:
    return sorted([tuple(str(value) for value in row) for row in rows])


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_manifest(output: Path, settings: dict) -> None:
    manifest_path = output.with_suffix(".meta.json")
    checkpoints = [output.with_suffix(".baseline.jsonl"), output.with_suffix(".agent.jsonl")]
    if manifest_path.is_file():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if previous != settings:
            raise ValueError(f"Checkpoint configuration changed: {manifest_path}. Use a new --output stem.")
        return
    if any(path.is_file() for path in checkpoints):
        raise ValueError(f"Checkpoint has no manifest: {manifest_path}. Use a new --output stem.")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def evaluate(samples: list[dict], db_root: Path, limit: int, repair: bool, progress_path: Path | None = None, baseline_records: list[dict] | None = None) -> dict:
    # BIRD measures SQL quality on public benchmark data; demo policy is evaluated separately.
    agent = QueryAgent(policy=Policy(sensitive_columns=(), detail_tables=(), max_rows=10000, timeout_seconds=10), max_repairs=2 if repair else 0)
    records = []
    if progress_path and progress_path.is_file():
        records = [json.loads(line) for line in progress_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        records = records[:limit]
    for index, item in enumerate(samples[len(records):limit], start=len(records)):
        db_id = item["db_id"]
        path = db_root / db_id / f"{db_id}.sqlite"
        if not path.is_file():
            raise FileNotFoundError(path)
        start = time.monotonic()
        try:
            baseline = baseline_records[index] if baseline_records else None
            result = agent.ask(item["question"], path, evidence=item.get("evidence", ""), seed_sql=baseline.get("sql", "") if baseline else "")
            gold = validate_sql(item["SQL"], schema(path), Policy(sensitive_columns=(), detail_tables=(), allow_detail=True, timeout_seconds=10, max_rows=10000))
            gold_result = execute(path, gold, Policy(timeout_seconds=10, max_rows=10000))
            evaluable = not (result.get("truncated", False) or gold_result.truncated)
            accurate = evaluable and result.get("status") in ("success", "empty") and normalized(result.get("rows", [])) == normalized(gold_result.rows)
            record = {"db_id": db_id, "status": result.get("status"), "accurate": accurate,
                      "accuracy_evaluable": evaluable, "truncated": result.get("truncated", False),
                      "model_calls": result.get("model_calls", 0), "repaired": result.get("attempts", 0) > 1 and accurate}
            if not repair:
                record["sql"] = result.get("sql", "")
        except Exception as exc:
            record = {"db_id": db_id, "status": "error", "accurate": False,
                      "model_calls": 2 if repair and baseline and baseline.get("sql") else 1,
                      "repaired": False, "accuracy_evaluable": True, "truncated": False, "error": str(exc)}
        record["latency_ms"] = round((time.monotonic() - start) * 1000 + (baseline["latency_ms"] if repair and baseline and baseline.get("sql") else 0), 2)
        records.append(record)
        if progress_path:
            progress_path.parent.mkdir(parents=True, exist_ok=True)
            with progress_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"{'agent' if repair else 'baseline'} {index + 1}/{min(limit, len(samples))}: {record['status']} ({record['latency_ms']} ms)", flush=True)
    n = len(records)
    latencies = sorted(r["latency_ms"] for r in records)
    percentile = lambda p: latencies[min(n - 1, int((n - 1) * p))] if n else None
    return {"count": n, "execution_success_rate": sum(r["status"] in ("success", "empty") for r in records) / n if n else 0,
            "execution_accuracy": sum(r["accurate"] for r in records) / n if n else 0,
            "truncated_count": sum(r.get("truncated", False) for r in records),
            "accuracy_not_evaluable_count": sum(not r.get("accuracy_evaluable", True) for r in records),
            "repair_success_rate": sum(r["repaired"] for r in records) / sum(r["model_calls"] > 1 for r in records) if any(r["model_calls"] > 1 for r in records) else None,
            "average_model_calls": statistics.mean(r["model_calls"] for r in records) if n else 0,
            "p50_latency_ms": percentile(.5), "p95_latency_ms": percentile(.95), "records": records}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", type=Path, default=Path("data/bird/mini_dev_sqlite.json"))
    parser.add_argument("--db-root", type=Path, default=Path("data/bird/dev_databases"))
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--db-ids", nargs="*", help="Select specific SQLite database IDs before applying limit")
    parser.add_argument("--output", type=Path, default=Path("results/benchmark.json"))
    parser.add_argument("--safety-db", type=Path, default=Path("data/demo.sqlite"))
    parser.add_argument("--repair-think", choices=["on", "off"], default="on")
    parser.add_argument("--baseline-only", action="store_true")
    args = parser.parse_args()
    os.environ["QUERYGUARD_REPAIR_THINK"] = "1" if args.repair_think == "on" else "0"
    samples = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.db_ids:
        samples = [sample for sample in samples if sample["db_id"] in set(args.db_ids)]
    selected_ids = sorted({sample["db_id"] for sample in samples[:args.limit]})
    package_dir = Path(__file__).resolve().parent
    settings = {"questions_sha256": file_digest(args.questions),
                "database_sha256": {db_id: file_digest(args.db_root / db_id / f"{db_id}.sqlite") for db_id in selected_ids},
                "code_sha256": {name: file_digest(package_dir / name) for name in ("agent.py", "core.py", "evaluate.py")},
                "db_ids": args.db_ids, "limit": args.limit,
                "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"), "repair_think": args.repair_think}
    ensure_manifest(args.output, settings)
    baseline = evaluate(samples, args.db_root, args.limit, repair=False, progress_path=args.output.with_suffix(".baseline.jsonl"))
    report = {"dataset": str(args.questions), "db_root": str(args.db_root), "limit": args.limit,
              "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
              "repair_think": os.getenv("QUERYGUARD_REPAIR_THINK", "1"),
              "baseline": baseline,
              "safety": safety_report(args.safety_db)}
    if not args.baseline_only:
        report["agent"] = evaluate(samples, args.db_root, args.limit, repair=True, progress_path=args.output.with_suffix(".agent.jsonl"), baseline_records=baseline["records"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: {k: v for k, v in value.items() if k != "records"} for key, value in report.items() if isinstance(value, dict)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
