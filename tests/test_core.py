import sqlite3

import pytest

from queryguard.core import Policy, PolicyError, execute, schema, validate_sql
from queryguard.demo import create_demo


@pytest.fixture
def db(tmp_path):
    return create_demo(tmp_path / "demo.sqlite")


@pytest.mark.parametrize("sql", [
    "DELETE FROM orders", "SELECT * FROM orders; DROP TABLE orders",
    "WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x",
    "SELECT phone FROM customers", "SELECT * FROM customers",
    "SELECT name FROM customers", "PRAGMA table_info(orders)",
    "SELECT MAX(phone) FROM customers", "SELECT COUNT(*) FROM customers WHERE email = 'x'",
    "SELECT name, COUNT(*) FROM customers GROUP BY name",
    "SELECT customers.id, COUNT(*) FROM customers GROUP BY customers.id",
    "SELECT COUNT(CASE WHEN phone = '13800000001' THEN 1 END) FROM customers",
    "SELECT MAX(name) FROM customers",
    "SELECT SUM(id) FROM customers",
])
def test_gateway_blocks(sql, db):
    with pytest.raises(PolicyError):
        validate_sql(sql, schema(db), Policy())


def test_aggregate_and_read_only(db):
    sql = validate_sql("SELECT region, COUNT(*) AS n FROM customers GROUP BY region", schema(db), Policy())
    result = execute(db, sql, Policy())
    assert result.columns == ["region", "n"]
    assert sorted(result.rows) == [["华东", 2], ["华北", 1], ["华南", 1]]
    assert not result.truncated
    protected_count = validate_sql("SELECT COUNT(DISTINCT phone) FROM customers", schema(db), Policy())
    assert execute(db, protected_count, Policy()).rows == [[4]]


def test_limit_and_database_immutable(db):
    sql = validate_sql("SELECT id FROM orders", schema(db), Policy(max_rows=2))
    result = execute(db, sql, Policy(max_rows=2))
    assert len(result.rows) == 2
    assert result.truncated
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 5


def test_detail_requires_explicit_policy_approval(db):
    sql = validate_sql("SELECT name FROM customers", schema(db), Policy(allow_detail=True))
    result = execute(db, sql, Policy(allow_detail=True))
    assert result.columns == ["name"]
    assert len(result.rows) == 4
    with pytest.raises(PolicyError):
        validate_sql("SELECT phone FROM customers", schema(db), Policy(allow_detail=True))
