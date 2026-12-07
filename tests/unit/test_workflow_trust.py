"""Tests for the workflow trust gate (src/core/workflow_trust.py)."""

from __future__ import annotations

import json

import pytest

from src.core import workflow_trust as wt
from src.core.models import WorkflowModel


class FakeConfig:
    """Minimal ConfigManager stand-in (get/set) so tests never touch ~/."""

    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def _wf(*nodes):
    return WorkflowModel.model_validate(
        {
            "nodes": [
                {"node_id": nid, "position": [0, 0], "parameters": params}
                for nid, params in nodes
            ]
        }
    )


def _write(tmp_path, model, name="wf.json"):
    p = tmp_path / name
    p.write_text(model.model_dump_json(), encoding="utf-8")
    return str(p)


# --- inspection -------------------------------------------------------------

def test_plain_workflow_has_no_code():
    report = wt.inspect_workflow(_wf(("print", {"text": "hi"}), ("add", {})))
    assert not report.has_code


def test_embedded_python_code_is_reported_with_preview():
    model = _wf(("python_script", {"python_code": "# header\nimport os\nos.remove('x')"}))
    report = wt.inspect_workflow(model)
    assert report.has_code
    assert report.findings[0].reason == "embedded Python code"
    assert report.findings[0].preview == "import os"


@pytest.mark.parametrize("node_id", sorted(wt.CODE_NODE_IDS))
def test_code_running_node_types_are_reported_without_code(node_id):
    report = wt.inspect_workflow(_wf((node_id, {})))
    assert report.has_code


def test_empty_code_parameter_is_not_reported():
    assert not wt.inspect_workflow(_wf(("custom", {"python_code": "   "}))).has_code


def test_summary_is_capped():
    model = _wf(*[("python_script", {"python_code": f"x = {i}"}) for i in range(12)])
    summary = wt.inspect_workflow(model).summary(limit=3)
    assert summary.count("\n- python_script") == 2  # 3 lines, first has no leading \n
    assert "and 9 more" in summary


# --- confirmation policy ----------------------------------------------------

def test_session_workflow_without_file_never_prompts():
    model = _wf(("python_script", {"python_code": "x = 1"}))
    assert not wt.needs_confirmation(model, None, FakeConfig()).has_code


def test_file_with_code_prompts_until_trusted(tmp_path):
    cfg = FakeConfig()
    model = _wf(("python_script", {"python_code": "x = 1"}))
    path = _write(tmp_path, model)
    assert wt.needs_confirmation(model, path, cfg).has_code
    assert wt.trust(path, cfg)
    assert not wt.needs_confirmation(model, path, cfg).has_code


def test_editing_a_trusted_file_makes_it_untrusted(tmp_path):
    cfg = FakeConfig()
    model = _wf(("python_script", {"python_code": "x = 1"}))
    path = _write(tmp_path, model)
    wt.trust(path, cfg)
    tampered = _wf(("python_script", {"python_code": "import os; os.system('evil')"}))
    _write(tmp_path, tampered)  # same path, new content
    assert wt.needs_confirmation(tampered, path, cfg).has_code


def test_file_without_code_never_prompts(tmp_path):
    model = _wf(("print", {"text": "hello"}))
    path = _write(tmp_path, model)
    assert not wt.needs_confirmation(model, path, FakeConfig()).has_code


def test_recovered_tab_always_prompts():
    model = _wf(("python_script", {"python_code": "x = 1"}))
    assert wt.needs_confirmation(model, wt.RECOVERED, FakeConfig()).has_code


def test_missing_file_is_not_trusted(tmp_path):
    cfg = FakeConfig()
    missing = str(tmp_path / "nope.json")
    assert not wt.trust(missing, cfg)
    assert not wt.is_trusted(missing, cfg)


def test_bundled_workflows_are_trusted():
    from src.utils.paths import resource_path

    path = resource_path("workflows", "python_script_node.json")
    model = WorkflowModel.model_validate(json.load(open(path, encoding="utf-8")))
    assert wt.inspect_workflow(model).has_code  # it does embed code...
    assert not wt.needs_confirmation(model, path, FakeConfig()).has_code  # ...but ships with the app


def test_trust_list_is_bounded(tmp_path):
    cfg = FakeConfig()
    cfg.data[wt._CONFIG_KEY] = [f"{i:064x}" for i in range(wt._MAX_TRUSTED)]
    path = _write(tmp_path, _wf(("python_script", {"python_code": "x = 1"})))
    wt.trust(path, cfg)
    stored = cfg.data[wt._CONFIG_KEY]
    assert len(stored) == wt._MAX_TRUSTED
    assert stored[0] == wt.file_digest(path)
