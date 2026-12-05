import pytest
import asyncio
from uuid import uuid4
from src.core.graph import GraphManager
from src.core.models import NodeInstanceModel, ConnectionModel, NodeDefinitionJSON, PortModel
from src.core.engine import NetworkExecutor
from src.core.registry import NodeRegistry
from src.nodes.base import BaseNode

class NodeTest(BaseNode):
    name = "TestNode"
    def __init__(self):
        super().__init__()
        self.add_input("in")
        self.add_output("out")
    async def execute(self, inputs):
        return {"out": (inputs.get("in") or 0) + 1}

@pytest.fixture
def setup_nodes():
    # Register TestNode manually in the correct registry
    NodeRegistry._classes["TestNode"] = NodeTest
    # Create a dummy definition for it
    instance = NodeTest()
    definition = NodeDefinitionJSON(
        node_id="TestNode",
        name="TestNode",
        description="",
        category="General",
        inputs=[PortModel(name=p.name, type=p.data_type) for p in instance.inputs.values()],
        outputs=[PortModel(name=p.name, type=p.data_type) for p in instance.outputs.values()],
        python_code=""
    )
    NodeRegistry._definitions["TestNode"] = definition

def test_graph_cycle_detection():
    gm = GraphManager()
    n1_id = uuid4()
    n2_id = uuid4()
    
    gm.add_node(NodeInstanceModel(instance_id=n1_id, node_id="TestNode", position=(0,0)))
    gm.add_node(NodeInstanceModel(instance_id=n2_id, node_id="TestNode", position=(100,0)))
    
    # Normal connection
    assert gm.add_connection(ConnectionModel(from_node=n1_id, from_port="out", to_node=n2_id, to_port="in")) == True
    
    # Create cycle
    assert gm.add_connection(ConnectionModel(from_node=n2_id, from_port="out", to_node=n1_id, to_port="in")) == False
    assert len(gm.connections) == 1

@pytest.mark.asyncio
async def test_engine_execution(setup_nodes):
    gm = GraphManager()
    n1_id = uuid4()
    n2_id = uuid4()
    
    gm.add_node(NodeInstanceModel(instance_id=n1_id, node_id="TestNode", position=(0,0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=n2_id, node_id="TestNode", position=(100,0), parameters={}))
    
    gm.add_connection(ConnectionModel(from_node=n1_id, from_port="out", to_node=n2_id, to_port="in"))
    
    engine = NetworkExecutor(gm)
    
    # Manually run the execution
    await engine.run()
    
    assert n1_id in engine.node_results
    assert engine.node_results[n1_id]["out"] == 1
    assert n2_id in engine.node_results
    assert engine.node_results[n2_id]["out"] == 2


@pytest.mark.asyncio
async def test_engine_skips_unknown_node_and_continues(setup_nodes):
    """F-04b: an unknown node type is skipped+flagged; the rest of the graph still runs."""
    gm = GraphManager()
    known_id = uuid4()
    unknown_id = uuid4()

    gm.add_node(NodeInstanceModel(instance_id=known_id, node_id="TestNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=unknown_id, node_id="NoSuchNode", position=(100, 0), parameters={}))
    assert gm.add_connection(ConnectionModel(from_node=known_id, from_port="out", to_node=unknown_id, to_port="in"))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda nid, err: errors.append((nid, err)))

    await engine.run()

    # Valid node executed normally ...
    assert known_id in engine.node_results
    assert engine.node_results[known_id]["out"] == 1
    # ... the unknown node was skipped and flagged, and the run was NOT aborted.
    assert unknown_id in engine._skipped_nodes
    assert unknown_id not in engine.node_instances
    assert any(nid == unknown_id and "Unknown node type" in err for nid, err in errors)
    assert finished and finished[-1] is True


class ExecNode(BaseNode):
    """Minimal exec-flow node used by the F-04b flow-routing guard test."""

    def __init__(self):
        super().__init__(use_exec=True)

    async def execute(self, inputs):
        await self.set_output("exec_out", True)
        return {"value": 42, "exec_out": True}


@pytest.mark.asyncio
async def test_engine_exec_flow_into_unknown_node_stops_chain_not_run():
    """F-04b: exec routing into an unknown node hits the guard (no KeyError / no
    abort); the originating node still executed and the run completes."""
    NodeRegistry._classes["ExecNode"] = ExecNode
    gm = GraphManager()
    a_id = uuid4()
    b_id = uuid4()

    gm.add_node(NodeInstanceModel(instance_id=a_id, node_id="ExecNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=b_id, node_id="NoSuchNode", position=(100, 0), parameters={}))
    assert gm.add_connection(ConnectionModel(
        from_node=a_id, from_port="exec_out", to_node=b_id, to_port="exec_in", is_exec=True,
    ))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda nid, err: errors.append((nid, err)))

    await engine.run()

    assert a_id in engine.node_results
    assert engine.node_results[a_id]["value"] == 42
    assert b_id in engine._skipped_nodes
    assert any(nid == b_id for nid, _ in errors)
    assert finished and finished[-1] is True


@pytest.mark.asyncio
async def test_layer_error_is_signalled_not_swallowed(setup_nodes, monkeypatch):
    """R1: an exception that escapes the per-node safe wrapper in classic-layer
    execution must be reported via node_error + node_finished('failed') instead
    of being printed and silently dropped. Run-completion semantics stay
    unchanged (F-04b: execution_finished means "not stopped", not "no failures";
    failures are per-node signals)."""
    from src.utils import runtime as runtime_mod

    async def _boom(node_execute_fn, inputs):
        raise RuntimeError("escape-boom")

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_boom))

    gm = GraphManager()
    nid = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=nid, node_id="TestNode", position=(0, 0), parameters={}))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    done = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda n, err: errors.append((n, err)))
    engine.node_finished.connect(lambda n, status: done.append((n, status)))

    await engine.run()

    # The escaped failure is signalled per node (not swallowed) ...
    assert any(n == nid and "escape-boom" in err for n, err in errors), errors
    assert (nid, "failed") in done, done
    # ... while run-completion semantics stay unchanged.
    assert finished and finished[-1] is True


@pytest.mark.asyncio
async def test_flow_entry_error_is_signalled_not_swallowed(monkeypatch):
    """R1.1: in flow mode, an exception escaping the per-node safe wrapper used
    to bubble out of the entry task and be dropped silently by asyncio (\"Task
    exception was never retrieved\") with no node_error / node_finished(\"failed\").
    It must now be signalled exactly once for the node whose execution surfaced
    it, with its lifecycle closed (started -> failed), and the run-completion
    contract preserved (F-04b: execution_finished = not stopped)."""
    from src.utils import runtime as runtime_mod
    NodeRegistry._classes["ExecNode"] = ExecNode

    async def _boom(node_execute_fn, inputs):
        raise RuntimeError("escape-boom")

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_boom))

    gm = GraphManager()
    a_id = uuid4()
    b_id = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=a_id, node_id="ExecNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=b_id, node_id="ExecNode", position=(100, 0), parameters={}))
    assert gm.add_connection(ConnectionModel(
        from_node=a_id, from_port="exec_out", to_node=b_id, to_port="exec_in", is_exec=True,
    ))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    logs = []
    done = []
    started = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda nid, err: errors.append((nid, err)))
    engine.node_log.connect(lambda nid, msg, level: logs.append((nid, msg, level)))
    engine.node_finished.connect(lambda nid, status: done.append((nid, status)))
    engine.node_started.connect(lambda nid: started.append(nid))

    await engine.run()

    # Attributed to the failing node, exactly once; lifecycle closed.
    assert started.count(a_id) == 1
    assert [n for n, _ in errors].count(a_id) == 1
    assert any(n == a_id and "escape-boom" in err for n, err in errors), errors
    assert sum(1 for n, _, lvl in logs if n == a_id and lvl == "error") == 1
    assert (a_id, "failed") in done
    # The exec chain halted at a's failure — b never ran.
    assert b_id not in started and b_id not in done
    # Run-completion semantics unchanged (F-04b: completion = not stopped).
    assert finished and finished[-1] is True


@pytest.mark.asyncio
async def test_init_node_flow_error_is_signalled_not_swallowed(monkeypatch):
    """R1.1: the _run_init_nodes path (init_priority > 0) must not swallow an
    escaping exception either — signalled for the init node, exactly once, and
    an init_only run still completes (execution_finished(True), i.e. not
    stopped)."""
    from src.utils import runtime as runtime_mod
    NodeRegistry._classes["ExecNode"] = ExecNode

    async def _boom(node_execute_fn, inputs):
        raise RuntimeError("escape-boom")

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_boom))

    gm = GraphManager()
    nid = uuid4()
    gm.add_node(NodeInstanceModel(
        instance_id=nid, node_id="ExecNode", position=(0, 0),
        parameters={}, init_priority=1,
    ))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    done = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda n, err: errors.append((n, err)))
    engine.node_finished.connect(lambda n, status: done.append((n, status)))

    await engine.run(init_only=True)

    assert [n for n, _ in errors].count(nid) == 1
    assert any(n == nid and "escape-boom" in err for n, err in errors), errors
    assert (nid, "failed") in done
    assert finished and finished[-1] is True


@pytest.mark.asyncio
async def test_stop_does_not_signal_node_failure(setup_nodes, monkeypatch):
    """R1.1: an intentional stop (stop()/cancellation) stays distinct from a
    failure — the cancelled node gets NO node_error / node_finished('failed'),
    and execution_finished(False) reports the user stop."""
    from src.utils import runtime as runtime_mod
    import asyncio as _asyncio

    async def _slow(node_execute_fn, inputs):
        await _asyncio.sleep(5)
        return True, {"out": 1}, None

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_slow))

    gm = GraphManager()
    nid = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=nid, node_id="TestNode", position=(0, 0), parameters={}))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    done = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda n, err: errors.append((n, err)))
    engine.node_finished.connect(lambda n, status: done.append((n, status)))

    run_task = _asyncio.create_task(engine.run())
    await _asyncio.sleep(0.1)
    engine.stop()
    await run_task

    assert errors == [], errors
    assert (nid, "failed") not in done
    assert finished and finished[-1] is False
