"""R10-3: Error-shape regression tests for geometry + retrieval list serializers.

Tests-only slice (approval-gated mandate; NO production changes). Pins the
ESTABLISHED error contracts of:

  src/runtime/assets/geometry/geometry_serializer.py::serialize_batch
  src/runtime/assets/vector_search/retrieval_serializer.py::serialize_list
  src/runtime/assets/vector_search/retrieval_serializer.py::deserialize_list

Contract findings (documented in REMEDIATION_PLAN.md §9.14 / §9.17, F3):
  - geometry.serialize_batch success payload = {"_schema_version", "items"};
    failure payload = {"error", "_schema_version"} WITHOUT "items" (latent
    KeyError risk for any future consumer doing payload["items"]).
  - retrieval.serialize_list success payload =
    {"__retrieval_schema_version__", "items"}; failure payload = {"error"}
    WITHOUT the schema key — diverging from serialize(), whose failure
    payload keeps the schema key (module-internal inconsistency).
  - retrieval.deserialize_list maps failure payloads AND malformed input to
    [] — indistinguishable from a legitimate empty result.

None of the above is an active defect today: neither method has an in-repo
consumer that indexes "items" or inspects the schema key (verified by
repo-wide grep — callers are limited to __init__ re-exports).
These tests assert the current behavior so any future change is flagged.
"""
from __future__ import annotations

import json

import pytest

from src.runtime.assets.geometry import (
    get_geometry_serializer,
    reset_geometry_serializer_for_tests,
)
from src.runtime.assets.vector_search import (
    get_retrieval_serializer,
    reset_retrieval_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset_singletons():
    reset_geometry_serializer_for_tests()
    reset_retrieval_serializer_for_tests()
    yield
    reset_geometry_serializer_for_tests()
    reset_retrieval_serializer_for_tests()


class _ToDict:
    """Minimal geometry-like object exposing to_dict() (contract path)."""

    def __init__(self, **data):
        self._data = data

    def to_dict(self) -> dict:
        return dict(self._data)


class TestGeometrySerializeBatch:
    def test_serialize_batch_success_shape(self):
        out = get_geometry_serializer().serialize_batch(
            [_ToDict(x=1), {"y": 2}]
        )
        payload = json.loads(out)
        assert payload["_schema_version"] == "1.0.0"
        assert payload["items"] == [{"x": 1}, {"y": 2}]

    def test_serialize_batch_empty_success(self):
        out = get_geometry_serializer().serialize_batch([])
        payload = json.loads(out)
        assert payload == {"_schema_version": "1.0.0", "items": []}

    def test_serialize_batch_failure_envelope_loses_items_key(self):
        # dict(5) raises TypeError inside the loop -> error envelope.
        # Established contract: failure payload has {"error", "_schema_version"}
        # but NOT "items" (latent KeyError risk for hypothetical consumers).
        out = get_geometry_serializer().serialize_batch([5])
        payload = json.loads(out)
        assert payload["_schema_version"] == "1.0.0"
        assert "error" in payload
        assert "items" not in payload

    def test_serialize_batch_malformed_input_is_error_envelope(self):
        out = get_geometry_serializer().serialize_batch(None)
        payload = json.loads(out)
        assert payload["_schema_version"] == "1.0.0"
        assert "error" in payload

    def test_serialize_batch_never_raises_for_bad_items(self):
        # Docstring contract: "Never raises". A non-serializable item must not
        # propagate — it returns an error envelope string instead.
        out = get_geometry_serializer().serialize_batch([object()])
        assert isinstance(out, str)
        assert json.loads(out)["error"]


class TestRetrievalSerializeListErrorContract:
    def test_serialize_list_success_shape(self):
        out = get_retrieval_serializer().serialize_list(
            [{"id": "a1", "nested": {"x": (1, 2)}}]
        )
        payload = json.loads(out)
        assert payload["__retrieval_schema_version__"] == "1.0.0"
        assert payload["items"] == [{"id": "a1", "nested": {"x": [1, 2]}}]

    def test_serialize_list_failure_envelope_omits_schema_key(self):
        # serialize_list(None) -> iteration TypeError -> {"error": ...} WITHOUT
        # the schema key. Contrast: serialize() failure keeps the schema key
        # (module-internal divergence, documented in §9.17).
        out = get_retrieval_serializer().serialize_list(None)
        payload = json.loads(out)
        assert "error" in payload
        assert "__retrieval_schema_version__" not in payload

    def test_deserialize_list_of_failure_payload_returns_empty(self):
        failure = get_retrieval_serializer().serialize_list(None)
        assert get_retrieval_serializer().deserialize_list(failure) == []

    def test_deserialize_list_empty_indistinguishable_from_error(self):
        s = get_retrieval_serializer()
        empty_success = '{"__retrieval_schema_version__": "1.0.0", "items": []}'
        assert s.deserialize_list(empty_success) == []
        assert s.deserialize_list(s.serialize_list(None)) == []
        # Both outcomes are [] — corruption/empty ambiguity is the contract.

    def test_deserialize_list_malformed_returns_empty(self):
        assert get_retrieval_serializer().deserialize_list("<<not json>>") == []
        assert get_retrieval_serializer().deserialize_list("[]") == []