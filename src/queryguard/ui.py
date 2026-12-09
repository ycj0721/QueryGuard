"""Streamlit interface; run with streamlit run src/queryguard/ui.py."""
from __future__ import annotations

import os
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
db_path = Path(os.getenv("QUERYGUARD_DB", "data/demo.sqlite"))
question = st.text_input("提出一个业务问题", "各区域的已支付销售额是多少？")
allow_detail = st.checkbox("我已确认本次查询需要客户明细（仍禁止直接读取手机号、邮箱等敏感字段）")
if st.button("运行分析", type="primary"):
    if not db_path.is_file():
        st.error("请先运行 queryguard-demo 创建演示数据库。")
    else:
        with st.spinner("正在生成并检查 SQL..."):
            try:
                result = QueryAgent(policy=Policy(allow_detail=allow_detail)).ask(question, db_path)
            except Exception as exc:
                st.error(f"本地模型连接失败：{exc}")
            else:
                st.write(result["answer"])
                st.code(result["sql"], language="sql")
                if result.get("rows"):
                    frame = pd.DataFrame(result["rows"], columns=result["columns"])
                    st.dataframe(frame, use_container_width=True)
                    if len(frame.columns) == 2 and pd.api.types.is_numeric_dtype(frame.iloc[:, 1]):
                        st.bar_chart(frame.set_index(frame.columns[0]))
                with st.expander("调用轨迹"):
                    st.json(result["trace"])
