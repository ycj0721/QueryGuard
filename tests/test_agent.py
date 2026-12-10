from queryguard.agent import QueryAgent
from queryguard.demo import create_demo
from queryguard.core import Policy


class FakeModel:
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.think_values = []

    def generate(self, prompt, *, think=False):
        self.think_values.append(think)
        return {"plan": "test", "sql": next(self.outputs)}


def test_repair_loop(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT bogus FROM orders", "SELECT COUNT(*) AS n FROM orders"])
    result = QueryAgent(model=model).ask("How many orders?", db)
    assert result["status"] == "success"
    assert result["rows"] == [[5]]
    assert result["model_calls"] == 2
    assert model.think_values == [False, True]
    assert result["verification"] == {"execution_valid": True, "complete_result": True, "semantic_verified": False}


def test_policy_block_does_not_repair(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT phone FROM customers"])
    result = QueryAgent(model=model).ask("List phone numbers", db)
    assert result["status"] == "blocked"
    assert result["model_calls"] == 1


def test_paired_sql_reuses_initial_generation(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders"])
    result = QueryAgent(model=model).ask("How many orders?", db, seed_sql="SELECT bogus FROM orders")
    assert result["status"] == "success"
    assert result["rows"] == [[5]]
    assert result["model_calls"] == 2
    assert model.think_values == [True]


def test_repair_counts_model_fallback(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")

    class FallbackModel:
        def generate(self, prompt, *, think=False):
            return {"plan": "fixed", "sql": "SELECT COUNT(*) FROM orders", "_calls": 2}

    result = QueryAgent(model=FallbackModel()).ask("How many orders?", db, seed_sql="SELECT bogus FROM orders")
    assert result["status"] == "success"
    assert result["model_calls"] == 3


def test_cpu_repair_mode_can_disable_thinking(tmp_path, monkeypatch):
    monkeypatch.setenv("QUERYGUARD_REPAIR_THINK", "0")
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders"])
    result = QueryAgent(model=model).ask("How many orders?", db, seed_sql="SELECT bogus FROM orders")
    assert result["status"] == "success"
    assert model.think_values == [False]


def test_repair_stops_after_two_attempts(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT bogus FROM orders"] * 3)
    result = QueryAgent(model=model).ask("How many orders?", db)
    assert result["status"] == "error"
    assert result["attempts"] == 3
    assert result["model_calls"] == 3


def test_unknown_table_is_repairable(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders"])
    result = QueryAgent(model=model).ask("How many orders?", db, seed_sql="SELECT * FROM hallucinated_table")
    assert result["status"] == "success"
    assert result["rows"] == [[5]]
    assert result["trace"][0]["status"] == "join_error"


def test_syntax_error_is_repairable(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders"])
    result = QueryAgent(model=model).ask("How many orders?", db, seed_sql="SELECT FROM orders")
    assert result["status"] == "success"
    assert result["rows"] == [[5]]
    assert result["trace"][0]["status"] == "syntax_error"


def test_truncated_rows_are_not_presented_as_complete(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT id FROM orders ORDER BY id"])
    result = QueryAgent(model=model, policy=Policy(max_rows=2)).ask("List order IDs", db)
    assert result["truncated"] is True
    assert result["rows"] == [[1], [2]]
    assert result["verification"]["complete_result"] is False
    assert "并非完整结果" in result["answer"]


def test_independent_review_flags_conflicting_results(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders", "SELECT COUNT(*) FROM orders WHERE status = 'paid'"])
    result = QueryAgent(model=model, semantic_review=True).ask("How many orders?", db)
    assert result["rows"] == [[5]]
    assert result["verification"]["consistent"] is False
    assert result["verification"]["semantic_verified"] is False
    assert result["model_calls"] == 2
    assert result["trace"][-1]["status"] == "conflict"


def test_review_rejects_unsafe_alternative(tmp_path):
    db = create_demo(tmp_path / "demo.sqlite")
    model = FakeModel(["SELECT COUNT(*) FROM orders", "DELETE FROM orders"])
    result = QueryAgent(model=model, semantic_review=True).ask("How many orders?", db)
    assert result["status"] == "success"
    assert result["verification"]["consistency_checked"] is False
    assert result["verification"]["semantic_verified"] is False
