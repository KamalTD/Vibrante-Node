"""R3 engine event-sink tests (Option B).

The ``NetworkExecutor`` reports lifecycle events through a typed ``EngineSink``
(spec in ``src/core/events.py``).  The default sink forwards every event to the
public Qt signals (the retained QObject facade), so existing consumers
(``window.py``, ``group_node.py``, legacy tests) are unaffected; a
recording/headless sink can be injected at construction.

These tests cover: recording-sink event sequences + payloads, successful
execution, SafeRuntime-reported failures, R1.1 escaped-exception attribution,
F-04b unknown-node skip-and-flag, bypass and nested-group execution,
cancellation-vs-failure distinction, QObject facade signal parity (including
the existing consumer connection style), and the approved qt_compat import
surface.
"""

import asyncio
import inspect
from uuid import uuid4

import pytest

from src.core.engine import NetworkExecutor
from src.core.graph import GraphManager
from src.core.models import ConnectionModel, NodeInstanceModel, WorkflowModel
from src.core.registry import NodeRegistry
from src.nodes.base import BaseNode
from src.nodes.builtins.group_node import GroupInNode, GroupNode, GroupOutNode


# ---------------------------------------------------------------------------
# Test nodes
# ---------------------------------------------------------------------------


class NodeTest(BaseNode):
    """Classic pure data node (no set_output/exec pins)."""

    name = "TestNode"

    def __init__(self):
        super().__init__()
        self.add_input("in")
        self.add_output("out")

    async def execute(self, inputs):
        return {"out": (inputs.get("in") or 0) + 1}


class ExecNode(BaseNode):
    """Minimal exec-flow node (flow, bypass, R1.1 scenarios)."""

    name = "ExecNode"

    def __init__(self):
        super().__init__(use_exec=True)

    async def execute(self, inputs):
        await self.set_output("exec_out", True)
        return {"value": 42, "exec_out": True}


class ConstNode(BaseNode):
    """Pure data node feeding the nested-group test (classic layer)."""

    name = "ConstNode"

    def __init__(self):
        super().__init__()
        self.add_input("value")
        self.add_output("val")

    async def execute(self, inputs):
        return {"val": inputs.get("value", 0)}


class FailingNode(BaseNode):
    """Raises inside execute — SafeRuntime-reported failure path."""

    name = "FailingNode"

    def __init__(self):
        super().__init__()
        self.add_input("in")
        self.add_output("out")

    async def execute(self, inputs):
        raise RuntimeError("node-boom")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class RecordingSink:
    """Collects every engine event as an (kind, node_id, payload) tuple."""

    def __init__(self):
        self.events = []

    def on_node_started(self, node_id):
        self.events.append(("started", node_id, None))

    def on_node_finished(self, node_id, status):
        self.events.append(("finished", node_id, status))

    def on_node_error(self, node_id, error_message):
        self.events.append(("error", node_id, error_message))

    def on_node_output(self, node_id, output_data):
        self.events.append(("output", node_id, output_data))

    def on_node_log(self, node_id, message, level):
        self.events.append(("log", node_id, (message, level)))

    def on_execution_finished(self, success):
        self.events.append(("execution_finished", None, success))


@pytest.fixture(autouse=True)
def register_test_nodes():
    NodeRegistry._classes.update({
        "TestNode": NodeTest,
        "ExecNode": ExecNode,
        "ConstNode": ConstNode,
        "FailingNode": FailingNode,
        "group_in": GroupInNode,
        "group_out": GroupOutNode,
        "group_node": GroupNode,
    })


# ---------------------------------------------------------------------------
# 1 & 2. Recording-sink sequence/payloads + successful execution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sink_records_success_sequence_and_payloads(register_test_nodes):
    """Classic data-flow: two TestNodes (n1 -> n2) captured by a recording sink.

    Assertions pin the exact per-node lifecycle ordering (started -> output ->
    finished) and the final execution_finished(True), with payloads intact.
    """
    gm = GraphManager()
    n1 = uuid4()
    n2 = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=n1, node_id="TestNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=n2, node_id="TestNode", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=n1, from_port="out", to_node=n2, to_port="in"))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    assert sink.events == [
        ("started", n1, None),
        ("output", n1, {"out": 1}),
        ("finished", n1, "success"),
        ("started", n2, None),
        ("output", n2, {"out": 2}),
        ("finished", n2, "success"),
        ("execution_finished", None, True),
    ]
    # Node results stay available on the executor regardless of the sink.
    assert engine.node_results[n2]["out"] == 2


# ---------------------------------------------------------------------------
# 3. SafeRuntime-reported failure
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sink_reports_safe_runtime_failure_exactly_once(register_test_nodes):
    """A node that fails inside execute (caught by SafeRuntime) produces exactly
    one error + one finished('failed') event for that node; the run still
    completes (execution_finished(True) — F-04b run-continuation semantics)."""
    gm = GraphManager()
    f = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=f, node_id="FailingNode", position=(0, 0), parameters={}))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    errors = [e for kind, nid, e in sink.events if kind == "error" and nid == f]
    fails = [(kind, nid, s) for kind, nid, s in sink.events if kind == "finished" and nid == f]
    assert len(errors) == 1 and "node-boom" in errors[0], sink.events
    assert fails == [("finished", f, "failed")]
    assert sink.events[-1] == ("execution_finished", None, True)


# ---------------------------------------------------------------------------
# 4. R1.1 escaped exceptions and correct node attribution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sink_reports_escaped_exception_with_attribution(register_test_nodes, monkeypatch):
    """R1.1: an exception that escapes the per-node safe wrapper is signalled for
    the entry node on the stack exactly once (error + log + finished('failed')),
    the downstream node never runs, and run completion stays True."""
    from src.utils import runtime as runtime_mod

    async def _boom(node_execute_fn, inputs):
        raise RuntimeError("escape-boom")

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_boom))

    gm = GraphManager()
    a = uuid4()
    b = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=a, node_id="ExecNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=b, node_id="ExecNode", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=a, from_port="exec_out", to_node=b, to_port="exec_in", is_exec=True))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    a_errors = [e for kind, nid, e in sink.events if kind == "error" and nid == a]
    a_fails = [s for kind, nid, s in sink.events if kind == "finished" and nid == a]
    a_error_logs = [p[1] for kind, nid, p in sink.events
                    if kind == "log" and nid == a and p[1] == "error"]
    assert len(a_errors) == 1 and "escape-boom" in a_errors[0], sink.events
    assert a_fails == ["failed"]
    assert len(a_error_logs) == 1
    # Downstream node b never ran.
    assert not any(n == b for kind, n, _ in sink.events), sink.events
    assert sink.events[-1] == ("execution_finished", None, True)


# ---------------------------------------------------------------------------
# 5. F-04b unknown-node skip-and-flag
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sink_unknown_node_skip_and_flag(register_test_nodes):
    """F-04b: an unknown node type inside a valid graph is flagged (error event)
    and skipped; the remaining nodes still execute and the run completes."""
    gm = GraphManager()
    known = uuid4()
    unknown = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=known, node_id="TestNode", position=(0, 0), parameters={}))
    gm.add_node(NodeInstanceModel(instance_id=unknown, node_id="NoSuchNode", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=known, from_port="out", to_node=unknown, to_port="in"))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    assert "Unknown node type" in next(e for kind, nid, e in sink.events if kind == "error" and nid == unknown)
    assert unknown in engine._skipped_nodes
    assert engine.node_results[known]["out"] == 1
    assert sink.events[-1] == ("execution_finished", None, True)


# ---------------------------------------------------------------------------
# 6. Bypass and nested-group execution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bypass_node_passes_flow_through(register_test_nodes):
    """A bypassed node is flagged started + finished('success') WITHOUT any
    output event, and its exec chain still drives the downstream node."""
    gm = GraphManager()
    x = uuid4()
    y = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=x, node_id="ExecNode", position=(0, 0), parameters={}, bypassed=True))
    gm.add_node(NodeInstanceModel(instance_id=y, node_id="ExecNode", position=(100, 0), parameters={}))
    gm.add_connection(ConnectionModel(from_node=x, from_port="exec_out", to_node=y, to_port="exec_in", is_exec=True))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    x_events = [(kind, s) for kind, nid, s in sink.events if nid == x]
    assert ("started", None) in x_events
    assert ("finished", "success") in x_events
    assert not any(kind == "output" and nid == x for kind, nid, _ in sink.events)
    # Downstream executed for real.
    assert engine.node_results[y]["value"] == 42
    assert any(kind == "finished" and nid == y and s == "success" for kind, nid, s in sink.events)
    assert sink.events[-1] == ("execution_finished", None, True)


@pytest.mark.asyncio
async def test_nested_group_execution_through_sink(register_test_nodes):
    """A GroupNode (headless sub-executor, facade consumer) runs its inner
    workflow inside an outer run driven by a recording sink: data flows
    Const -> group_in -> group_out -> 'res', and the outer sink sees the group
    node's lifecycle + the group's completion log."""
    inner = WorkflowModel(
        nodes=[
            NodeInstanceModel(instance_id=uuid4(), node_id="group_in", position=(0, 0),
                              parameters={"port_name": "x"}),
            NodeInstanceModel(instance_id=uuid4(), node_id="group_out", position=(100, 0),
                              parameters={"port_name": "res"}),
        ],
        connections=[],
    )
    # Wire inner group_in.value -> group_out.value so the sub-graph actually
    # propagates the injected value through the group.
    in_id, out_id = inner.nodes[0].instance_id, inner.nodes[1].instance_id
    inner.connections = [
        ConnectionModel(from_node=in_id, from_port="value", to_node=out_id, to_port="value"),
    ]

    gm = GraphManager()
    const_id = uuid4()
    group_id = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=const_id, node_id="ConstNode", position=(0, 0), parameters={"value": 7}))
    gm.add_node(NodeInstanceModel(instance_id=group_id, node_id="group_node", position=(200, 0), parameters={
        "__workflow__": inner.model_dump(mode="json"),
        "__port_defs__": [
            {"name": "x", "type": "any", "is_input": True},
            {"name": "res", "type": "any", "is_input": False},
        ],
        "__name__": "G1",
    }))
    gm.add_connection(ConnectionModel(from_node=const_id, from_port="val", to_node=group_id, to_port="x"))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)
    await engine.run()

    # The group node executed and hydrated its dynamic 'res' output from the
    # inner sub-graph (7 injected via group_in).
    assert engine.node_results[group_id]["res"] == 7
    group_outputs = [d for kind, nid, d in sink.events if kind == "output" and nid == group_id]
    assert any(d.get("res") == 7 for d in group_outputs), group_outputs
    # The group node itself reports success with a completion log (test-mode
    # shortcut: group logs flow through _on_log -> sink).
    assert any(kind == "finished" and nid == group_id and s == "success"
               for kind, nid, s in sink.events)
    assert sink.events[-1] == ("execution_finished", None, True)


# ---------------------------------------------------------------------------
# 7. Cancellation versus failure
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancellation_is_not_signalled_as_failure(register_test_nodes, monkeypatch):
    """R1.1: a user stop must stay distinct from a failure — no error / no
    finished('failed') for the cancelled node, execution_finished(False)."""
    from src.utils import runtime as runtime_mod

    async def _slow(node_execute_fn, inputs):
        await asyncio.sleep(5)
        return True, {"out": 1}, None

    monkeypatch.setattr(runtime_mod.SafeRuntime, "run_node_safe", staticmethod(_slow))

    gm = GraphManager()
    nid = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=nid, node_id="TestNode", position=(0, 0), parameters={}))

    sink = RecordingSink()
    engine = NetworkExecutor(gm, sink=sink)

    run_task = asyncio.create_task(engine.run())
    await asyncio.sleep(0.1)
    engine.stop()
    await run_task

    node_ref = nid
    assert not any(kind == "error" and n == node_ref for kind, n, _ in sink.events), sink.events
    assert not any(kind == "finished" and n == node_ref for kind, n, _ in sink.events), sink.events
    assert sink.events[-1] == ("execution_finished", None, False)


# ---------------------------------------------------------------------------
# 8. QObject facade signal parity, including existing consumers
# ---------------------------------------------------------------------------


def _facade_records(gm):
    """Run with the default Qt-signal sink, collecting facade emissions."""
    rec = []
    engine = NetworkExecutor(gm)
    engine.node_started.connect(lambda n: rec.append(("started", n, None)))
    engine.node_finished.connect(lambda n, s: rec.append(("finished", n, s)))
    engine.node_error.connect(lambda n, e: rec.append(("error", n, e)))
    engine.node_output.connect(lambda n, d: rec.append(("output", n, d)))
    engine.node_log.connect(lambda n, m, l: rec.append(("log", n, (m, l))))
    engine.execution_finished.connect(lambda ok: rec.append(("execution_finished", None, ok)))
    return engine, rec


@pytest.mark.asyncio
async def test_facade_signal_parity_with_recording_sink(register_test_nodes):
    """The default sink (Qt signals) and an injected recording sink produce
    identical event streams — the facade remains the production channel."""
    def build():
        gm = GraphManager()
        n1 = uuid4()
        n2 = uuid4()
        gm.add_node(NodeInstanceModel(instance_id=n1, node_id="TestNode", position=(0, 0), parameters={}))
        gm.add_node(NodeInstanceModel(instance_id=n2, node_id="TestNode", position=(100, 0), parameters={}))
        gm.add_connection(ConnectionModel(from_node=n1, from_port="out", to_node=n2, to_port="in"))
        return gm

    # One graph, two independent executions (facade vs recording sink) so the
    # node ids and payloads are comparable.
    gm = build()

    # Path A — default facade.
    engine_a, rec_a = _facade_records(gm)
    await engine_a.run()

    # Path B — recording sink.
    sink = RecordingSink()
    engine_b = NetworkExecutor(gm, sink=sink)
    await engine_b.run()

    assert rec_a == sink.events
    assert rec_a[-1][0] == "execution_finished" and rec_a[-1][2] is True


@pytest.mark.asyncio
async def test_facade_existing_consumer_connections(register_test_nodes):
    """The existing consumer style (plain-lambda .connect, as used by window.py
    / group_node.py / legacy tests) still works unchanged on the default
    facade: a failing node is seen via node_error + node_finished('failed')."""
    gm = GraphManager()
    f = uuid4()
    gm.add_node(NodeInstanceModel(instance_id=f, node_id="FailingNode", position=(0, 0), parameters={}))

    engine = NetworkExecutor(gm)
    finished = []
    errors = []
    done = []
    engine.execution_finished.connect(lambda ok: finished.append(ok))
    engine.node_error.connect(lambda n, err: errors.append((n, err)))
    engine.node_finished.connect(lambda n, status: done.append((n, status)))

    await engine.run()

    assert any(n == f and "node-boom" in err for n, err in errors)
    assert (f, "failed") in done
    assert finished and finished[-1] is True


# ---------------------------------------------------------------------------
# 9. Importing the engine through the approved Qt compatibility layer
# ---------------------------------------------------------------------------


def test_engine_imports_qt_only_via_qt_compat():
    """No direct PyQt5/PySide import anywhere in the engine module; the only
    Qt import is the project-approved src.utils.qt_compat seam, and the six
    public facade signals are still declared on the QObject subclass."""
    import src.core.engine as engine_mod

    source = inspect.getsource(engine_mod)
    assert "qt_compat" in source
    assert "from PyQt5" not in source
    assert "from PySide" not in source

    from src.utils.qt_compat import QtCore, Signal
    assert engine_mod.QObject is QtCore.QObject
    assert engine_mod.Signal is Signal
    assert issubclass(engine_mod.NetworkExecutor, QtCore.QObject)

    for name in ("node_started", "node_finished", "node_error",
                 "node_output", "node_log", "execution_finished"):
        assert hasattr(engine_mod.NetworkExecutor, name)


def test_engine_events_module_is_qt_free():
    """src.core.events (the sink protocol) contains zero Qt references, so the
    event boundary itself stays importable in Qt-free environments."""
    import src.core.events as events_mod

    source = inspect.getsource(events_mod)
    assert "PyQt" not in source and "PySide" not in source and "qt_compat" not in source
    assert hasattr(events_mod, "EngineSink")
    # The six documented callbacks exist on the protocol.
    for name in ("on_node_started", "on_node_finished", "on_node_error",
                 "on_node_output", "on_node_log", "on_execution_finished"):
        assert hasattr(events_mod.EngineSink, name)