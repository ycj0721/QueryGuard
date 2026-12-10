import json

import pytest

from queryguard.evaluate import ensure_manifest


def test_manifest_allows_matching_resume_and_rejects_changed_settings(tmp_path):
    output = tmp_path / "run.json"
    settings = {"model": "qwen3:4b", "questions_sha256": "abc"}
    ensure_manifest(output, settings)
    ensure_manifest(output, settings)
    assert json.loads(output.with_suffix(".meta.json").read_text()) == settings
    with pytest.raises(ValueError, match="configuration changed"):
        ensure_manifest(output, {**settings, "questions_sha256": "new"})


def test_manifest_rejects_legacy_checkpoint(tmp_path):
    output = tmp_path / "run.json"
    output.with_suffix(".baseline.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="no manifest"):
        ensure_manifest(output, {"model": "qwen3:4b"})
