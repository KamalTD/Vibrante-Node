"""R10-7 tests: ShellSerializer (Tier 10.4) — environment_shell/shell_serializer.py.

Behavior-pinning only (established contracts, §9.14 F2 cluster). No production changes.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.environment_shell.shell_serializer import (
    get_shell_serializer,
    reset_shell_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_shell_serializer_for_tests()
    yield
    reset_shell_serializer_for_tests()


class _ToDict:
    def to_dict(self):
        return {"mode": "shell_locked", "material": "concrete"}


def test_serialize_dict_adds_schema_version_and_sorts():
    out = get_shell_serializer().serialize({"z": 1, "a": 2})
    payload = json.loads(out)
    assert payload["_schema_version"] == "1.0.0"
    keys = [k for k in payload if k != "_schema_version"]
    assert keys == sorted(keys)


def test_serialize_to_dict_object_path():
    payload = json.loads(get_shell_serializer().serialize(_ToDict()))
    assert payload["mode"] == "shell_locked"
    assert payload["_schema_version"] == "1.0.0"


def test_serialize_non_dict_non_object_uses_value_wrapper():
    payload = json.loads(get_shell_serializer().serialize(42))
    assert payload == {"value": "42", "_schema_version": "1.0.0"}


def test_round_trip_serialize_deserialize():
    s = get_shell_serializer()
    restored = s.deserialize(s.serialize({"lights": ["k1"], "shell": {"mat": "x"}}))
    assert restored["lights"] == ["k1"]
    assert restored["_schema_version"] == "1.0.0"


def test_deserialize_malformed_returns_error_dict():
    out = get_shell_serializer().deserialize("<<< not json")
    assert isinstance(out, dict)
    assert "error" in out


def test_serialize_failure_returns_error_envelope_with_schema_key():
    d = {}
    d["self"] = d  # circular reference -> json.dumps ValueError
    payload = json.loads(get_shell_serializer().serialize({"bad": d}))
    assert "error" in payload
    assert payload["_schema_version"] == "1.0.0"