"""Shared test isolation for the process-global ``NodeRegistry`` (P6-R4).

``src/core/registry.py`` stores its tables as *class-level* dicts
(``_definitions``, ``_classes``, ``_source_paths``) plus a ``last_error``
string, so they are process-wide singletons. Many tests register synthetic nodes
-- directly into ``_classes``/``_definitions`` or via
``register_definition``/``register`` -- and previously relied on ad-hoc (and
sometimes missing) cleanup, letting that state leak into unrelated tests that
happen to share the same pytest process (CI runs one pytest process per shard,
and a shard mixes ``tests/unit`` and ``tests/integration`` files).

Two autouse fixtures restore the registry around every test:

* ``_isolate_node_registry`` (function scope) snapshots the four globals before
  each test and restores them afterwards. A test's registrations remain fully
  visible *within* the test (registration, persistence and singleton behaviour
  are unchanged, and production code is not modified), but can never leak out
  of it.

* ``_isolate_node_registry_module`` (module scope) additionally restores the
  registry at module boundaries. This covers registrations made by a module's
  own *module-scoped* autouse fixture (e.g. the bundled-node loaders in
  ``test_all_workflows.py``/``test_execution_preview.py``/... and the builtin +
  ``MemoryWriter`` registration in ``test_base_memory.py``), which the
  function-scoped snapshot intentionally preserves for the duration of that
  module. pytest sets a parent-conftest module fixture up before the test
  module's own module fixtures, so the pre-module baseline is captured and
  restored intact.

Placement: this lives at ``tests/conftest.py`` -- the lowest common ancestor of
every registry-mutating test -- rather than ``tests/unit/conftest.py`` so the
integration tests are covered too.
"""

import pytest

from src.core.registry import NodeRegistry

# The mutable class-level globals of NodeRegistry (see src/core/registry.py).
_REGISTRY_GLOBALS = ("_definitions", "_classes", "_source_paths")


def _snapshot_registry():
    """Return a restorable snapshot of NodeRegistry's process-global state."""
    return (
        {name: dict(getattr(NodeRegistry, name)) for name in _REGISTRY_GLOBALS},
        NodeRegistry.last_error,
    )


def _restore_registry(snapshot):
    """Restore NodeRegistry in place (clear + update) from ``snapshot``.

    ``clear`` + ``update`` keeps each registry dict object identical, so any
    caller that resolved ``NodeRegistry._classes`` etc. keeps working.
    """
    saved, saved_last_error = snapshot
    for name, values in saved.items():
        current = getattr(NodeRegistry, name)
        current.clear()
        current.update(values)
    NodeRegistry.last_error = saved_last_error


@pytest.fixture(autouse=True)
def _isolate_node_registry():
    """Restore the global NodeRegistry around every test (P6-R4)."""
    snapshot = _snapshot_registry()
    try:
        yield
    finally:
        _restore_registry(snapshot)


@pytest.fixture(scope="module", autouse=True)
def _isolate_node_registry_module():
    """Restore the global NodeRegistry at module boundaries (P6-R4)."""
    snapshot = _snapshot_registry()
    try:
        yield
    finally:
        _restore_registry(snapshot)
