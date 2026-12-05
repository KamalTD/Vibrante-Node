"""R10-7 tests: IdentitySerializer (Tier 14.4.5) — asset_identity/identity_serializer.py.

Behavior-pinning using the real IdentityAuditResult / IdentityReviewResult dataclasses.
"""
from __future__ import annotations
import json
import pytest
from src.runtime.asset_identity.asset_identity_auditor import IdentityAuditResult
from src.runtime.asset_identity.identity_review import IdentityReviewResult
from src.runtime.asset_identity.identity_serializer import (
    get_identity_serializer,
    reset_identity_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_identity_serializer_for_tests()
    yield
    reset_identity_serializer_for_tests()


def test_serialize_audit_adds_schema_version():
    payload = json.loads(
        get_identity_serializer().serialize_audit(
            IdentityAuditResult(total_assets=3, resolved_assets=2, ok=False)
        )
    )
    assert payload["_schema_version"] == "1.0.0"
    assert payload["total_assets"] == 3
    assert payload["ok"] is False


def test_serialize_audit_round_trip():
    s = get_identity_serializer()
    text = s.serialize_audit(IdentityAuditResult())
    restored = s.deserialize_audit(text)
    assert restored["_schema_version"] == "1.0.0"
    assert restored["records"] == []
    assert restored["production_ready"] is False


def test_serialize_review_adds_schema_version():
    payload = json.loads(
        get_identity_serializer().serialize_review(
            IdentityReviewResult(overall_score=0.82, grade="B", production_ready=True)
        )
    )
    assert payload["_schema_version"] == "1.0.0"
    assert payload["grade"] == "B"
    assert payload["production_ready"] is True


def test_serialize_failure_returns_error_envelope_with_schema_key():
    class NoToDict:
        pass

    payload = json.loads(get_identity_serializer().serialize_audit(NoToDict()))
    assert "error" in payload
    assert payload["_schema_version"] == "1.0.0"


def test_deserialize_audit_malformed_returns_empty():
    assert get_identity_serializer().deserialize_audit("bad{{{") == {}