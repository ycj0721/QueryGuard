"""FastAPI entrypoint."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .agent import QueryAgent

app = FastAPI(title="QueryGuard", version="0.1.0")


class Question(BaseModel):
    question: str
    semantic_review: bool = False


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/query")
def query(payload: Question) -> dict:
    db_path = Path(os.getenv("QUERYGUARD_DB", "data/demo.sqlite"))
    if not db_path.is_file():
        raise HTTPException(503, "Demo database unavailable; run queryguard-demo first")
    if not payload.question.strip():
        raise HTTPException(400, "Question cannot be empty")
    try:
        result = QueryAgent(semantic_review=payload.semantic_review).ask(payload.question, db_path)
        return {k: result.get(k) for k in ("status", "answer", "plan", "sql", "columns", "rows", "truncated", "verification", "trace", "model_calls")}
    except Exception as exc:
        raise HTTPException(503, f"Local model or database unavailable: {exc}") from exc
