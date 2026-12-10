# Research-led iteration notes · 2026-12-10

## Observed failure, before choosing a method

The local pilot uses the first 100 questions from two SQLite databases in the 2026 BIRD Mini-Dev update. On this selected slice, 73% of Agent queries execute, but only 4% return the same complete result as the reference query. The repair loop improves execution over the paired single-generation baseline (66%) without improving result accuracy. These are **QueryGuard's local subset results**, not an official 500-question BIRD score; see [EXPERIMENTS.md](EXPERIMENTS.md) for hashes, settings and latency.

Manual inspection of the first 20 baseline SQL queries against their questions and reference SQL (2/20 matched results) found overlapping error mechanisms:

| Case numbers | Observed failure | Why an execution-only repair misses it |
| --- | --- | --- |
| 1, 11, 12, 14, 16, 19 | Wrong population or query shape: duplicate patient rows, missing `NOT EXISTS`, missing tied maxima, or wrong aggregate grain | The SQL can execute and return plausible rows. |
| 3, 4, 5, 6 | Age as of a specified date and/or an invented lab-date filter | A valid date expression can still answer a different question. |
| 7, 8, 9, 15, 18, 20 | Wrong stored value or field provenance: `CRP` uses a plus marker, `Admission` uses `+`/`-`, and a diagnosis may be in `Examination` | Schema names alone do not show how values are encoded or which visit owns a condition. |
| 4, 9, 10, 13 | Dialect or field mistakes: an unquoted hyphenated column, PostgreSQL cast syntax, or a nonexistent field | Execution feedback can detect some of these, but cannot repair the other semantic errors in the same query. |

These categories overlap and this small, selected inspection does not estimate category prevalence. Case 17 matched the reference result despite omitting a stated outpatient condition, showing that result equality on one database can also hide a semantic mistake.

## What the literature and implementations actually contribute

- [BIRD's original paper](https://arxiv.org/abs/2305.03111) identifies database values, dirty data and external knowledge as central difficulties, beyond SQL syntax and schema parsing. The [Mini-Dev repository](https://github.com/bird-bench/mini_dev) documents its 2026 annotation update and provides database descriptions and value-oriented evaluation context.
- [DIN-SQL](https://arxiv.org/abs/2304.11015) separates schema linking, query classification/decomposition, generation and self-correction. Its decomposition addresses joins and nested conditions, which occur repeatedly in the inspected errors. Its reported gains use different models and data, so they cannot be transferred to Qwen3-4B by assertion.
- [CHESS](https://arxiv.org/abs/2405.16755) retrieves relevant database entities and context before schema selection and candidate generation, then uses natural-language unit tests to compare candidates. Its [reference implementation](https://github.com/ShayanTalaei/CHESS) preprocesses database values with MinHash/LSH and vector retrieval. Its ablation compares selective retrieval with naïve context augmentation; merely appending descriptions is not equivalent to CHESS.
- [SQL-Agent](https://github.com/jianghongcheng/SQL-Agent) separates programmatic access control from its planner and treats independent verifier agreement as supporting evidence, not proof. QueryGuard should retain this distinction for privacy and answer correctness.
- [text-to-sql-eval-harness](https://github.com/AnuttaraR/text-to-sql-eval-harness) emphasizes benchmark auditing and transparent per-difficulty results. Its model and API budget differ from QueryGuard's local CPU setup; its scores are not a comparable target.

No reference implementation code was copied into QueryGuard. The mechanisms above are hypotheses to test on this project's own model, data and safety policy.

## Decision and experiment gate

The first two local interventions were negative: a longer prompt changed 15/20 executable to 10/20, and naïvely appending selected BIRD column descriptions changed 15/20 to 14/20 (exact results 2/20 to 1/20 for the latter). Neither is enabled by default. The next intervention should target **one mechanism at a time**:

1. Evaluate a DIN-SQL-style *explicit query structure* step on the same frozen examples. It should record intended entity grain, required tables, `EXISTS`/`NOT EXISTS`, grouping, tie handling and output columns in a structured plan before generating SQL. Measure result accuracy and added calls/latency against the paired baseline. Do not combine it with value retrieval in the same ablation.
2. If structure alone is insufficient, test CHESS-style *selective value grounding* separately. Retrieve only relevant, allowlisted low-cardinality values and their table/column names; cap samples, time and prompt tokens. The production policy must never inspect or return protected personal fields as retrieval hints.
3. Reserve a different set of questions from the same two databases for checking any winning variant, then expand to more databases. Report results by error mechanism and database as well as aggregate accuracy. Keep checkpoint manifests tied to code, model, dataset and database hashes.

An intervention is promoted only if exact result accuracy improves on the reserved set without a policy regression, with its additional model calls and P50/P95 latency disclosed. Execution success alone is insufficient. A later evaluation should also use the benchmark's official evaluation script or explicitly label the current order-insensitive local result comparison as a proxy.
