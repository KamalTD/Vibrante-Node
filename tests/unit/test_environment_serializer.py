"""R10-7 tests: EnvironmentSerializer (§44) — environment/environment_serializer.py.

Pins DESIGN RULE 3 "Never raises": serialize errors return "{}", deserialize errors
return {}. Also pins: serialize() does NOT inject a schema-version key into the output
(get_schema_version() reports the version separately).
"""
from __future__ import annotations
import json
import pytest
from src.runtime.environment.environment_serializer import (
    get_environment_serializer,
    reset_environment_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_environment_serializer_for_tests()
    yield
    reset_environment_serializer_for_tests()


def test_serialize_sorted_and_parses():
    payload = json.loads(get_environment_serializer().serialize({"z": 1, "a": 2}))
    assert list(payload.keys()) == ["a", "z"]


def test_serialize_does_not_inject_schema_key():
    payload = json.loads(get_environment_serializer().serialize({"x": 1}))
    assert payload == {"x": 1}
    assert "_schema_version" not in payload
    assert "__schema_version__" not in payload


def test_serialize_failure_returns_empty_dict_string():
    d = {}
    d["self"] = d
    assert get_environment_serializer().serialize(d) == "{}"


def test_deserialize_round_trip():
    s = get_environment_serializer()
    assert s.deserialize(s.serialize({"env": "studio"})) == {"env": "studio"}


def test_deserialize_edge_inputs_return_empty():
    s = get_environment_serializer()
    assert s.deserialize("") == {}
    assert s.deserialize("[]") == {}
    assert s.deserialize("42") == {}
    assert s.deserialize("!!bad") == {}


def test_file_round_trip(tmp_path):
    s = get_environment_serializer()
    path = str(tmp_path / "env.json")
    assert s.serialize_to_file({"env": "lab"}, path) is True
    assert s.deserialize_from_file(path) == {"env": "lab"}


def test_file_failures_return_false_and_empty(tmp_path):
    s = get_environment_serializer()
    assert s.serialize_to_file({"a": 1}, str(tmp_path / "no" / "dir.json")) is False
    assert s.deserialize_from_file(str(tmp_path / "missing.json")) == {}