"""P6-R4 -- focused proof that NodeRegistry mutations do not leak between tests.

The global ``NodeRegistry`` is a process-wide singleton (class-level dicts).
These tests deliberately mutate it and assert the mutation is *not* visible to a
later, unrelated test. That only holds because the autouse
``_isolate_node_registry`` fixture in ``tests/conftest.py`` snapshots and restores
the registry around every test.

Order is intentional: pytest runs the functions below in definition order, so
each ``test_*_did_not_leak`` runs immediately after the test that mutated the
registry, in the same process.
"""

from src.core.models import NodeDefinitionJSON, PortModel
from src.core.registry import NodeRegistry
from src.nodes.base import BaseNode

_PROBE_ID = "p6r4_isolation_probe_node"
_CLASS_ID = "p6r4_isolation_probe_class"

# node_ids registered elsewhere in the suite with no (or only partial) cleanup.
# None of these may be visible here when isolation is working.
_LEAKY_IDS = (
    "test_dynamic",   # tests/unit/test_registry.py
    "TestNode",       # tests/unit/test_core.py
    "ExecNode",       # tests/unit/test_core.py
    "MemoryWriter",   # tests/unit/test_base_memory.py
    "add_node",       # tests/integration/test_networked_execution.py
    "const_node",     # tests/integration/test_networked_execution.py
    "long_node",      # tests/integration/test_networked_execution.py
)


def _probe_definition() -> NodeDefinitionJSON:
    return NodeDefinitionJSON(
        node_id=_PROBE_ID,
        name="P6R4 Isolation Probe",
        category="Test",
        inputs=[PortModel(name="x", type="int", default=1)],
        outputs=[PortModel(name="y", type="int")],
        python_code=(
            "async def execute(self, inputs):\n"
            "    return {'y': (inputs.get('x') or 0) + 1}\n"
        ),
    )


def test_a_registration_is_visible_within_the_test():
    assert NodeRegistry.register_definition(_probe_definition()) is True
    assert NodeRegistry.get_class(_PROBE_ID) is not None
    assert NodeRegistry.get_definition(_PROBE_ID) is not None
    assert _PROBE_ID in NodeRegistry.list_node_ids()


def test_b_registration_did_not_leak_into_this_test():
    assert NodeRegistry.get_class(_PROBE_ID) is None
    assert NodeRegistry.get_definition(_PROBE_ID) is None
    assert _PROBE_ID not in NodeRegistry.list_node_ids()
    assert _PROBE_ID not in NodeRegistry.list_nodes()


def test_c_class_registration_is_visible_within_the_test():
    class _IsolationProbeClass(BaseNode):
        name = _CLASS_ID

    NodeRegistry.register(_IsolationProbeClass)
    assert NodeRegistry.get_class(_CLASS_ID) is _IsolationProbeClass
    assert _CLASS_ID in NodeRegistry.list_nodes()


def test_d_class_registration_did_not_leak():
    assert NodeRegistry.get_class(_CLASS_ID) is None
    assert _CLASS_ID not in NodeRegistry.list_nodes()


def test_e_no_synthetic_nodes_leaked_from_other_suites():
    leaked = [
        nid for nid in _LEAKY_IDS
        if NodeRegistry.get_class(nid) is not None
        or NodeRegistry.get_definition(nid) is not None
    ]
    assert leaked == [], (
        "Synthetic test node_ids leaked into the global registry: "
        f"{leaked}"
    )


def test_f_existing_registry_behaviour_unchanged():
    # Builtin registration semantics must remain untouched by the isolation
    # fixture: the mutation is fully observable inside this test...
    NodeRegistry.register_builtins()
    assert "Sequencer" in NodeRegistry.list_node_ids()
    assert NodeRegistry.get_class("Sequencer") is not None
    assert NodeRegistry.get_definition("Sequencer") is not None


def test_g_builtins_mutation_from_previous_test_did_not_leak():
    # ...and it is gone again for the next test.
    assert NodeRegistry.get_class("Sequencer") is None
    assert "Sequencer" not in NodeRegistry.list_node_ids()
