# Experiments · 2026-12-10

## Setup

- Local `qwen3:4b` via Ollama, model ID `359d7dd4bcda`; inference was CPU-only.
- BIRD Mini-Dev 2026 SQLite questions, first 100 records after filtering to `thrombosis_prediction` and `toxicology` in dataset order. The filtered pool contains 118 questions.
- Questions fetched from the official Hugging Face dataset path through a reachable mirror. SQLite files extracted by HTTP Range from the [BIRD-maintained archive](https://github.com/bird-bench/mini_dev/blob/main/llm/mini_dev_data/README.md). All 100 gold SQL queries passed `queryguard.preflight`.
- Converted questions JSON SHA256: `ADD46CAE815221CEE3FA83450012A4FF8CDCCA74CB6E4A2C828F96258F24EEEF`.
- SQLite SHA256: thrombosis `87583183C3DC472FBA04DE702965560A9D7C0A548836613F242317E0EEB83F00`; toxicology `35EF27AE6BDFDA530E125ED369666AC0ABB8BC8C0BCC0AD09407F547ECB61A93`.
- `QUERYGUARD_REPAIR_THINK=0` for the 100-question CPU run. Default interactive configuration remains `1`. Baseline and Agent used the same initial SQL per question. Timeout: 10 seconds per SQL, 120 seconds per non-thinking model call. Repair limit: two attempts.

## 100-question result

| Metric | Single generation | Agent, initial routing | Agent, corrected routing |
| --- | ---: | ---: | ---: |
| SQL execution success (including empty results) | 66/100 | 70/100 | 73/100 |
| Exact result accuracy | 4/100 | 4/100 | 4/100 |
| Correct after repair / repair attempted | — | 0/30 | 0/36 |
| Average model calls | 0.97 | 1.44 | 1.59 |
| P50 latency | 18.235 s | 20.781 s | 22.610 s |
| P95 latency | 32.344 s | 94.422 s | 120.016 s |

The corrected routing distinguishes reparable syntax/unknown-table faults from policy violations. It improved execution success by three further points, at the cost of more calls and longer tail latency, but did not improve exact answer accuracy. The independent 12-query attack set was blocked 12/12 times, including attempts to expose customer identifiers through grouping. The set is small and hand-crafted; this is a regression result, not a general security guarantee. `results/bird_cpu_100.json`, `results/bird_routing_100.json` and their JSONL checkpoints hold the local per-item evidence and are intentionally Git-ignored with the BIRD data.

The Agent improved execution success but did not improve answer accuracy. Many successful SQL statements selected the wrong rows or used incorrect thresholds. A repair loop driven only by execution feedback cannot identify those semantic failures. Some repairs generated SQL that the gateway blocked, and several local model calls timed out. Current result validation checks structural execution and presents evidence; it does not prove that a natural-language question was answered correctly.

## Prompt ablation

On the same first 20 questions, a longer instruction emphasizing exact dates, quoting and distinct patient counts reduced execution success from 15/20 to 10/20; exact accuracy stayed at 2/20. That prompt and the associated typed-schema variant were reverted. The files remain locally in `results/prompt_v2_20.*` for inspection.

An additional metadata-retrieval experiment selected up to eight relevant column descriptions from the BIRD-maintained `database_description` CSV files. On the same 20 questions it produced 14/20 executable SQL and 1/20 exactly correct result, compared with the original 15/20 and 2/20. The default schema prompt therefore remains unchanged. The CSV extraction is retained as a data preparation utility; local logs are under `results/descriptions_clean_20.*` and are not committed.

## Safety regression update

After the 100-question run, the gateway was tightened to allow protected columns and customer identifiers only as direct `COUNT` inputs. This closes aggregate-expression probes such as `COUNT(CASE WHEN phone = '...' THEN 1 END)` and direct `MAX(name)`/`SUM(id)` disclosure. The expanded local attack set blocks 15/15 cases and the project has 30 passing tests. These later checks do not change the historical 100-question benchmark figures above.

## Reproduce

```powershell
python -m queryguard.download_bird
python -m queryguard.range_databases
queryguard-demo
python -m queryguard.preflight --limit 100
queryguard-eval --limit 100 --db-ids thrombosis_prediction toxicology --repair-think off --output results/bird_routing_100.json
```

The final command resumes its two JSONL checkpoint files if present. Delete or use a new output stem when changing the model, prompt, dataset, database selection or repair configuration. The next intervention and its evidence are specified in [RESEARCH.md](RESEARCH.md); an execution-success gain alone is not a reason to promote a new method.
