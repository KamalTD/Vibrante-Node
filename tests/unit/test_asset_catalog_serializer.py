"""R10-7 tests: AssetCatalogSerializer (Tier 12.7) — assets/semantic/asset_catalog_serializer.py.

Behavior-pinning. Notes: catalog schema key is "__catalog_schema_version__"; failure
envelopes keep the key (unlike retrieval's list failure); serialize_catalog yields a
{"__catalog_schema_version__", "entries"} payload; serialize_entry has no wrapper.
"""
from __future__ import annotations
import json
from uuid import uuid4
import pytest
from src.runtime.assets.semantic.asset_catalog_serializer import (
    get_asset_catalog_serializer,
    reset_asset_catalog_serializer_for_tests,
)


@pytest.fixture(autouse=True)
def _reset():
    reset_asset_catalog_serializer_for_tests()
    yield
    reset_asset_catalog_serializer_for_tests()


def test_serialize_catalog_wraps_entries_with_schema_key():
    entries = [{"id": "e1", "tags": ("hero", "rig")}]
    payload = json.loads(get_asset_catalog_serializer().serialize_catalog(entries))
    assert payload["__catalog_schema_version__"] == "1.0.0"
    assert payload["entries"] == [{"id": "e1", "tags": ["hero", "rig"]}]


def test_serialize_catalog_round_trip():
    s = get_asset_catalog_serializer()
    entries = [{"id": "e1", "meta": {"dept": "fx"}}]
    assert s.deserialize_catalog(s.serialize_catalog(entries)) == entries


def test_serialize_catalog_normalizes_non_json_values_to_strings():
    uid = uuid4()
    payload = json.loads(
        get_asset_catalog_serializer().serialize_catalog([{"id": "e1", "uuid": uid}])
    )
    assert payload["entries"][0]["uuid"] == str(uid)


def test_serialize_catalog_failure_envelope_keeps_schema_key():
    payload = json.loads(get_asset_catalog_serializer().serialize_catalog(None))
    assert "error" in payload
    assert payload["__catalog_schema_version__"] == "1.0.0"


def test_deserialize_catalog_malformed_or_non_dict_returns_empty():
    s = get_asset_catalog_serializer()
    assert s.deserialize_catalog("!!bad") == []
    assert s.deserialize_catalog("[]") == []
    assert s.deserialize_catalog('{"entries": null}') == []


def test_serialize_entry_round_trip_without_schema_wrapper():
    s = get_asset_catalog_serializer()
    entry = {"id": "e1", "pos": (1, 2)}
    text = s.serialize_entry(entry)
    assert json.loads(text) == {"id": "e1", "pos": [1, 2]}
    assert "_schema_version" not in json.loads(text)
    assert s.deserialize_entry(text) == {"id": "e1", "pos": [1, 2]}


def test_deserialize_entry_malformed_or_non_dict_returns_empty():
    s = get_asset_catalog_serializer()
    assert s.deserialize_entry("!!bad") == {}
    assert s.deserialize_entry("[1, 2]") == {}