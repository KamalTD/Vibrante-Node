"""R10-7 tests: ValidationSerializer (§53) — scene_validation/validation_serializer.py.

Behavior-pinning. Note: deserialize() returns {} on malformed input (NOT an
{"error": ...} envelope — differs from layout/shell). serialize() of a non-dict
passes the object through without adding a schema key.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.scene_validation.validation_serializer import (
    get_validation_serializer,
    reset_validation_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_validation_serializer_for_tests()
    yield
    reset_validation_serializer_for_tests()


class _Result:
    def to_dict(self):
        return {"status": "ok", "misses": 1}


def test_serialize_dict_prepends_schema_key_and_sorts():
    payload = json.loads(get_validation_serializer().serialize({"b": 1, "a": 2}))
    assert payload["_schema_version"] == "1.0.0"
    data_keys = [k for k in payload if k != "_schema_version"]
    assert data_keys == ["a", "b"]


def test_serialize_non_dict_passthrough_without_schema_key():
    assert get_validation_serializer().serialize("hello") == '"hello"'


def test_serialize_validation_and_review_use_to_dict():
    s = get_validation_serializer()
    assert json.loads(s.serialize_validation(_Result()))["status"] == "ok"
    assert json.loads(s.serialize_review(_Result()))["misses"] == 1


def test_round_trip_serialize_deserialize():
    s = get_validation_serializer()
    text = s.serialize({"pending": [1, 2]})
    assert s.deserialize(text)["pending"] == [1, 2]


def test_deserialize_malformed_returns_empty_not_error_dict():
    assert get_validation_serializer().deserialize("!!!bad") == {}


def test_schema_version_property():
    assert get_validation_serializer().schema_version == "1.0.0"