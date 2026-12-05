"""
R10-1 - Workflow save-path round-trip regression tests (tests-only; no prod changes).

Target: `NodeScene._serializable_params()` (src/ui/canvas/scene.py:501-510) and its
interaction with `to_workflow_model()` (scene.py:512-525), the JSON encoding used by
the main save path (`MainWindow.save_workflow`: window.py:1753-1754
`workflow_model.model_dump_json(indent=4)`), and the load path
(`WorkflowModel.model_validate_json`, window.py:1805).

Contract verified from the codebase before authoring:
- `NodeInstanceModel.parameters: Dict[str, Any]` is a Pydantic field, so UUIDs are a
  supported model-level value; Pydantic serializes them as strings in JSON mode.
- The subgraph-sync code (window.py:1982-1987) explicitly treats the silent drop of
  UUID-bearing parameters by `_serializable_params()` as a pitfall and works around it
  with `model_dump(mode='json')` - proving UUIDs are an expected value shape in real
  workflows (`GroupNode.__workflow__` produced by `model_dump()` yields UUID objects).
- A bare custom object has NO sanctioned JSON representation anywhere in the codebase
  (no conversion path exists), so dropping it is the documented out-of-contract boundary.

Green tests pin the documented contract. The two `test_*_uuid_*` tests expose the
confirmed data-loss path and are EXPECTED TO FAIL with production unchanged; their
failures are the recorded regression evidence (see REMEDIATION_PLAN section 9.15).
"""
import json
import pytest
from uuid import uuid4

from src.utils.qt_compat import QtCore
from src.ui.canvas.scene import NodeScene
from src.nodes.base import BaseNode
from src.core.registry import NodeRegistry
from src.core.models import WorkflowModel, NodeInstanceModel

QPointF = QtCore.QPointF


# ---------------------------------------------------------------------------
# Minimal registered test node (same headless pattern as test_plug_events /
# test_reactive_propagation)
# ---------------------------------------------------------------------------

class SavePathTestNode(BaseNode):
    name = "SavePathTestNode"

    def __init__(self):
        super().__init__()
        self.add_input("text", "string", widget_type="text", default="")
        self.add_output("out", "string")

    async def execute(self, inputs):
        return {"out": inputs.get("text", ""), "exec_out": True}


@pytest.fixture(autouse=True)
def _register_test_node():
    NodeRegistry._classes["SavePathTestNode"] = SavePathTestNode
    yield
    NodeRegistry._classes.pop("SavePathTestNode", None)


@pytest.fixture
def scene(qtbot):
    return NodeScene()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uuid_bearing_workflow_dict():
    """A realistic `GroupNode.__workflow__` produced by `model_dump()` default
    (python) mode: `instance_id` is a UUID object, exactly the shape the
    subgraph-sync comment (window.py:1982-1985) says push_history() yields."""
    inner = WorkflowModel(
        nodes=[NodeInstanceModel(
            instance_id=uuid4(),
            node_id="SavePathTestNode",
            position=(0, 0),
            parameters={},
        )],
        connections=[],
    )
    return inner.model_dump()


class _Unrepresentable:
    """A bare custom object with no JSON representation and no conversion path."""


# 1. Green - JSON-native values survive the save-path sanitizer -----------------

def test_serializable_params_keeps_json_native_values():
    params = {
        "s": "text",
        "i": 3,
        "f": 1.5,
        "b": True,
        "n": None,
        "l": [1, 2, "three"],
        "d": {"k": "v", "nested": [True, 0]},
        "u_as_str": "uuid-string-value",
    }
    assert NodeScene._serializable_params(params) == params


# 2. Green - documented boundary: bare custom objects are dropped -----------------

def test_serializable_params_drops_custom_object_out_of_contract():
    params = {"kept": 1, "obj": _Unrepresentable()}
    result = NodeScene._serializable_params(params)
    assert result == {"kept": 1}
    assert "obj" not in result


# 3. Green - subgraph-sync conversion path (window.py:1987) preserves UUIDs ------

def test_subgraph_sync_mode_json_conversion_preserves_uuid_values():
    workflow_dict = _uuid_bearing_workflow_dict()
    # Exactly the conversion the subgraph callback uses:
    converted = WorkflowModel.model_validate(workflow_dict).model_dump(mode='json')
    payload = json.dumps(converted)          # must not raise
    assert payload
    assert isinstance(converted["nodes"][0]["instance_id"], str)
    # ...and once converted, the save-path sanitizer keeps it:
    sane = NodeScene._serializable_params({"__workflow__": converted})
    assert "__workflow__" in sane


# 4. Green - main save path round-trips JSON-native parameters -------------------

def test_main_save_path_roundtrip_preserves_json_native_parameters(scene, qtbot):
    widget = scene.add_node_by_name("SavePathTestNode", QPointF(0, 0))
    widget.node_definition.parameters["text"] = "hello"

    model = scene.to_workflow_model()
    raw_json = model.model_dump_json(indent=4)      # window.py:1754
    roundtrip = WorkflowModel.model_validate_json(raw_json)  # window.py:1805

    assert roundtrip.nodes[0].node_id == "SavePathTestNode"
    assert roundtrip.nodes[0].parameters["text"] == "hello"


# 5. Green - UUID stored as its JSON-safe string form survives -------------------

def test_serializable_params_keeps_uuid_when_stored_as_string():
    uid = str(uuid4())
    params = {"node_ref": uid}
    result = NodeScene._serializable_params(params)
    assert result == params


# 6. RED - UUID-bearing GroupNode __workflow__ dropped at model construction -----

def test_to_workflow_model_preserves_uuid_bearing_group_workflow(scene, qtbot):
    widget = scene.add_node_by_name("SavePathTestNode", QPointF(0, 0))
    workflow_dict = _uuid_bearing_workflow_dict()
    widget.node_definition.parameters["__workflow__"] = workflow_dict

    # Precondition: the value is present before save serialization runs.
    assert widget.node_definition.parameters["__workflow__"] is workflow_dict

    model = scene.to_workflow_model()
    # Contract: parameters present at save time must survive model construction.
    # CURRENT BEHAVIOR: _serializable_params() silently drops the key -> FAILS.
    assert "__workflow__" in model.nodes[0].parameters


# 7. RED - ...and the JSON save/load round-trip loses it entirely -----------------

def test_main_save_path_json_roundtrip_keeps_uuid_bearing_workflow(scene, qtbot):
    widget = scene.add_node_by_name("SavePathTestNode", QPointF(0, 0))
    widget.node_definition.parameters["__workflow__"] = _uuid_bearing_workflow_dict()

    model = scene.to_workflow_model()
    raw_json = model.model_dump_json(indent=4)
    roundtrip = WorkflowModel.model_validate_json(raw_json)

    wf = roundtrip.nodes[0].parameters.get("__workflow__")
    # Contract: the sub-workflow survives the save/load round trip with its
    # instance_id serialized as a JSON-safe string (mode='json' semantics).
    # CURRENT BEHAVIOR: __workflow__ was dropped -> PASSES over empty -> FAILS.
    assert wf is not None
    assert isinstance(wf["nodes"][0]["instance_id"], str)