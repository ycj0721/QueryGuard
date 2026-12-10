# QueryGuard

本地 Qwen3-4B 驱动的安全、自修复 Text-to-SQL 数据分析 Agent。自然语言问题经过 Schema 检索、SQL 生成、策略校验、只读执行、分类修复和结果验证；API、Streamlit 页面及评测脚本使用同一核心流程。

## 快速运行（Windows PowerShell）

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ollama pull qwen3:4b
queryguard-demo
uvicorn queryguard.api:app --reload
```

访问 `http://127.0.0.1:8000/docs`，或者在另一终端运行 `streamlit run src/queryguard/ui.py`。示例问题：`各区域的已支付销售额是多少？`。本机已有 Ollama 模型时无需重复下载。

Streamlit 左侧可切换到“评测面板”，直接读取 `results/bird_routing_100.json` 展示基线与 Agent 指标。

分析页可勾选“追加独立 SQL 一致性复核”，API 可传 `semantic_review: true`。复核 SQL 仍需通过相同安全网关；两条查询结果冲突时提示人工核对，生成相同 SQL 时不视为独立证据。该功能增加本地模型调用时间，默认关闭；结果一致也不能证明业务语义正确。

Docker 使用 `docker compose up --build` 启动 API 与独立 Ollama 容器。首次运行还需执行 `docker compose exec ollama ollama pull qwen3:4b`；容器中的模型与宿主机模型分开存储。Streamlit 界面上的客户明细确认仅用于本地演示，API 仍按默认策略拒绝明细。

## 安全边界

SQLGlot 解析整条 SQL，只允许单条查询；拒绝写入、管理命令和未授权表。默认禁止直接读取 `phone`、`email`、`id_card` 等敏感列，客户标识仅允许直接计数，客户明细须人工确认；数据库使用 SQLite 只读连接、`query_only`、执行超时与返回行数上限。策略拒绝不会进入修复循环。此工程是演示级策略网关，实际生产还需身份认证、数据库权限隔离和审计存储。

错误按语法、字段、表连接、空结果、超时分流，最多两次修复。初次生成关闭 Qwen 思考模式，修复先尝试思考模式；若本机 CPU 推理超时或没有返回有效 JSON，则自动回退到非思考模式，额外调用也计入模型调用次数。返回 SQL、结果及调用轨迹。达到行数上限会明确标注截断，结果解释采用确定性摘要，避免凭空编造业务结论。

在 CPU 上做大批量实验时，可用 `queryguard-eval --repair-think off ...` 关闭修复思考模式；输出报告记录该设置，不能与思考模式成绩混用。

## BIRD Mini-Dev 评测

官方 [Mini-Dev 仓库](https://github.com/bird-bench/mini_dev) 指向 [Hugging Face 数据发布页](https://huggingface.co/datasets/birdsql/bird_mini_dev) 作为当前标准版本。数据库和题目应下载至 `data/bird/`（被 Git 忽略，避免把大型第三方数据推入仓库）。题目路径为 `data/bird/mini_dev_sqlite.json`，数据库路径为 `data/bird/dev_databases/<db_id>/<db_id>.sqlite`。当前脚本接受原版题目 JSON 中的 `db_id`、`question`、`SQL` 字段。

运行 `python -m queryguard.download_bird` 下载 2026 版 SQLite 题目；网络受限时可通过 `--url` 指定可信镜像。运行 `python -m queryguard.range_databases` 从约 801 MB 的[BIRD 官方数据库包](https://github.com/bird-bench/mini_dev/blob/main/llm/mini_dev_data/README.md)按需提取 `thrombosis_prediction` 与 `toxicology` 两库（共 118 题）及附带的字段说明 CSV；如果服务器不支持分段请求，可运行 `python -m queryguard.download_databases --db-ids thrombosis_prediction toxicology` 下载完整压缩包后提取。字段说明当前不进入默认生成提示，原因见[实验报告](docs/EXPERIMENTS.md)。旧版数据库与新版题目可能不完全匹配，正式成绩须核对数据版本。

```powershell
python -m queryguard.preflight --limit 100
queryguard-eval --limit 100 --db-ids thrombosis_prediction toxicology --repair-think off --questions data/bird/mini_dev_sqlite.json --db-root data/bird/dev_databases
pytest -q
```

评测输出 `results/benchmark.json`，同时逐题写入 `.baseline.jsonl` 和 `.agent.jsonl` 断点文件；新运行还会写入 `.meta.json`，记录题目、数据库、代码哈希与模型配置，防止不同实验误用旧断点。对照组复用同一条初始 SQL，只在 Agent 组失败时触发修复。统计执行成功率、结果准确率、修复成功率、模型调用次数及 P50/P95 延迟。达到行数上限的查询不会被算作准确结果。对于 SQL 结果，准确率是结果行的顺序无关比较；安全攻击拦截率由独立安全测试评估。正式报告应记录数据集版本、选题规则、模型摘要与机器配置，不应将演示测试伪称为 BIRD 成绩。

本机 CPU 上的首轮 100 题实验及其限制见 [实验报告](docs/EXPERIMENTS.md)；逐题错误分析、论文依据和下一轮消融方案见 [研究笔记](docs/RESEARCH.md)。

## 工程结构

- `src/queryguard/core.py`：Schema 检索、策略网关与 SQLite 执行沙箱
- `src/queryguard/agent.py`：LangGraph 状态机与 Ollama 调用
- `src/queryguard/evaluate.py`：基线与修复对照实验
- `src/queryguard/api.py`、`ui.py`：API 与交互界面
- `tests/`：策略与修复回归测试

## 许可与数据

项目代码以 MIT 许可发布。BIRD 数据不在此仓库再分发，使用前请阅读其官方数据卡和许可。演示数据为虚构数据。
