from queryguard.agent import QueryAgent
from queryguard.demo import create_demo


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
