"""Emitter-dispatch regression tests for the workflow-to-Python exporter.

R8 Option A (test/documentation-only; see REMEDIATION_PLAN.md section 9.11 and
9.10 and REMEDIATION_LOG.md Session 15). These tests pin the *current* contract
of ``src/core/workflow_to_python.py`` for behaviour that the F-10 golden suite in
``test_workflow_to_python.py`` did not cover:

* exec/flow-mode generation (``_generate_flow_based`` / ``_follow_exec_chain``);
* the control-flow emitters ``_emit_if``, ``_emit_for_each``, ``_emit_while``,
  ``_emit_loop_body``;
* bypass handling in ``_emit_node``;
* the ``# Unsupported node`` and ``# ERROR generating code`` fallbacks;
* inline ``python_script`` emission.

Test-only. No production module is modified, and the expected strings below were
captured from the unmodified converter at the pinned baseline
(HEAD a34d07a488826c5a80833f97a5d7d34aa7ebe9dd). They must never be edited merely
to make a test pass; a genuine behavioural change requires a separate, approved
change to the exporter.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest

from src.core.models import WorkflowModel, NodeInstanceModel, ConnectionModel
from src.core.workflow_to_python import convert_workflow_to_python


REPO_ROOT = Path(__file__).resolve().parents[2]


# ── helpers ────────────────────────────────────────────────────────────────

def _wf(nodes, connections):
    return WorkflowModel(nodes=nodes, connections=connections)


def _node(instance_id, node_id, parameters=None, bypassed=False, position=(0, 0)):
    return NodeInstanceModel(
        instance_id=instance_id,
        node_id=node_id,
        position=position,
        parameters=parameters or {},
        bypassed=bypassed,
    )


def _exec(from_node, from_port, to_node, to_port="exec_in"):
    return ConnectionModel(
        from_node=from_node, from_port=from_port, to_node=to_node, to_port=to_port, is_exec=True
    )


def _data(from_node, from_port, to_node, to_port):
    return ConnectionModel(
        from_node=from_node, from_port=from_port, to_node=to_node, to_port=to_port
    )


# ── byte-for-byte golden fixtures ───────────────────────────────────────────
# Captured from the unmodified converter at HEAD a34d07a4. The generated code
# uses "\n" separators; Python normalises source line endings in literals, so
# these compare byte-for-byte regardless of the test file's own newline style.

GOLDEN_EXEC_CHAIN = '''"""
Auto-generated Python script from Vibrante-Node workflow.
"""

variable_node_0 = int(7)
print(variable_node_0)
console_print_0 = variable_node_0
print(None)
console_print_1 = None
'''

GOLDEN_FOREACH_WORKFLOW = '''"""
Auto-generated Python script from Vibrante-Node workflow.
"""

variables = {}

variable_node_0 = str('VIBRANTE')
for for_each_1_current_index, for_each_0_current_item in enumerate(variable_node_0 or []):
    if compare_0: continue
    compare_0 = (for_each_0_current_item == 'B')
    variable_node_1 = str('')
    string_concat_0_combined = str(set_variable_0_value_out) + str(variable_node_1) + str(for_each_0_current_item)
    variables['word'] = string_concat_0_combined
print(string_concat_0_combined)
console_print_0 = string_concat_0_combined
'''


# ── golden tests ───────────────────────────────────────────────────────────

def test_exec_mode_chain_golden():
    """Exec-mode generation is byte-for-byte stable (flow mode, not data mode)."""
    a, b, c = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(a, "variable_node", {"type": "int", "value": 7}),
            _node(b, "console_print"),
            _node(c, "console_print"),
        ],
        [
            _data(a, "out", b, "data"),
            _exec(b, "exec_out", c),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert code == GOLDEN_EXEC_CHAIN
    compile(code, "<generated-exec-chain>", "exec")


def test_bundled_for_each_workflow_golden():
    """The bundled workflows/for_each.json exports byte-for-byte stably.

    Locks the exporter output for a real, repository-shipped workflow that uses
    the ``For Each`` built-in (``_emit_for_each``).
    """
    path = REPO_ROOT / "workflows" / "for_each.json"
    if not path.exists():
        pytest.skip("bundled workflows/for_each.json is not present")
    wf = WorkflowModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    code = convert_workflow_to_python(wf)
    assert code == GOLDEN_FOREACH_WORKFLOW
    compile(code, "<generated-for-each>", "exec")


# ── exec / flow mode ───────────────────────────────────────────────────────

def test_exec_mode_follows_exec_chain_and_resolves_data_deps():
    """Data dependencies are emitted before their exec-driven consumer."""
    a, b, c = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(a, "variable_node", {"type": "int", "value": 7}),
            _node(b, "console_print"),
            _node(c, "console_print"),
        ],
        [_data(a, "out", b, "data"), _exec(b, "exec_out", c)],
    )
    code = convert_workflow_to_python(wf)
    lines = [ln for ln in code.splitlines() if ln.strip()]
    # header + 5 body statements, and the data-only dependency comes first.
    assert lines[3] == "variable_node_0 = int(7)"
    assert lines[4] == "print(variable_node_0)"
    assert "print(None)" in code  # node c has no data input
    compile(code, "<generated>", "exec")


# ── _emit_if ───────────────────────────────────────────────────────────────

def test_emit_if_both_branches():
    i, t, f = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(i, "if_condition", {"condition": True}),
            _node(t, "console_print", {"data": "yes"}),
            _node(f, "console_print", {"data": "no"}),
        ],
        [
            _exec(i, "exec_out", t),
            _exec(i, "exec_false", f),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "if_condition_0 = bool(True)" in code
    assert "if if_condition_0:" in code
    assert "    print('yes')" in code
    assert "else:" in code
    assert "    print('no')" in code
    compile(code, "<generated-if-both>", "exec")

    ns = {}
    exec(code, ns)
    assert ns["console_print_0"] == "yes"


def test_emit_if_true_branch_without_target_uses_pass():
    """An if-node with no ``exec_out`` target emits a ``pass`` true-branch."""
    i, f = uuid4(), uuid4()
    wf = _wf(
        [
            _node(i, "if_condition", {"condition": True}),
            _node(f, "console_print", {"data": "no"}),
        ],
        [_exec(i, "exec_false", f)],
    )
    code = convert_workflow_to_python(wf)
    assert "if if_condition_0:" in code
    assert "    pass" in code
    assert "else:" in code
    compile(code, "<generated-if-pass>", "exec")


# ── _emit_for_each ─────────────────────────────────────────────────────────

def test_emit_for_each_continue_guard_body_and_finished_tail():
    coll, fe, body, fin = uuid4(), uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(coll, "variable_node", {"type": "int", "value": 3}),
            _node(fe, "For Each", {"continue_condition": True, "break_condition": False}),
            _node(body, "console_print"),
            _node(fin, "console_print", {"data": "done"}),
        ],
        [
            _data(coll, "out", fe, "collection"),
            _exec(fe, "each_item", body),
            _exec(fe, "exec_on_finished", fin),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert (
        "for for_each_1_current_index, for_each_0_current_item "
        "in enumerate(variable_node_0 or []):" in code
    )
    assert "    if True: continue" in code          # continue_condition guard
    assert "    print(None)" in code                # each_item body
    assert "    console_print_0 = None" in code
    assert "print('done')" in code                  # exec_on_finished tail, indent 0
    assert "break" not in code                      # break_condition False -> no guard
    compile(code, "<generated-for-each>", "exec")


def test_emit_for_each_break_guard_when_enabled():
    fe, body, fin = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(fe, "For Each", {"continue_condition": False, "break_condition": True}),
            _node(body, "console_print"),
            _node(fin, "console_print", {"data": "done"}),
        ],
        [
            _exec(fe, "each_item", body),
            _exec(fe, "exec_on_finished", fin),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "    if True: break" in code             # break_condition guard
    assert "continue" not in code                   # continue_condition False -> no guard
    compile(code, "<generated-for-each-break>", "exec")


def test_emit_for_each_roundtrip_over_list():
    """A runnable for_each: the body sees each item; the last one is retained."""
    cl, fe, body = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(cl, "create_list", {"items": [10, 20, 30]}),
            _node(fe, "For Each", {"continue_condition": False, "break_condition": False}),
            _node(body, "console_print"),
        ],
        [
            _data(cl, "current_list", fe, "collection"),
            _exec(fe, "each_item", body),
            _data(fe, "current_item", body, "data"),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "enumerate(create_list_0_current_list or [])" in code
    ns = {}
    exec(code, ns)
    assert ns["console_print_0"] == 30


# ── _emit_while ────────────────────────────────────────────────────────────

def test_emit_while_counter_condition_body_and_finished_tail():
    w, body, fin = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(w, "While Loop", {"max_iterations": 5, "condition": True,
                                    "continue_condition": False, "break_condition": False}),
            _node(body, "console_print", {"data": "iter"}),
            _node(fin, "console_print", {"data": "end"}),
        ],
        [
            _exec(w, "each_iteration", body),
            _exec(w, "exec_on_finished", fin),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "while_loop_0_current_index = 0" in code
    assert "while while_loop_0_current_index < int(5):" in code
    assert "    if not True: break" in code
    assert "    print('iter')" in code
    assert "    while_loop_0_current_index += 1" in code
    assert "print('end')" in code
    compile(code, "<generated-while>", "exec")


def test_emit_while_continue_and_break_guards():
    w, body, fin = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(w, "While Loop", {"max_iterations": 5, "condition": True,
                                    "continue_condition": True, "break_condition": True}),
            _node(body, "console_print", {"data": "iter"}),
            _node(fin, "console_print", {"data": "end"}),
        ],
        [
            _exec(w, "each_iteration", body),
            _exec(w, "exec_on_finished", fin),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "        continue" in code
    assert "    if True: break" in code
    compile(code, "<generated-while-guards>", "exec")


def test_emit_while_roundtrip_counts_iterations():
    w, body = uuid4(), uuid4()
    wf = _wf(
        [
            _node(w, "While Loop", {"max_iterations": 3, "condition": True,
                                    "continue_condition": False, "break_condition": False}),
            _node(body, "console_print", {"data": "x"}),
        ],
        [_exec(w, "each_iteration", body)],
    )
    code = convert_workflow_to_python(wf)
    ns = {}
    exec(code, ns)
    assert ns["while_loop_0_current_index"] == 3
    assert ns["console_print_0"] == "x"


# ── _emit_loop_body ────────────────────────────────────────────────────────

def test_emit_loop_body_pulls_for_loop_data_dependency():
    fl, lb, body, fin = uuid4(), uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(fl, "for_loop", {"start": 0, "end": 3, "step": 1}),
            _node(lb, "loop_body", {"break_condition": False}),
            _node(body, "console_print"),
            _node(fin, "console_print", {"data": "fin"}),
        ],
        [
            _data(fl, "indices", lb, "indices"),
            _exec(lb, "exec_out", body),
            _exec(lb, "exec_on_finished", fin),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "for_loop_0_indices = list(range(int(0), int(3), int(1)))" in code
    assert "for loop_body_0_current_index in (for_loop_0_indices or []):" in code
    assert "    print(None)" in code
    assert "print('fin')" in code
    assert "break" not in code
    compile(code, "<generated-loop-body>", "exec")


def test_emit_loop_body_break_guard_when_enabled():
    fl, lb, body = uuid4(), uuid4(), uuid4()
    wf = _wf(
        [
            _node(fl, "for_loop", {"start": 0, "end": 3, "step": 1}),
            _node(lb, "loop_body", {"break_condition": True}),
            _node(body, "console_print"),
        ],
        [
            _data(fl, "indices", lb, "indices"),
            _exec(lb, "exec_out", body),
        ],
    )
    code = convert_workflow_to_python(wf)
    assert "    if True: break" in code
    compile(code, "<generated-loop-body-break>", "exec")


# ── bypass ─────────────────────────────────────────────────────────────────

def test_bypass_maps_first_input_to_used_outputs():
    """A bypassed node emits a comment and assigns its first input to outputs."""
    m, up = uuid4(), uuid4()
    wf = _wf(
        [
            _node(m, "message_node", {"msg": "hi"}, bypassed=True),
            _node(up, "string_uppercase"),
        ],
        [_data(m, "out", up, "text")],
    )
    code = convert_workflow_to_python(wf)
    assert "# Node message_node is bypassed" in code
    assert "message_node_0 = 'hi'" in code
    assert "string_uppercase_0 = str(message_node_0).upper()" in code
    compile(code, "<generated-bypass>", "exec")

    ns = {}
    exec(code, ns)
    assert ns["string_uppercase_0"] == "HI"


def test_bypassed_control_node_falls_back_to_plain_emission():
    """A bypassed control node is emitted via the bypass path, not as control flow."""
    i, body = uuid4(), uuid4()
    wf = _wf(
        [
            _node(i, "if_condition", {"condition": True}, bypassed=True),
            _node(body, "console_print", {"data": "x"}),
        ],
        [_exec(i, "exec_out", body)],
    )
    code = convert_workflow_to_python(wf)
    assert "# Node if_condition is bypassed" in code
    # Bypassed control node is not expanded into an ``if`` statement.
    assert "if if_condition_0:" not in code
    compile(code, "<generated-bypass-control>", "exec")


# ── fallbacks ──────────────────────────────────────────────────────────────

def test_unsupported_node_is_marked_not_silently_dropped():
    u = uuid4()
    wf = _wf([_node(u, "totally_unknown_node")], [])
    code = convert_workflow_to_python(wf)
    assert "# Unsupported node: totally_unknown_node" in code
    assert code.count("# Unsupported node") == 1
    compile(code, "<generated-unsupported>", "exec")


def test_emitter_exception_produces_error_comment():
    """If an emitter raises, ``_emit_node`` emits a ``# ERROR generating code`` comment.

    ``python_code`` is given a non-string value to make ``str.strip()`` raise
    inside ``_emit_python_script``; the exporter must degrade gracefully rather
    than propagate the exception.
    """
    ps = uuid4()
    wf = _wf([_node(ps, "python_script", {"python_code": []})], [])
    code = convert_workflow_to_python(wf)
    assert "# ERROR generating code for python_script:" in code
    compile(code, "<generated-error>", "exec")


# ── python_script emission ─────────────────────────────────────────────────

def test_python_script_emission_roundtrip():
    ps = uuid4()
    wf = _wf([_node(ps, "python_script", {"python_code": "result = 1 + 1"})], [])
    code = convert_workflow_to_python(wf)
    assert "# --- Inline Python Script ---" in code
    assert "inputs = {'data': None}" in code
    assert "params = {'python_code': 'result = 1 + 1'}" in code
    assert "result = 1 + 1" in code
    assert "python_script_0 = locals().get('result')" in code
    assert "# --- End Inline Script ---" in code
    compile(code, "<generated-python-script>", "exec")

    ns = {}
    exec(code, ns)
    assert ns["python_script_0"] == 2


def test_python_script_empty_body_marker():
    ps = uuid4()
    wf = _wf([_node(ps, "python_script", {"python_code": "   "})], [])
    code = convert_workflow_to_python(wf)
    assert "# (empty python_script node)" in code
    compile(code, "<generated-python-script-empty>", "exec")


# ── deliberately not covered (documented gap) ───────────────────────────────
# The prism_* emitters, the file/IO emitters (file_write, append_file,
# File Loader, list_directory, create_folder), delay_timer, example_random_float
# and the remaining arithmetic/string/list/dict type branches are not exercised
# here; they need either a filesystem/RNG fixture or a stubbed PrismCore. They
# remain part of the F-10 drift risk recorded in REMEDIATION_PLAN.md section 9.10.
