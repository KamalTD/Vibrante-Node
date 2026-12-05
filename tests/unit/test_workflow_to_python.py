"""F-10 golden round-trip tests for the workflow→Python exporter.

Scope (T4.4 / Phase 02, approved as test-only): pin the *current* exporter
contract for a small supported node set — export a workflow, execute the
generated standalone script, assert the computed results. No app behaviour is
changed here; this test is the evidence base for the documented F-10 drift risk
(any node without an emitter is silently dropped into a "# Unsupported node"
comment).
"""

from uuid import uuid4

from src.core.models import WorkflowModel, NodeInstanceModel, ConnectionModel
from src.core.workflow_to_python import convert_workflow_to_python


def _wf(nodes, connections):
    return WorkflowModel(nodes=nodes, connections=connections)


def test_export_add_integers_chain_roundtrip():
    """Export 2+3 through variable_node → add_integers; the generated script
    must compute 5 (emitter present, golden result)."""
    n1_id = uuid4()
    n2_id = uuid4()
    n3_id = uuid4()

    wf = _wf(
        [
            NodeInstanceModel(instance_id=n1_id, node_id="variable_node", position=(0, 0),
                              parameters={"type": "int", "value": 2}),
            NodeInstanceModel(instance_id=n2_id, node_id="variable_node", position=(100, 0),
                              parameters={"type": "int", "value": 3}),
            NodeInstanceModel(instance_id=n3_id, node_id="add_integers", position=(200, 0),
                              parameters={}),
        ],
        [
            ConnectionModel(from_node=n1_id, from_port="out", to_node=n3_id, to_port="a"),
            ConnectionModel(from_node=n2_id, from_port="out", to_node=n3_id, to_port="b"),
        ],
    )

    code = convert_workflow_to_python(wf)
    # The add_integers emitter must be present, not silently dropped.
    assert "add_integers" in code

    ns = {}
    exec(code, ns)  # standalone script (no src imports required for this chain)
    assert ns["add_integers_0"] == 5


def test_export_math_multiply_chain_roundtrip():
    """Export 3*4 through variable_node → math_multiply; golden result 12."""
    n1_id = uuid4()
    n2_id = uuid4()
    n3_id = uuid4()

    wf = _wf(
        [
            NodeInstanceModel(instance_id=n1_id, node_id="variable_node", position=(0, 0),
                              parameters={"type": "float", "value": 3.0}),
            NodeInstanceModel(instance_id=n2_id, node_id="variable_node", position=(100, 0),
                              parameters={"type": "float", "value": 4.0}),
            NodeInstanceModel(instance_id=n3_id, node_id="math_multiply", position=(200, 0),
                              parameters={}),
        ],
        [
            ConnectionModel(from_node=n1_id, from_port="out", to_node=n3_id, to_port="a"),
            ConnectionModel(from_node=n2_id, from_port="out", to_node=n3_id, to_port="b"),
        ],
    )

    code = convert_workflow_to_python(wf)
    assert "math_multiply" in code

    ns = {}
    exec(code, ns)
    assert ns["math_multiply_0"] == 12.0