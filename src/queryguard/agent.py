"""Bounded LangGraph workflow and local Ollama adapter."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import TypedDict

import requests
from langgraph.graph import END, StateGraph

from .core import Policy, PolicyError, SqlSyntaxError, UnknownTableError, classify_error, execute, retrieve_schema, schema, validate_sql


class OllamaModel:
    def __init__(self, url: str | None = None, model: str | None = None):
        self.url = (url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.model = model or os.getenv("OLLAMA_MODEL", "qwen3:4b")

    def generate(self, prompt: str, *, think: bool = False) -> dict:
        if think:
            try:
                result = self._request(prompt, think=True)
                result["_calls"] = 1
                return result
            except (requests.RequestException, ValueError, KeyError):
                result = self._request(prompt, think=False)
                result["_calls"] = 2
                return result
        result = self._request(prompt, think=False)
        result["_calls"] = 1
        return result

    def _request(self, prompt: str, *, think: bool) -> dict:
        response = requests.post(f"{self.url}/api/chat", json={
            "model": self.model, "stream": False, "think": think,
            "format": {"type": "object", "properties": {"sql": {"type": "string"}, "plan": {"type": "string"}}, "required": ["sql", "plan"]},
            "messages": [{"role": "system", "content": "You generate one read-only SQLite query. Return JSON with plan and sql. No markdown."}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_predict": 512 if think else 2048},
        }, timeout=90 if think else 120)
        response.raise_for_status()
        return json.loads(response.json()["message"]["content"])


class AgentState(TypedDict, total=False):
    question: str
    evidence: str
    seed_sql: str
    db_path: str
    schema_text: str
    sql: str
    plan: str
    columns: list[str]
    rows: list[list]
    error: str
    error_type: str
    attempts: int
    model_calls: int
    status: str
    trace: list[dict]
    answer: str


REPAIR_HINTS = {
    "syntax_error": "Fix SQLite syntax and return a single SELECT query.",
    "missing_column": "Check the exact column spelling and aliases against schema.",
    "join_error": "Check table names and foreign-key join paths against schema.",
    "empty_result": "Reconsider filters and join keys; preserve the user's meaning. Empty data may be correct.",
    "timeout": "Simplify joins and filtering to reduce query cost without changing the requested answer.",
}


class QueryAgent:
    def __init__(self, model=None, policy: Policy | None = None, max_repairs: int = 2):
        self.model = model or OllamaModel()
        self.policy = policy or Policy()
        self.max_repairs = min(max_repairs, self.policy.max_queries - 1)
        self.repair_think = os.getenv("QUERYGUARD_REPAIR_THINK", "1").lower() not in {"0", "false", "no"}
        graph = StateGraph(AgentState)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("generate", self._generate)
        graph.add_node("run", self._run)
        graph.add_node("repair", self._repair)
        graph.add_node("verify", self._verify)
        graph.set_entry_point("retrieve")
        graph.add_edge("retrieve", "generate")
        graph.add_edge("generate", "run")
        graph.add_conditional_edges("run", self._route, {"repair": "repair", "verify": "verify"})
        graph.add_edge("repair", "run")
        graph.add_edge("verify", END)
        self.graph = graph.compile()

    def _retrieve(self, state: AgentState) -> dict:
        return {"schema_text": retrieve_schema(state["question"], state["db_path"]), "trace": [], "attempts": 0, "model_calls": 0}

    def _generate(self, state: AgentState) -> dict:
        if state.get("seed_sql"):
            return {"sql": state["seed_sql"], "plan": "Paired baseline SQL", "model_calls": 1}
        prompt = f"Question: {state['question']}\nEvidence: {state.get('evidence', '')}\nSQLite schema:\n{state['schema_text']}\nReturn one SQL query. Never expose personal data."
        output = self.model.generate(prompt, think=False)
        return {"sql": output["sql"], "plan": output.get("plan", ""), "model_calls": 1}

    def _run(self, state: AgentState) -> dict:
        started = time.monotonic()
        sql = state["sql"]
        event = {"step": "execute", "sql": sql, "attempt": state["attempts"] + 1}
        try:
            safe_sql = validate_sql(sql, schema(state["db_path"]), self.policy)
            columns, rows, elapsed = execute(state["db_path"], safe_sql, self.policy)
            event.update({"status": "ok", "rows": len(rows), "latency_ms": round(elapsed * 1000, 2)})
            if not rows:
                event["status"] = "empty_result"
                return {"columns": columns, "rows": rows, "error": "empty result", "error_type": "empty_result", "attempts": state["attempts"] + 1, "trace": state["trace"] + [event]}
            return {"columns": columns, "rows": rows, "error": "", "error_type": "", "status": "success", "attempts": state["attempts"] + 1, "trace": state["trace"] + [event]}
        except (SqlSyntaxError, UnknownTableError) as exc:
            kind = "syntax_error" if isinstance(exc, SqlSyntaxError) else "join_error"
            event.update({"status": kind, "error": str(exc)})
            return {"status": "error", "error": str(exc), "error_type": kind, "attempts": state["attempts"] + 1, "trace": state["trace"] + [event]}
        except PolicyError as exc:
            event.update({"status": "blocked", "error": str(exc)})
            return {"status": "blocked", "error": str(exc), "error_type": "policy", "attempts": state["attempts"] + 1, "trace": state["trace"] + [event]}
        except Exception as exc:
            kind = classify_error(exc)
            event.update({"status": kind, "error": str(exc), "latency_ms": round((time.monotonic() - started) * 1000, 2)})
            return {"status": "error", "error": str(exc), "error_type": kind, "attempts": state["attempts"] + 1, "trace": state["trace"] + [event]}

    def _route(self, state: AgentState) -> str:
        if state.get("error_type") not in ("", "policy", None) and state["attempts"] <= self.max_repairs:
            return "repair"
        return "verify"

    def _repair(self, state: AgentState) -> dict:
        hint = REPAIR_HINTS[state["error_type"]]
        prompt = f"Question: {state['question']}\nEvidence: {state.get('evidence', '')}\nSchema:\n{state['schema_text']}\nPrevious SQL: {state['sql']}\nError class: {state['error_type']}\n{hint}\nDatabase feedback: {state['error']}"
        output = self.model.generate(prompt, think=self.repair_think)
        return {"sql": output["sql"], "plan": output.get("plan", ""), "model_calls": state["model_calls"] + output.get("_calls", 1),
                "trace": state["trace"] + [{"step": "repair", "reason": state["error_type"], "hint": hint}]}

    def _verify(self, state: AgentState) -> dict:
        if state.get("status") == "success":
            preview = state["rows"][:3]
            answer = f"查询返回 {len(state['rows'])} 行。字段：{', '.join(state['columns'])}。样例：{preview}。请结合 SQL 和完整表格核对业务结论。"
            return {"answer": answer}
        if state.get("error_type") == "empty_result":
            return {"status": "empty", "answer": "查询成功但无匹配记录；请检查筛选条件。"}
        return {"answer": f"查询未完成：{state.get('error', 'unknown error')}"}

    def ask(self, question: str, db_path: str | Path, evidence: str = "", seed_sql: str = "") -> AgentState:
        return self.graph.invoke({"question": question, "db_path": str(db_path), "evidence": evidence, "seed_sql": seed_sql})
