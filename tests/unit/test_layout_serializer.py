"""R10-7 tests: LayoutSerializer — layout/layout_serializer.py. Behavior-pinning only."""
from __future__ import annotations
import json
import pytest
from src.runtime.layout.layout_serializer import (
    get_layout_serializer,
    reset_layout_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_layout_serializer_for_tests()
    yield
    reset_layout_serializer_for_tests()


def test_serialize_dict_round_trip():
    s = get_layout_serializer()
    text = s.serialize({"zones": ["a"], "score": 0.7})
    payload = json.loads(text)
    assert payload["_schema_version"] == "1.0.0"
    assert s.deserialize(text)["zones"] == ["a"]


def test_serialize_plan_round_trip():
    s = get_layout_serializer()
    text = s.serialize_plan({"room": "office", "stage": 2})
    payload = json.loads(text)
    assert payload["_schema_version"] == "1.0.0"
    assert s.deserialize(text)["room"] == "office"


def test_serialize_debug_report_adds_schema_version():
    payload = json.loads(get_layout_serializer().serialize_debug_report({"errors": 0}))
    assert payload["_schema_version"] == "1.0.0"
    assert payload["errors"] == 0


def test_deserialize_malformed_returns_error_dict():
    out = get_layout_serializer().deserialize("not json{")
    assert isinstance(out, dict) and "error" in out


def test_serialize_failure_error_envelope_keeps_schema_key():
    d = {}
    d["self"] = d
    payload = json.loads(get_layout_serializer().serialize({"x": d}))
    assert "error" in payload
    assert payload["_schema_version"] == "1.0.0"


def test_serialize_plan_failure_envelope_omits_schema_key():
    p = {}
    p["self"] = p
    payload = json.loads(get_layout_serializer().serialize_plan(p))
    assert "error" in payload
    assert "_schema_version" not in payload