"""
C1/R6 Option A - `BaseNode.memory` shared-memory regression tests.

Locks the documented, intentional semantics of the class-level shared memory
dict on ``BaseNode`` (see REMEDIATION_PLAN.md sections 9.12/9.13):

1. `BaseNode.memory` is a class attribute shared by every node instance.
2. Set Variable -> Get Variable share values across *different* instances.
3. `NetworkExecutor.run()` clears memory at entry (stale keys are gone, while
   the run's own writes survive).
4. GroupNode snapshots and restores outer memory around its sub-executor, so
   an inner run's writes do not leak into the parent run.
5. List Append accumulates into one shared mutable list across instances; the
   accumulated list is returned *by reference*, so both nodes expose the same
   live object (a caller wanting a snapshot must copy it).

These tests assert the *current* behavior; they are not a mandate to change it.
"""

import pytest
from uuid import uuid4

from src.nodes.base import BaseNode
from src.nodes.builtins.nodes import SetVariableNode, GetVariableNode, ListAppendNode
from src.core.engine import NetworkExecutor
from src.core.graph import GraphManager
from src.core.models import NodeInstanceModel, ConnectionModel, WorkflowModel
from src.core.registry import NodeRegistry


@pytest.fixture(autouse=True)
def _isolate_memory():
    """Each test starts from an empty shared memory dict and leaves it clean."""
    BaseNode.memory.clear()
    yield
    BaseNode.memory.clear()


@pytest.fixture(scope="module", autouse=True)
def _register_builtins_and_writer():
    """Ensure the engine can resolve builtin node ids and the local writer class.

    Idempotent: re-registration overwrites the same registry entries. Mirrors
    the production startup path (NodeRegistry.load_all -> register_builtins).
    """

    class MemoryWriter(BaseNode):
        name = "MemoryWriter"

        def __init__(self):
            super().__init__()
            self.add_input("value")

        async def execute(self, inputs):
            BaseNode.memory["writer_saw_value"] = inputs.get("value")
            return {}

    NodeRegistry.register_builtins()
    NodeRegistry._classes[MemoryWriter.name] = MemoryWriter
    return MemoryWriter


# 1. Memory identity across node instances ------------------------------------


def test_memory_is_shared_class_level_dict():
    setter = SetVariableNode()
    getter = GetVariableNode()
    appender = ListAppendNode()

    assert isinstance(BaseNode.memory, dict)
    assert setter.memory is BaseNode.memory
    assert getter.memory is BaseNode.memory
    assert appender.memory is BaseNode.memory
    assert setter.memory is getter.memory  # different instances, same dict
    assert setter is not getter


# 2. Set Variable -> Get Variable across different instances -------------------


@pytest.mark.asyncio
async def test_set_then_get_across_different_instances():
    setter = SetVariableNode()
    getter = GetVariableNode()  # a *different* instance reads the same dict

    await setter.execute({"name": "my_var", "value": 123})
    result = await getter.execute({"name": "my_var"})

    assert result["value"] == 123
    assert BaseNode.memory["my_var"] == 123


# 3. Engine run-entry memory clearing ------------------------------------------


@pytest.mark.asyncio
async def test_engine_run_clears_memory_at_entry(_register_builtins_and_writer):
    BaseNode.memory["stale_key"] = "leftover"

    writer_id = uuid4()
    gm = GraphManager()
    gm.add_node(NodeInstanceModel(
        instance_id=writer_id,
        node_id="MemoryWriter",
        position=(0, 0),
        parameters={"value": "fresh"},
    ))

    engine = NetworkExecutor(gm)
    await engine.run()

    # The run-entry clear removed the pre-run value ...
    assert "stale_key" not in BaseNode.memory
    # ... before the node executed; the run's own write survived.
    assert BaseNode.memory.get("writer_saw_value") == "fresh"
    assert writer_id in engine.node_results


# 4. GroupNode memory snapshot/restore isolation -------------------------------


@pytest.mark.asyncio
async def test_group_node_restores_outer_memory_after_inner_run(_register_builtins_and_writer):
    # Outer graph: Set Variable (writes outer_key="outer") flows exec into a
    # GroupNode whose subgraph rewrites the same key to "inner".
    set_id = uuid4()
    group_id = uuid4()

    inner_workflow = WorkflowModel(
        nodes=[
            NodeInstanceModel(
                instance_id=uuid4(),
                node_id="Set Variable",
                position=(0, 0),
                parameters={"name": "outer_key", "value": "inner"},
            ),
        ],
        connections=[],
    )

    gm = GraphManager()
    gm.add_node(NodeInstanceModel(
        instance_id=set_id,
        node_id="Set Variable",
        position=(0, 0),
        parameters={"name": "outer_key", "value": "outer"},
    ))
    gm.add_node(NodeInstanceModel(
        instance_id=group_id,
        node_id="group_node",
        position=(100, 0),
        parameters={
            "__workflow__": inner_workflow.model_dump(),
            "__port_defs__": [],
            "__name__": "G",
        },
    ))
    assert gm.add_connection(ConnectionModel(
        from_node=set_id, from_port="exec_out",
        to_node=group_id, to_port="exec_in", is_exec=True,
    ))

    engine = NetworkExecutor(gm)
    await engine.run()

    # The inner run wrote "inner"; GroupNode's snapshot/restore must discard it
    # and restore the outer value exactly.
    assert "inner" not in BaseNode.memory
    assert BaseNode.memory.get("outer_key") == "outer"


# 5. ListAppend accumulation ---------------------------------------------------


@pytest.mark.asyncio
async def test_list_append_accumulates_in_one_shared_list():
    first = ListAppendNode()
    second = ListAppendNode()  # different instance, same memory dict

    r1 = await first.execute({"list_name": "items", "item": "a"})
    r1_snapshot = list(r1["current_list"])  # copy before the next append
    r2 = await second.execute({"list_name": "items", "item": "b"})

    assert r1_snapshot == ["a"]
    assert r2["current_list"] == ["a", "b"]
    assert BaseNode.memory["items"] == ["a", "b"]

    # Both execute() results expose the SAME live list object in shared memory
    # (returned by reference) - the shared-mutable-state contract that C1/R6
    # analyses. A caller wanting a stable snapshot must copy the list.
    assert r1["current_list"] is BaseNode.memory["items"]
    assert r2["current_list"] is BaseNode.memory["items"]