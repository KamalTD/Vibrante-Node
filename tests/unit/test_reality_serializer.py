"""R10-7 tests: RealitySerializer (§54) — reality/reality_serializer.py.

Pins the "schema_version" key spelling (NO underscore — F2 divergence family)
and the {"schema_version", "result", ...} envelope with {} coerce/return behavior.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.reality.reality_serializer import (
    get_reality_serializer,
    reset_reality_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_reality_serializer_for_tests()
    yield
    reset_reality_serializer_for_tests()


def test_serialize_wraps_result_with_schema_version():
    out = get_reality_serializer().serialize({"confidence": 0.85, "label": "reliable"})
    payload = json.loads(out)
    assert payload["schema_version"] == "1.0.0"  # note: no underscore (contract)
    assert payload["result"] == {"confidence": 0.85, "label": "reliable"}


def test_serialize_non_dict_result_coerced_to_empty():
    payload = json.loads(get_reality_serializer().serialize("not a dict"))
    assert payload["result"] == {}


def test_serialize_indent_parameter_respected():
    # Payload wrapper is {"schema_version", "result"}; the wrapper key sits at
    # depth 1, so indent=4 renders it with 4 spaces.
    out = get_reality_serializer().serialize({"a": 1}, indent=4)
    assert "\n    \"result\"" in out


def test_deserialize_round_trip_returns_result():
    s = get_reality_serializer()
    text = s.serialize({"items": 3})
    assert s.deserialize(text) == {"items": 3}


def test_deserialize_malformed_returns_empty():
    s = get_reality_serializer()
    assert s.deserialize("<<<") == {}
    assert s.deserialize("") == {}


def test_deserialize_non_dict_payload_or_result_returns_empty():
    s = get_reality_serializer()
    assert s.deserialize('{"result": [1, 2]}') == {}
    assert s.deserialize('[1, 2]') == {}


def test_serialize_failure_error_envelope_shape():
    d = {}
    d["self"] = d
    payload = json.loads(get_reality_serializer().serialize({"bad": d}))
    assert payload["schema_version"] == "1.0.0"
    assert payload["result"] == {}
    assert "serialization failed" in payload["error"]