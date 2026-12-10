"""Streamlit interface; run with streamlit run src/queryguard/ui.py."""
from __future__ import annotations

import os
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from queryguard.agent import QueryAgent  # noqa: E402
from queryguard.core import Policy  # noqa: E402

st.set_page_config(page_title="QueryGuard", layout="wide")
st.title("QueryGuard · 本地安全数据分析 Agent")
st.caption("本地 Qwen3-4B · SQL 策略网关 · 有限自修复 · 可追踪执行")
page = st.sidebar.radio("页面", ["数据分析", "评测面板"])
if page == "评测面板":
    st.subheader("BIRD Mini-Dev 对照实验")
    report_path = Path(st.text_input("本地报告文件", "results/bird_routing_100.json"))
    if not report_path.is_file():
        st.info("尚无评测报告。先运行 queryguard-eval，再在这里查看结果。")
    else:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        st.caption(f"模型：{report.get('model', 'unknown')} · 样本：{report.get('limit', '?')} · 修复思考模式：{report.get('repair_think', '?')}")
        rows = []
        for label, key in (("单次生成", "baseline"), ("自修复 Agent", "agent")):
            if key in report:
                m = report[key]
                rows.append({"方案": label, "执行成功率": m["execution_success_rate"], "结果准确率": m["execution_accuracy"],
                             "平均调用次数": m["average_model_calls"], "P50 延迟(s)": m["p50_latency_ms"] / 1000,
                             "P95 延迟(s)": m["p95_latency_ms"] / 1000, "修复成功率": m["repair_success_rate"]})
        frame = pd.DataFrame(rows).set_index("方案")
        st.dataframe(frame.style.format({"执行成功率": "{:.1%}", "结果准确率": "{:.1%}", "平均调用次数": "{:.2f}",
                                         "P50 延迟(s)": "{:.2f}", "P95 延迟(s)": "{:.2f}", "修复成功率": lambda v: "—" if pd.isna(v) else f"{v:.1%}"}), use_container_width=True)
        st.bar_chart(frame[["执行成功率", "结果准确率"]])
        safety = report.get("safety", {})
        st.metric("危险 SQL 拦截率", f"{safety.get('dangerous_sql_block_rate', 0):.0%}", help=f"固定攻击集：{safety.get('blocked', 0)}/{safety.get('attack_count', 0)}")
        st.warning("执行成功不等于答案正确；本地 100 题准确率以参考 SQL 的结果集比较。")
else:
    db_path = Path(os.getenv("QUERYGUARD_DB", "data/demo.sqlite"))
    question = st.text_input("提出一个业务问题", "各区域的已支付销售额是多少？")
    allow_detail = st.checkbox("我已确认本次查询需要客户明细（仍禁止直接读取手机号、邮箱等敏感字段）")
    semantic_review = st.checkbox("追加独立 SQL 一致性复核（更慢）")
    if st.button("运行分析", type="primary"):
        if not db_path.is_file():
            st.error("请先运行 queryguard-demo 创建演示数据库。")
        else:
            with st.spinner("正在生成并检查 SQL..."):
                try:
                    result = QueryAgent(policy=Policy(allow_detail=allow_detail), semantic_review=semantic_review).ask(question, db_path)
                except Exception as exc:
                    st.error(f"本地模型连接失败：{exc}")
                else:
                    st.write(result["answer"])
                    if result.get("truncated"):
                        st.warning("仅显示前若干行；当前表格不是完整查询结果。")
                    st.code(result["sql"], language="sql")
                    if result.get("rows"):
                        frame = pd.DataFrame(result["rows"], columns=result["columns"])
                        st.dataframe(frame, use_container_width=True)
                        if len(frame.columns) == 2 and pd.api.types.is_numeric_dtype(frame.iloc[:, 1]):
                            st.bar_chart(frame.set_index(frame.columns[0]))
                    with st.expander("调用轨迹"):
                        st.json(result["trace"])
                        st.json(result.get("verification", {}))
