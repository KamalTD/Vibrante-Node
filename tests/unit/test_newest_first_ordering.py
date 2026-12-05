"""Newest-first ordering must not depend on clock resolution.

Several runtime stores timestamp records with ``time.time()`` and return them
"newest first" by sorting on that timestamp.  On machines with a coarse clock
(GitHub-hosted Windows runners tick every ~15.6 ms) two records written back to
back get the *same* timestamp, and a plain ``sort(reverse=True)`` keeps them in
insertion order — oldest first.  That broke PR #88 CI on Windows only
(test_project_memory::test_history_newest_first,
test_studio_knowledge::test_query_patterns_newest_first).

These tests freeze ``time.time`` in each module so every record has an
identical timestamp, which reproduces the Windows behaviour deterministically
on any OS, and assert that the most recently inserted record comes first.
"""

from __future__ import annotations

import pytest

FROZEN = 1_700_000_000.0


@pytest.fixture
def frozen_clock(monkeypatch):
    """Freeze time.time() inside the given module objects."""

    def _freeze(*modules):
        for mod in modules:
            monkeypatch.setattr(mod.time, "time", lambda: FROZEN)

    return _freeze


def test_project_memory_history_newest_first(frozen_clock):
    from src.runtime.studio import project_memory as pm

    frozen_clock(pm)
    mem = pm.ProjectMemory()
    for name in ("first", "second", "third"):
        mem.record_project_execution("p1", name, "committed", score=0.5)
    history = mem.get_project_history("p1", record_type="project_execution")
    assert [h["workflow"] for h in history] == ["third", "second", "first"]


def test_legacy_studio_knowledge_patterns_newest_first(frozen_clock):
    from src.runtime import studio_knowledge as sk_mod

    frozen_clock(sk_mod)
    sk_mod.reset_studio_knowledge_for_tests()
    try:
        sk = sk_mod.get_studio_knowledge()
        for intent in ("first", "second", "third"):
            sk.record_workflow_pattern(
                {"intent": intent, "outcome": "success", "op_count": 1, "dcc": "houdini"}
            )
        assert [p["intent"] for p in sk.query_patterns()] == ["third", "second", "first"]
    finally:
        sk_mod.reset_studio_knowledge_for_tests()


def test_studio_knowledge_db_patterns_newest_first(frozen_clock):
    from src.runtime.studio import studio_knowledge as sk_mod

    frozen_clock(sk_mod)
    db = sk_mod.StudioKnowledgeDB()
    for pid in ("first", "second", "third"):
        db.record_pattern(pid, "layout", "lab", "success")
    assert [p["pattern_id"] for p in db.get_studio_patterns()] == ["third", "second", "first"]


@pytest.mark.parametrize("backend_name", ["memory", "jsonl"])
def test_memory_backends_query_newest_first(backend_name, tmp_path):
    from src.runtime.storage import memory_backend as mb

    if backend_name == "memory":
        backend = mb.InMemoryBackend()
    else:
        backend = mb.JSONLBackend(str(tmp_path / "records.jsonl"))
    for name in ("first", "second", "third"):
        backend.insert("scene", {"record_type": "scene", "name": name, "timestamp": FROZEN})
    rows = backend.query("scene")
    assert [r["name"] for r in rows] == ["third", "second", "first"]


def test_real_timestamps_still_dominate_insertion_order():
    """Records with distinct timestamps are ordered by time, not insertion."""
    from src.runtime.storage import memory_backend as mb

    backend = mb.InMemoryBackend()
    backend.insert("scene", {"record_type": "scene", "name": "newer", "timestamp": FROZEN + 10})
    backend.insert("scene", {"record_type": "scene", "name": "older", "timestamp": FROZEN})
    assert [r["name"] for r in backend.query("scene")] == ["newer", "older"]
