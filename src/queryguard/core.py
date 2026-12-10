"""Read-only database sandbox, policy gateway, and schema selection."""
from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import sqlglot
from sqlglot import exp


class PolicyError(ValueError):
    pass


class SqlSyntaxError(ValueError):
    pass


class UnknownTableError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    sensitive_columns: tuple[str, ...] = ("phone", "email", "id_card", "identity_number")
    detail_tables: tuple[str, ...] = ("customers",)
    identifying_columns: tuple[str, ...] = ("id", "name", "customer_id")
    max_rows: int = 100
    timeout_seconds: float = 3.0
    max_queries: int = 3
    allow_detail: bool = False


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list]
    elapsed_seconds: float
    truncated: bool


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def schema(db_path: str | Path) -> dict[str, list[str]]:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {table: [r[1] for r in conn.execute(f"PRAGMA table_info({quote_identifier(table)})")] for table in tables}


def retrieve_schema(question: str, db_path: str | Path, limit: int = 8) -> str:
    catalog = schema(db_path)
    terms = set(re.findall(r"[\w]+", question.lower()))
    ranked = sorted(catalog.items(), key=lambda item: sum(2 for t in terms if t in item[0].lower()) + sum(1 for col in item[1] for t in terms if t in col.lower()), reverse=True)
    # Small databases fit entirely. Larger ones receive ranked tables plus FK neighbors.
    selected = dict(ranked[:limit])
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        lines = []
        for table, cols in selected.items():
            keys = conn.execute(f"PRAGMA foreign_key_list({quote_identifier(table)})").fetchall()
            links = [f"{k[3]} -> {k[2]}.{k[4]}" for k in keys]
            lines.append(f"{table}({', '.join(cols)})" + (f"; FK: {', '.join(links)}" if links else ""))
    return "\n".join(lines)


def validate_sql(sql: str, catalog: dict[str, list[str]], policy: Policy) -> str:
    try:
        parsed = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.ParseError as exc:
        raise SqlSyntaxError(f"invalid SQL syntax: {exc}") from exc
    if len(parsed) != 1 or parsed[0] is None:
        raise PolicyError("exactly one SQL statement is required")
    tree = parsed[0]
    if not isinstance(tree, exp.Query):
        raise PolicyError("only SELECT or WITH queries are allowed")
    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Pragma, exp.Attach, exp.Detach)
    if any(isinstance(node, forbidden) for node in tree.walk()):
        raise PolicyError("mutating or administrative SQL is forbidden")
    if any(isinstance(node, exp.Anonymous) and node.name.lower() in {"load_extension", "readfile", "writefile"} for node in tree.walk()):
        raise PolicyError("unsafe function is forbidden")
    tables = {t.name.lower() for t in tree.find_all(exp.Table)}
    aliases = {t.alias_or_name.lower(): t.name.lower() for t in tree.find_all(exp.Table)}
    ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    if not tables - ctes <= {t.lower() for t in catalog}:
        raise UnknownTableError("query references an unknown table in this database")
    sensitive = {c.lower() for c in policy.sensitive_columns}
    projected_star = any(isinstance(proj, exp.Star) or (isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)) for query in tree.find_all(exp.Select) for proj in query.expressions)
    if projected_star and any(sensitive & {c.lower() for c in cols} for table, cols in catalog.items() if table.lower() in tables):
        raise PolicyError("SELECT * may expose sensitive columns")
    for column in tree.find_all(exp.Column):
        direct_count = isinstance(column.parent, exp.Count) or (isinstance(column.parent, exp.Distinct) and isinstance(column.parent.parent, exp.Count))
        if column.name.lower() in sensitive:
            if not direct_count:
                raise PolicyError(f"direct access to sensitive column {column.name} is forbidden")
        if not policy.allow_detail and column.name.lower() in {c.lower() for c in policy.identifying_columns}:
            source = aliases.get(column.table.lower()) if column.table else None
            if (source in {t.lower() for t in policy.detail_tables} or (source is None and tables & {t.lower() for t in policy.detail_tables})) and not direct_count:
                raise PolicyError(f"customer identifier {column.name} requires human approval")
    if not policy.allow_detail and tables & {t.lower() for t in policy.detail_tables}:
        if projected_star:
            raise PolicyError("SELECT * on detail data requires approval")
        if not any(isinstance(node, exp.AggFunc) for node in tree.walk()):
            raise PolicyError("detail rows require human approval")
    return tree.sql(dialect="sqlite")


def execute(db_path: str | Path, sql: str, policy: Policy) -> QueryResult:
    started = time.monotonic()
    uri = Path(db_path).resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.set_progress_handler(lambda: 1 if time.monotonic() - started > policy.timeout_seconds else 0, 1000)
        cursor = conn.execute(sql)
        fetched = [list(row) for row in cursor.fetchmany(policy.max_rows + 1)]
        truncated = len(fetched) > policy.max_rows
        return QueryResult([d[0] for d in cursor.description or []], fetched[:policy.max_rows], time.monotonic() - started, truncated)
    finally:
        conn.close()


def classify_error(error: Exception | str, rows: list[list] | None = None) -> str:
    message = str(error).lower()
    if rows == [] and not message:
        return "empty_result"
    if "interrupted" in message or "timeout" in message:
        return "timeout"
    if "no such column" in message or "ambiguous column" in message:
        return "missing_column"
    if "no such table" in message or "join" in message:
        return "join_error"
    return "syntax_error"
