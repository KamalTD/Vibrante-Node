"""R10-7 tests: AssetSuitabilitySerializer (§45) — assets/suitability/asset_suitability_serializer.py.

Behavior-pinning. Notes: serialize()/deserialize() error envelopes keep "_schema_version",
while serialize_report() failure envelopes omit it (same pattern as layout).
"""
from __future__ import annotations
import json
import pytest
from src.runtime.assets.suitability.asset_suitability_serializer import (
    get_asset_suitability_serializer,
    reset_asset_suitability_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_asset_suitability_serializer_for_tests()
    yield
    reset_asset_suitability_serializer_for_tests()


class _Ranked:
    def to_dict(self):
        return {"asset_id": "a1", "rank": 1}


def test_serialize_dict_adds_schema_version():
    payload = json.loads(
        get_asset_suitability_serializer().serialize({"asset_id": "a1", "score": 0.9})
    )
    assert payload["_schema_version"] == "1.0.0"
    assert payload["score"] == 0.9


def test_serialize_to_dict_object_path():
    payload = json.loads(get_asset_suitability_serializer().serialize(_Ranked()))
    assert payload == {"asset_id": "a1", "rank": 1, "_schema_version": "1.0.0"}


def test_round_trip_serialize_deserialize():
    s = get_asset_suitability_serializer()
    text = s.serialize({"asset_id": "a1", "reasons": ["cheap"]})
    restored = s.deserialize(text)
    assert restored["reasons"] == ["cheap"]
    assert restored["_schema_version"] == "1.0.0"


def test_deserialize_malformed_returns_error_dict():
    out = get_asset_suitability_serializer().deserialize("bad!!")
    assert isinstance(out, dict) and "error" in out


def test_serialize_report_adds_schema_version_round_trip():
    s = get_asset_suitability_serializer()
    text = s.serialize_report({"selected": ["a1"], "total": 3})
    payload = json.loads(text)
    assert payload["_schema_version"] == "1.0.0"
    assert s.deserialize(text)["selected"] == ["a1"]


def test_serialize_failure_error_envelope_keeps_schema_key():
    d = {}
    d["self"] = d
    payload = json.loads(get_asset_suitability_serializer().serialize({"x": d}))
    assert "error" in payload
    assert payload["_schema_version"] == "1.0.0"


def test_serialize_report_failure_envelope_omits_schema_key():
    p = {}
    p["self"] = p
    payload = json.loads(get_asset_suitability_serializer().serialize_report(p))
    assert "error" in payload
    assert "_schema_version" not in payload