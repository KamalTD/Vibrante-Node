"""R4 — NodeRegistry consolidation (class-registry compatibility API).

Verifies the legacy class-registry API on the core registry
(``register`` / ``get_node_class`` / ``list_nodes``), that ``ScriptLoader`` routes
through it, and that class-only ("hidden") registrations stay executable and
loadable from saved workflows while remaining invisible to node discovery
(node search popup / library panel enumerate ``list_node_ids`` / ``_definitions``).

Phase 2 removed the legacy ``src.nodes.base.NodeRegistry``; the core registry is
now the single source of truth.
"""

import asyncio
import json
from uuid import uuid4

import pytest

from src.core.engine import NetworkExecutor
from src.core.graph import GraphManager
from src.core.loader import ScriptLoader
from src.core.models import ConnectionModel, NodeDefinitionJSON, NodeInstanceModel, PortModel
from src.core.registry import NodeRegistry
from src.nodes.base import BaseNode
from src.nodes.builtins.group_node import GroupInNode, GroupNode, GroupOutNode


# ---------------------------------------------------------------------------
# Isolation: snapshot/restore registry state so these tests never leak classes
# or definitions into the rest of the suite (and vice versa).
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _restore_registry():
    classes = dict(NodeRegistry._classes)
    definitions = dict(NodeRegistry._definitions)
    sources = dict(NodeRegistry._source_paths)
    yield
    NodeRegistry._classes.clear()
    NodeRegistry._classes.update(classes)
    NodeRegistry._definitions.clear()
    NodeRegistry._definitions.update(definitions)
    NodeRegistry._source_paths.clear()
    NodeRegistry._source_paths.update(sources)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
class _RecordingSink:
    """Minimal sink matching the six EngineSink callbacks."""

    def __init__(self):
        self.events = []

    def on_node_started(self, node_id):
        self.events.append(("started", node_id))

    def on_node_finished(self, node_id, status):
        self.events.append(("finished", node_id, status))

    def on_node_error(self, node_id, error_message):
        self.events.append(("error", node_id, error_message))

    def on_node_output(self, node_id, output_data):
        self.events.append(("output", node_id))

    def on_node_log(self, node_id, message, level):
        self.events.append(("log", node_id, level))

    def on_execution_finished(self, success):
        self.events.append(("execution_finished", success))


class _CompatNode(BaseNode):
    """Class-only node (registered via the compat API, hidden from discovery)."""

    name = "compat_test_node"

    def __init__(self):
        super().__init__()
        self.add_input("x", "int", default=0)
        self.add_output("y", "int")

    async def execute(self, inputs):
        return {"y": (inputs.get("x") or 0) + 1}


def _write_json_node(directory, node_id, code):
    path = directory / f"{node_id}.json"
    path.write_text(json.dumps({
        "node_id": node_id,
        "name": node_id,
        "description": "compat test json node",
        "category": "Test",
        "use_exec": False,
        "inputs": [{"name": "n", "type": "int", "default": 0}],
        "outputs": [{"name": "n_plus", "type": "int"}],
        "python_code": code,
    }))
    return path


# ---------------------------------------------------------------------------
# 1. Compatibility registration + lookup methods
# ---------------------------------------------------------------------------
def test_compat_register_lookup_and_list():
    NodeRegistry.register(_CompatNode)

    assert _CompatNode.node_id == "compat_test_node"          # node_id assigned
    assert NodeRegistry.get_class("compat_test_node") is _CompatNode
    assert NodeRegistry.get_node_class("compat_test_node") is _CompatNode
    assert "compat_test_node" in NodeRegistry.list_nodes()


def test_compat_get_node_class_unknown_returns_none():
    assert NodeRegistry.get_class("definitely_not_a_node") is None
    assert NodeRegistry.get_node_class("definitely_not_a_node") is None


# ---------------------------------------------------------------------------
# 6. Visibility gate — script/class-only nodes are hidden from UI discovery
# ---------------------------------------------------------------------------
def test_compat_register_hidden_from_ui_discovery():
    NodeRegistry.register(_CompatNode)

    # Present in the "class" view ...
    assert "compat_test_node" in NodeRegistry.list_nodes()
    # ... but absent from the UI-visible definition view used by the node search
    # popup (node_search_popup._get_all_nodes) and library panel (refresh()).
    assert "compat_test_node" not in NodeRegistry.list_node_ids()
    assert NodeRegistry.get_definition("compat_test_node") is None


# ---------------------------------------------------------------------------
# 2. ScriptLoader routes through the core registry
# ---------------------------------------------------------------------------
def test_loader_routes_through_core_registry(tmp_path):
    script = tmp_path / "compat_script_node.py"
    script.write_text(
        "from src.nodes.base import BaseNode\n"
        "class DynamicNode(BaseNode):\n"
        "    name = 'compat_script_node'\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    async def execute(self, inputs):\n"
        "        return {'exec_out': True}\n"
        "def register_node():\n"
        "    return DynamicNode\n"
    )

    assert ScriptLoader.load_node_from_file(str(script)) is True

    # Registered in the core registry ...
    assert NodeRegistry.get_class("compat_script_node") is not None
    assert NodeRegistry.get_node_class("compat_script_node") is not None
    assert "compat_script_node" in NodeRegistry.list_nodes()
    # ... hidden from discovery ...
    assert "compat_script_node" not in NodeRegistry.list_node_ids()


def test_loader_rejects_non_python_and_invalid(tmp_path):
    text = tmp_path / "not_a_node.txt"
    text.write_text("hello")
    assert ScriptLoader.load_node_from_file(str(text)) is False
    assert ScriptLoader.load_node_from_file(str(tmp_path / "missing.py")) is False

    bad = tmp_path / "bad_node.py"
    bad.write_text("print('no register_node here')\n")
    assert ScriptLoader.load_node_from_file(str(bad)) is False


# ---------------------------------------------------------------------------
# 3. Unknown-node behaviour + unchanged F-04b skip-and-flag semantics
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_f04b_unknown_node_skip_and_flag_unchanged():
    NodeRegistry.register(_CompatNode)

    gm = GraphManager()
    known_id = uuid4()
    unknown_id = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=known_id, node_id="compat_test_node", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=unknown_id, node_id="NoSuchNodeXyz", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=known_id, from_port="y", to_node=unknown_id, to_port="x"))

    sink = _RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    # Known (hidden) node executes normally ...
    assert engine.node_results[known_id]["y"] == 1
    # ... unknown node skipped + flagged, run NOT aborted.
    assert unknown_id in engine._skipped_nodes
    assert unknown_id not in engine.node_instances
    assert any(e[0] == "error" and e[1] == unknown_id and "Unknown node type" in e[2] for e in sink.events)
    assert any(e[0] == "log" and e[1] == unknown_id and e[2] == "error" for e in sink.events)
    assert sink.events[-1] == ("execution_finished", True)


# ---------------------------------------------------------------------------
# 4. Duplicate registration — last write wins (unchanged contract)
# ---------------------------------------------------------------------------
def test_duplicate_registration_last_write_wins():
    class FirstDup(BaseNode):
        name = "compat_dup_node"
        async def execute(self, inputs):
            return {}

    class SecondDup(BaseNode):
        name = "compat_dup_node"
        async def execute(self, inputs):
            return {}

    NodeRegistry.register(FirstDup)
    assert NodeRegistry.get_node_class("compat_dup_node") is FirstDup

    NodeRegistry.register(SecondDup)
    assert NodeRegistry.get_node_class("compat_dup_node") is SecondDup
    assert NodeRegistry.list_nodes().count("compat_dup_node") == 1


# ---------------------------------------------------------------------------
# 5. Built-in + group-node registration
# ---------------------------------------------------------------------------
def test_builtins_registration_and_group_nodes_hidden():
    NodeRegistry.register_builtins()

    ids = NodeRegistry.list_node_ids()
    assert "For Each" in ids and "Sequencer" in ids          # builtins are visible
    assert NodeRegistry.get_class("For Each") is not None
    assert NodeRegistry.get_source_path("For Each") is None  # builtins have no on-disk source

    # Group nodes are class-only: executable/loadable but hidden from discovery.
    for group_name, group_cls in (("group_in", GroupInNode), ("group_out", GroupOutNode), ("group_node", GroupNode)):
        assert NodeRegistry.get_class(group_name) is group_cls
        assert group_name in NodeRegistry.list_nodes()
        assert group_name not in NodeRegistry.list_node_ids()
        assert NodeRegistry.get_definition(group_name) is None


# ---------------------------------------------------------------------------
# 7. JSON loading, source-path tracking, hot reload, deletion, v_nodes_dir
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_json_load_source_path_reload_and_delete(tmp_path):
    node_id = "compat_json_node"
    path = _write_json_node(tmp_path, node_id, "async def execute(self, inputs):\n    return {'n_plus': (inputs.get('n') or 0) + 5}")

    assert NodeRegistry.load_node(str(path)) is True
    # JSON nodes ARE visible (they carry a definition).
    assert node_id in NodeRegistry.list_node_ids()
    assert NodeRegistry.get_definition(node_id) is not None
    assert NodeRegistry.get_source_path(node_id) == str(path)

    cls = NodeRegistry.get_class(node_id)
    assert await cls().execute({"n": 1}) == {"n_plus": 6}

    # Hot reload re-reads the on-disk JSON.
    _write_json_node(tmp_path, node_id, "async def execute(self, inputs):\n    return {'n_plus': (inputs.get('n') or 0) + 50}")
    assert NodeRegistry.reload_node_definition(node_id) is True
    cls2 = NodeRegistry.get_class(node_id)
    assert await cls2().execute({"n": 1}) == {"n_plus": 51}

    # Deletion removes class, definition AND the on-disk file (unchanged).
    NodeRegistry.delete_node(node_id, str(tmp_path))
    assert NodeRegistry.get_class(node_id) is None
    assert NodeRegistry.get_definition(node_id) is None
    assert not path.exists()
    # Pre-existing source-path behaviour, deliberately preserved in Phase 1:
    # delete_node does NOT clear _source_paths, so the (now stale) entry remains.
    # Pinned here so any future change to it is a conscious decision.
    assert NodeRegistry.get_source_path(node_id) == str(path)


def test_load_all_with_extras_honours_v_nodes_dir(tmp_path, monkeypatch):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    extra = tmp_path / "extra"
    extra.mkdir()
    _write_json_node(extra, "compat_extra_node", "async def execute(self, inputs):\n    return {'n_plus': 1}")

    monkeypatch.setenv("v_nodes_dir", str(extra))
    NodeRegistry.load_all_with_extras(str(bundled))

    assert NodeRegistry.get_definition("compat_extra_node") is not None
    assert NodeRegistry.get_source_path("compat_extra_node") == str(extra / "compat_extra_node.json")


# ---------------------------------------------------------------------------
# 8. Engine execution — hidden compat class + JSON dynamic node
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_engine_executes_hidden_compat_class():
    NodeRegistry.register(_CompatNode)

    gm = GraphManager()
    n1, n2 = uuid4(), uuid4()
    gm.add_node(NodeInstanceModel(instance_id=n1, node_id="compat_test_node", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=n2, node_id="compat_test_node", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=n1, from_port="y", to_node=n2, to_port="x"))

    engine = NetworkExecutor(gm)
    await engine.run()

    assert engine.node_results[n1]["y"] == 1
    assert engine.node_results[n2]["y"] == 2


@pytest.mark.asyncio
async def test_engine_executes_json_dynamic_node(tmp_path):
    node_id = "compat_json_dyn"
    path = _write_json_node(tmp_path, node_id, "async def execute(self, inputs):\n    return {'n_plus': (inputs.get('n') or 0) + 7}")
    assert NodeRegistry.load_node(str(path)) is True

    gm = GraphManager()
    n1 = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=n1, node_id=node_id, position=(0, 0), parameters={}))

    engine = NetworkExecutor(gm)
    await engine.run()

    assert engine.node_results[n1]["n_plus"] == 7
