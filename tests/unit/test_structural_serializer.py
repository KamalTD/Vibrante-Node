"""R10-7 tests: StructuralSerializer (Tier 10.3) — structure/structural_serializer.py.

Behavior-pinning. Notes: serialize_batch emits a flat JSON array (each item carries
its own _schema_version) — unlike geometry's wrapped batch. Never raises.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.structure.structural_serializer import (
    get_structural_serializer,
    reset_structural_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_structural_serializer_for_tests()
    yield
    reset_structural_serializer_for_tests()


class _Classification:
    def to_dict(self):
        return {"category": "support", "role": "column", "score": 0.9}


class _Stats:
    def summary(self):
        return {"count": 3}


def test_serialize_classification_round_trip():
    s = get_structural_serializer()
    text = s.serialize_classification(_Classification())
    payload = json.loads(text)
    assert payload["_schema_version"] == "1.0.0"
    assert s.deserialize_classification(text)["category"] == "support"


def test_serialize_review_adds_schema_version():
    payload = json.loads(get_structural_serializer().serialize_review(_Classification()))
    assert payload["_schema_version"] == "1.0.0"


def test_serialize_statistics_uses_summary_path():
    payload = json.loads(get_structural_serializer().serialize_statistics(_Stats()))
    assert payload == {"count": 3, "_schema_version": "1.0.0"}


def test_serialize_batch_builds_flat_list_with_schema_per_item():
    payload = json.loads(
        get_structural_serializer().serialize_batch([_Classification(), {"role": "beam"}])
    )
    assert isinstance(payload, list) and len(payload) == 2
    assert payload[0]["_schema_version"] == "1.0.0"
    assert all(isinstance(i, dict) for i in payload)


def test_serialize_batch_round_trip_via_deserialize_batch():
    s = get_structural_serializer()
    text = s.serialize_batch([_Classification()])
    restored = s.deserialize_batch(text)
    assert restored[0]["role"] == "column"


def test_serialize_batch_failure_returns_list_with_error_item():
    payload = json.loads(get_structural_serializer().serialize_batch([5]))
    assert isinstance(payload, list) and len(payload) == 1
    assert "error" in payload[0]
    assert payload[0]["_schema_version"] == "1.0.0"


def test_deserialize_batch_wraps_non_list_into_list():
    restored = get_structural_serializer().deserialize_batch('{"a": 1}')
    assert restored == [{"a": 1}]


def test_deserialize_classification_malformed_returns_error_dict():
    out = get_structural_serializer().deserialize_classification("bad json!!")
    assert isinstance(out, dict) and "error" in out


def test_deserialize_batch_malformed_returns_error_list():
    out = get_structural_serializer().deserialize_batch("!!bad")
    assert isinstance(out, list) and len(out) == 1 and "error" in out[0]