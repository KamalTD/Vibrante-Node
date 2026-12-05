"""R10-7 tests: GeometrySerializer (Tier 9.7) — assets/geometry/geometry_serializer.py.

Complements tests/unit/test_serializer_error_shapes.py (which pins serialize_batch
error shapes, F3). This file covers metrics/analysis/review serializers, round trips,
malformed deserialization, and failure envelopes.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.assets.geometry.geometry_serializer import (
    get_geometry_serializer,
    reset_geometry_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_geometry_serializer_for_tests()
    yield
    reset_geometry_serializer_for_tests()


class _Metrics:
    def to_dict(self):
        return {"width": 1.2, "height": 2.4}


def test_serialize_metrics_adds_schema_version():
    payload = json.loads(get_geometry_serializer().serialize_metrics(_Metrics()))
    assert payload["_schema_version"] == "1.0.0"
    assert payload["width"] == 1.2


def test_serialize_analysis_and_review_round_trip():
    s = get_geometry_serializer()
    a = s.serialize_analysis(_Metrics())
    r = s.serialize_review(_Metrics())
    assert json.loads(a)["_schema_version"] == "1.0.0"
    assert s.deserialize_metrics(a)["height"] == 2.4
    assert s.deserialize_review(r)["width"] == 1.2


def test_deserialize_metrics_malformed_returns_error_dict():
    out = get_geometry_serializer().deserialize_metrics("bad!!")
    assert isinstance(out, dict) and "error" in out


def test_deserialize_review_malformed_returns_error_dict():
    out = get_geometry_serializer().deserialize_review("bad!!")
    assert isinstance(out, dict) and "error" in out


def test_serialize_failure_returns_error_envelope_with_schema_key():
    payload = json.loads(get_geometry_serializer().serialize_metrics(5))  # dict(5) -> TypeError
    assert "error" in payload
    assert payload["_schema_version"] == "1.0.0"


def test_schema_version_property():
    assert get_geometry_serializer().schema_version == "1.0.0"