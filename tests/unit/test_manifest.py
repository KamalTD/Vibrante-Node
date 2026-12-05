"""P7-B4.10 -- unit tests for the standalone manifest module.

Scope: ``src/core/manifest.py`` only. These tests exercise parsing, discovery,
environment expansion, key validation, classification, and the explicit
recording of unresolved owner decisions (``U-x``). They do NOT touch the
registry or perform SHA-256 file verification -- both belong to separately
authorized tasks.

Everything here is self-contained under ``tmp_path``; no repository files are
written. Unresolved cases are asserted to be *reported*, never assigned invented
semantics.
"""

import ast
import json
import os
from pathlib import Path

import pytest

from src.core import manifest as m

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HEX_A = "aa" * 32
_HEX_B = "bb" * 32


def _write_manifest(directory: Path, obj) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / m.MANIFEST_NAME
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _write_raw(directory: Path, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / m.MANIFEST_NAME
    path.write_text(text, encoding="utf-8")
    return path


def _codes(result) -> set:
    return {issue.code for issue in result.issues}


# ---------------------------------------------------------------------------
# Discovery and basic parsing
# ---------------------------------------------------------------------------


def test_find_manifest_absent(tmp_path):
    assert m.find_manifest(str(tmp_path)) is None
    result = m.load_manifest(str(tmp_path))
    assert result.status == m.STATUS_ABSENT
    assert result.info is None
    assert not result.usable_for_integrity


def test_valid_manifest_parses(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "algorithm": "sha256",
            "min_core_version": "0.0.0",
            "tags": ["demo"],
            "integrity": {
                "algorithm": "sha256",
                "files": {"a.json": _HEX_A, "sub/b.json": _HEX_B},
                "signature": None,
            },
        },
    )
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert result.ok
    assert result.usable_for_integrity
    info = result.info
    assert info.schema_version == 1
    assert info.algorithm == "sha256"
    assert info.min_core_version == "0.0.0"
    assert info.tags == ("demo",)
    assert info.integrity.files["a.json"] == _HEX_A
    assert info.integrity.files["sub/b.json"] == _HEX_B


def test_missing_schema_version_is_malformed(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"integrity": {"files": {}}})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_MALFORMED
    assert "missing_schema_version" in _codes(result)


@pytest.mark.parametrize("value", ["1", 0, -3, 1.5, True, None, [1]])
def test_invalid_schema_version_is_malformed(tmp_path, value):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": value})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_MALFORMED
    assert "invalid_schema_version" in _codes(result)


def test_unsupported_schema_version(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": m.SCHEMA_VERSION + 1})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_UNSUPPORTED
    assert "unsupported_schema_version" in _codes(result)


def test_malformed_json(tmp_path):
    directory = tmp_path / "pack"
    _write_raw(directory, "{ this is not json ")
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_MALFORMED
    assert "malformed_json" in _codes(result)


def test_root_not_object(tmp_path):
    directory = tmp_path / "pack"
    _write_raw(directory, "[1, 2, 3]")
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_MALFORMED
    assert "not_an_object" in _codes(result)


def test_malformed_records_unresolved_U1(tmp_path):
    directory = tmp_path / "pack"
    _write_raw(directory, "{ bad ")
    result = m.load_manifest(str(directory))
    unresolved = {issue.unresolved for issue in result.issues}
    assert "U-1" in unresolved


def test_unreadable_is_reported_not_raised(tmp_path, monkeypatch):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1})

    real_open = open

    def _deny(file, *args, **kwargs):
        if str(file).endswith(m.MANIFEST_NAME):
            raise PermissionError("denied by test")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", _deny)
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_UNREADABLE
    assert "unreadable" in _codes(result)
    assert result.info is None


def test_manifest_directory_in_place_is_absent(tmp_path):
    # ``find_manifest`` only accepts a real file, so a directory occupying the
    # manifest name reads as "no manifest" rather than an error.
    directory = tmp_path / "pack"
    directory.mkdir()
    (directory / m.MANIFEST_NAME).mkdir()
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_ABSENT
    assert not result.usable_for_integrity


# ---------------------------------------------------------------------------
# Duplicate JSON keys
# ---------------------------------------------------------------------------


def test_duplicate_json_keys_warn_and_last_wins(tmp_path):
    directory = tmp_path / "pack"
    text = (
        '{"schema_version": 1, "integrity": {"files": {'
        f'"a.json": "{_HEX_A}", "a.json": "{_HEX_B}"'
        "}}}"
    )
    _write_raw(directory, text)
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert "duplicate_key" in _codes(result)
    # Last occurrence wins.
    assert result.info.integrity.files["a.json"] == _HEX_B
    # Beyond warn+last-wins the behavior is unresolved (U-7).
    assert any(issue.unresolved == "U-7" for issue in result.issues)


# ---------------------------------------------------------------------------
# Size boundary (E3-D15)
# ---------------------------------------------------------------------------


def test_size_exactly_limit_is_ok(tmp_path):
    directory = tmp_path / "pack"
    base = json.dumps({"schema_version": 1})
    text = base + (" " * (m.MAX_MANIFEST_BYTES - len(base)))
    assert len(text) == m.MAX_MANIFEST_BYTES
    _write_raw(directory, text)
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK


def test_oversized_manifest_is_invalid(tmp_path):
    directory = tmp_path / "pack"
    base = json.dumps({"schema_version": 1})
    text = base + (" " * (m.MAX_MANIFEST_BYTES + 1 - len(base)))
    assert len(text) == m.MAX_MANIFEST_BYTES + 1
    _write_raw(directory, text)
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OVERSIZED
    assert not result.usable_for_integrity


# ---------------------------------------------------------------------------
# Hash normalization / validation
# ---------------------------------------------------------------------------


def test_hash_normalized_to_lowercase(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"a.json": _HEX_A.upper()}}},
    )
    result = m.load_manifest(str(directory))
    assert result.info.integrity.files["a.json"] == _HEX_A


def test_invalid_hash_syntax(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {
                "files": {
                    "short.json": "abc",
                    "nonalnum.json": "zz" * 32,
                    "notstr.json": 12345,
                }
            },
        },
    )
    result = m.load_manifest(str(directory))
    assert "invalid_hash" in _codes(result)
    assert result.info.integrity.files == {}


def test_normalize_hash_helper():
    assert m.normalize_hash(_HEX_A.upper()) == _HEX_A
    assert m.normalize_hash("abc") is None
    assert m.normalize_hash(None) is None
    assert m.normalize_hash(123) is None


# ---------------------------------------------------------------------------
# Key validation / traversal / absolute / drive / UNC / symlink escape
# ---------------------------------------------------------------------------


def test_validate_key_relative_and_nested():
    assert m.validate_key("a.json").normalized == "a.json"
    assert m.validate_key("sub/dir/b.json").normalized == "sub/dir/b.json"
    # In-tree traversal normalizes cleanly.
    assert m.validate_key("a/../b.json").normalized == "b.json"
    assert m.validate_key("sub//b.json").normalized == "sub/b.json"


@pytest.mark.parametrize(
    "key,reason",
    [
        ("", "empty"),
        ("/etc/passwd", "absolute"),
        ("//host/share/x.json", "unc"),
        ("C:/x.json", "drive"),
        ("c:relative.json", "drive"),
        ("../escape.json", "traversal"),
        ("a/../../escape.json", "traversal"),
    ],
)
def test_integrity_key_rejections(key, reason):
    kv = m.validate_key(key)
    assert kv.normalized is None
    assert kv.reason == reason


def test_rejected_keys_surface_specific_codes(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {
                "files": {
                    "/abs.json": _HEX_A,
                    "C:/drive.json": _HEX_A,
                    "//unc/share.json": _HEX_A,
                    "../escape.json": _HEX_A,
                }
            },
        },
    )
    result = m.load_manifest(str(directory))
    codes = _codes(result)
    assert {"absolute_key", "drive_key", "unc_key", "traversal_key"} <= codes
    assert result.info.integrity.files == {}


def test_symlink_escape_rejected_native(tmp_path):
    # Native filesystem integration test: only runs where symlinks can be
    # created (skipped otherwise). The deterministic coverage of the same
    # containment branch lives in test_containment_escape_rejected_deterministic.
    manifest_dir = tmp_path / "pack"
    manifest_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.json").write_text("{}", encoding="utf-8")

    link = manifest_dir / "link.json"
    try:
        os.symlink(outside / "secret.json", link)
    except (OSError, NotImplementedError):
        pytest.skip("native symlinks unavailable on this platform/account")

    _write_manifest(
        manifest_dir,
        {"schema_version": 1, "integrity": {"files": {"link.json": _HEX_A}}},
    )
    result = m.load_manifest(str(manifest_dir))
    assert "symlink_escape" in _codes(result)
    assert "link.json" not in result.info.integrity.files


def test_containment_escape_rejected_deterministic(tmp_path, monkeypatch):
    # Deterministically exercise the real containment decision (``is_within``)
    # by simulating a target that resolves outside the manifest directory.
    # This does not weaken or bypass the production check -- only ``realpath``
    # is substituted, exactly as a symlink/junction would resolve.
    manifest_dir = tmp_path / "pack"
    manifest_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_target = str(outside / "link.json")

    real_realpath = os.path.realpath

    def fake_realpath(path, *args, **kwargs):
        if os.path.basename(str(path)) == "link.json":
            return outside_target
        return real_realpath(path, *args, **kwargs)

    monkeypatch.setattr(os.path, "realpath", fake_realpath)
    _write_manifest(
        manifest_dir,
        {"schema_version": 1, "integrity": {"files": {"link.json": _HEX_A}}},
    )
    result = m.load_manifest(str(manifest_dir))
    assert "symlink_escape" in _codes(result)
    assert "link.json" not in result.info.integrity.files


def test_resolve_integrity_key_within(tmp_path):
    manifest_dir = tmp_path / "pack"
    manifest_dir.mkdir()
    res = m.resolve_integrity_key("sub/a.json", str(manifest_dir))
    assert res.within
    assert res.normalized == "sub/a.json"


def test_is_within(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    assert m.is_within(str(base), str(base / "child" / "x.json"))
    assert not m.is_within(str(base), str(tmp_path / "other" / "x.json"))


# ---------------------------------------------------------------------------
# Environment expansion (E3-D14)
# ---------------------------------------------------------------------------


def test_expand_braced_and_dollar():
    env = {"NODES": "/opt/nodes"}
    assert m.expand_env("${NODES}/a.json", env=env, platform="nt").value == "/opt/nodes/a.json"
    assert m.expand_env("$NODES/a.json", env=env, platform="posix").value == "/opt/nodes/a.json"


def test_expand_percent_windows_only():
    env = {"NODES": "C:\\nodes"}
    win = m.expand_env("%NODES%\\a.json", env=env, platform="nt")
    assert win.value == "C:\\nodes\\a.json"
    posix = m.expand_env("%NODES%/a.json", env=env, platform="posix")
    assert posix.value == "%NODES%/a.json"
    assert not posix.has_unresolved


def test_expand_undefined_is_unresolved():
    result = m.expand_env("${MISSING}/a.json", env={}, platform="nt")
    assert result.has_unresolved
    assert "MISSING" in result.unresolved
    assert result.value == "${MISSING}/a.json"


def test_expand_malformed_is_reported():
    assert m.expand_env("${NODES/a.json", env={"NODES": "x"}, platform="nt").malformed
    assert m.expand_env("%NODES/a.json", env={"NODES": "x"}, platform="nt").malformed
    assert m.expand_env("${}/a.json", env={}, platform="nt").malformed


def test_expand_dollar_dollar_is_literal():
    result = m.expand_env("$$NODES/a.json", env={"NODES": "x"}, platform="nt")
    assert result.value == "$NODES/a.json"
    assert not result.has_unresolved


def test_expand_dollar_dollar_combo_is_literal():
    # `$$x` is a literal `$x`; a subsequent real variable is still resolved.
    result = m.expand_env("$$x/${OK}", env={"OK": "y"}, platform="nt")
    assert result.value == "$x/y"
    assert not result.has_unresolved


def test_resolve_path_skips_unresolved():
    normalized, expansion = m.resolve_path("${MISSING}/a.json", None, env={}, platform="nt")
    assert normalized is None
    assert expansion.has_unresolved


def test_resolve_path_expands_before_normalize():
    normalized, expansion = m.resolve_path(
        "${ROOT}/sub/../a.json", None, env={"ROOT": "/opt/nodes"}, platform="posix"
    )
    assert not expansion.has_unresolved
    assert normalized == os.path.normpath("/opt/nodes/a.json")


# ---------------------------------------------------------------------------
# Environment expansion applied during manifest loading (E3-D14 in the pipeline)
# ---------------------------------------------------------------------------


def _manifest_with_file_key(key: str, digest: str = _HEX_A) -> dict:
    return {"schema_version": 1, "integrity": {"files": {key: digest}}}


def test_manifest_key_braced_expansion(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${ROOT}/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="nt")
    assert not result.issues
    assert result.info.integrity.files == {"sub/a.json": _HEX_A}


def test_manifest_key_dollar_expansion(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("$ROOT/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="posix")
    assert result.info.integrity.files == {"sub/a.json": _HEX_A}


def test_manifest_key_percent_expansion_windows(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("%ROOT%/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="nt")
    assert result.info.integrity.files == {"sub/a.json": _HEX_A}


def test_manifest_key_percent_literal_on_posix(tmp_path):
    # %VAR% is not variable syntax off Windows, so it stays a literal path.
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("%ROOT%/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="posix")
    assert "unresolved_env_var" not in _codes(result)
    assert result.info.integrity.files == {"%ROOT%/a.json": _HEX_A}


def test_manifest_key_undefined_var_skipped(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${MISSING}/a.json"))
    result = m.load_manifest(str(directory), env={}, platform="nt")
    assert "unresolved_env_var" in _codes(result)
    # Never accepted as a literal path.
    assert result.info.integrity.files == {}


def test_manifest_key_malformed_expr_skipped(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${ROOT/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="nt")
    assert "malformed_env_expr" in _codes(result)
    assert result.info.integrity.files == {}


def test_manifest_key_dollar_dollar_literal(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("$$ROOT/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "sub"}, platform="nt")
    assert result.info.integrity.files == {"$ROOT/a.json": _HEX_A}


def test_manifest_key_absolute_after_expansion_rejected(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${ROOT}/a.json"))
    result = m.load_manifest(str(directory), env={"ROOT": "/etc"}, platform="posix")
    assert "absolute_key" in _codes(result)
    assert result.info.integrity.files == {}


def test_manifest_key_traversal_after_expansion_rejected(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${UP}/escape.json"))
    result = m.load_manifest(str(directory), env={"UP": ".."}, platform="nt")
    assert "traversal_key" in _codes(result)
    assert result.info.integrity.files == {}


def test_manifest_key_expansion_and_distinct_keys(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"${A}/x.json": _HEX_A, "b.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), env={"A": "a"}, platform="nt")
    assert result.info.integrity.files == {"a/x.json": _HEX_A, "b.json": _HEX_B}


def test_manifest_key_post_expansion_collision_is_unresolved(tmp_path):
    # Two distinct raw keys collapse to one normalized key after expansion; the
    # winner is an unresolved owner decision, reported rather than invented.
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"${A}/x.json": _HEX_A, "${B}/x.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), env={"A": "sub", "B": "sub"}, platform="nt")
    assert "expansion_key_collision" in _codes(result)
    assert any(i.unresolved == m.EXP_COLLISION_CODE for i in result.issues)
    assert result.info.integrity.files == {"sub/x.json": _HEX_A}
    # R4: unresolved expansion collision is not usable; status stays OK.
    assert result.status == m.STATUS_OK
    assert result.info.integrity_usable is False
    assert result.usable_for_integrity is False


def test_manifest_expansion_collision_code_documented():
    assert m.EXP_COLLISION_CODE in m.UNRESOLVED_DECISIONS


# ---------------------------------------------------------------------------
# Malformed-schema U-1 labeling consistency
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "obj,expected_code",
    [
        ({"integrity": {"files": {}}}, "missing_schema_version"),
        ({"schema_version": 0}, "invalid_schema_version"),
        ({"schema_version": m.SCHEMA_VERSION + 1}, "unsupported_schema_version"),
    ],
)
def test_schema_outcomes_mark_unresolved_U1(tmp_path, obj, expected_code):
    directory = tmp_path / "pack"
    _write_manifest(directory, obj)
    result = m.load_manifest(str(directory))
    assert expected_code in _codes(result)
    assert any(i.unresolved == "U-1" for i in result.issues)


# ---------------------------------------------------------------------------
# Case-insensitive matching / collisions (E3-D13)
# ---------------------------------------------------------------------------


def test_case_collisions_reported_on_windows():
    collisions = m.detect_case_collisions(["A.json", "a.json"], platform="nt")
    assert ("A.json", "a.json") in collisions


def test_case_collisions_none_on_posix():
    assert m.detect_case_collisions(["A.json", "a.json"], platform="posix") == []


def test_manifest_case_collision_issue(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), platform="nt")
    assert "case_collision" in _codes(result)
    assert any(issue.unresolved == "U-6" for issue in result.issues)


def test_case_collision_detected_after_normalization(tmp_path):
    # M2: A/./b.json normalizes to A/b.json, which folds to a/b.json on Windows.
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {"files": {"A/./b.json": _HEX_A, "a/b.json": _HEX_B}},
        },
    )
    result = m.load_manifest(str(directory), platform="nt")
    assert "case_collision" in _codes(result)
    assert any(issue.unresolved == "U-6" for issue in result.issues)
    # Both normalized entries are retained; no winner is silently chosen.
    assert result.info.integrity.files == {"A/b.json": _HEX_A, "a/b.json": _HEX_B}
    # R4: an unresolved collision is not usable, but the manifest is still
    # syntactically OK (status is kept separate from usability).
    assert result.status == m.STATUS_OK
    assert result.info.integrity_usable is False
    assert result.usable_for_integrity is False


def test_case_collision_after_normalization_none_on_posix(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {"files": {"A/./b.json": _HEX_A, "a/b.json": _HEX_B}},
        },
    )
    result = m.load_manifest(str(directory), platform="posix")
    assert "case_collision" not in _codes(result)


def test_normalization_collision_does_not_bypass_containment(tmp_path):
    # M2 must not weaken path security: unsafe keys are still rejected even when
    # a case collision is present.
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {
                "files": {
                    "A/./b.json": _HEX_A,
                    "a/b.json": _HEX_B,
                    "/abs.json": _HEX_A,
                    "../escape.json": _HEX_A,
                }
            },
        },
    )
    result = m.load_manifest(str(directory), platform="nt")
    codes = _codes(result)
    assert "case_collision" in codes
    assert {"absolute_key", "traversal_key"} <= codes
    assert result.info.integrity.files == {"A/b.json": _HEX_A, "a/b.json": _HEX_B}


# ---------------------------------------------------------------------------
# Empty integrity map usability (M3)
# ---------------------------------------------------------------------------


def test_empty_integrity_map_is_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "integrity": {"files": {}}})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert "empty_integrity_map" in _codes(result)
    assert result.info.integrity is not None
    assert result.info.integrity.files == {}
    assert result.info.integrity_usable is False
    assert result.usable_for_integrity is False


def test_map_emptied_by_skips_is_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${MISSING}/a.json"))
    result = m.load_manifest(str(directory), env={}, platform="nt")
    assert "unresolved_env_var" in _codes(result)
    assert result.info.integrity.files == {}
    assert result.usable_for_integrity is False
    assert "empty_integrity_map" in _codes(result)


def test_nonempty_integrity_map_is_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("a.json"))
    result = m.load_manifest(str(directory))
    assert result.info.integrity_usable is True
    assert result.usable_for_integrity is True
    assert "empty_integrity_map" not in _codes(result)


def test_noncolliding_multi_key_map_is_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {"files": {"a.json": _HEX_A, "sub/b.json": _HEX_B}},
        },
    )
    result = m.load_manifest(str(directory), platform="nt")
    assert _codes(result) == set()
    assert result.usable_for_integrity is True


# ---------------------------------------------------------------------------
# R4: unresolved collisions gate integrity usability
# ---------------------------------------------------------------------------


def test_case_collision_map_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), platform="nt")
    assert result.status == m.STATUS_OK
    assert "case_collision" in _codes(result)
    assert result.usable_for_integrity is False


def test_case_collision_map_usable_on_posix(tmp_path):
    # Distinct-case names are distinct files on POSIX, so the map stays usable.
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), platform="posix")
    assert "case_collision" not in _codes(result)
    assert result.usable_for_integrity is True


def test_expansion_collision_map_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"${A}/x.json": _HEX_A, "${B}/x.json": _HEX_B}}},
    )
    result = m.load_manifest(str(directory), env={"A": "s", "B": "s"}, platform="nt")
    assert result.status == m.STATUS_OK
    assert "expansion_key_collision" in _codes(result)
    assert result.usable_for_integrity is False


def test_empty_map_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "integrity": {"files": {}}})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert "empty_integrity_map" in _codes(result)
    assert result.usable_for_integrity is False


def test_fully_skipped_map_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, _manifest_with_file_key("${MISSING}/a.json"))
    result = m.load_manifest(str(directory), env={}, platform="nt")
    assert result.status == m.STATUS_OK
    assert result.usable_for_integrity is False
    assert "empty_integrity_map" in _codes(result)


def test_collision_markers_distinguish_u6_and_exp_collision(tmp_path):
    # Diagnostics stay deterministic and the numbered U-decision is not conflated
    # with the non-numbered EXP-COLLISION identifier.
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}}},
    )
    case = m.load_manifest(str(directory), platform="nt")
    case_issue = next(i for i in case.issues if i.code == "case_collision")
    assert case_issue.unresolved == "U-6"

    directory2 = tmp_path / "pack2"
    _write_manifest(
        directory2,
        {"schema_version": 1, "integrity": {"files": {"${A}/x.json": _HEX_A, "${B}/x.json": _HEX_B}}},
    )
    exp = m.load_manifest(str(directory2), env={"A": "s", "B": "s"}, platform="nt")
    exp_issue = next(i for i in exp.issues if i.code == "expansion_key_collision")
    assert exp_issue.unresolved == m.EXP_COLLISION_CODE
    assert not exp_issue.unresolved.startswith("U-")


def test_exp_collision_code_is_not_a_numbered_decision():
    # The identifier documents an unresolved case and must not masquerade as an
    # approved numbered U-decision.
    assert m.EXP_COLLISION_CODE == "EXP-COLLISION"
    assert not m.EXP_COLLISION_CODE.startswith("U-")
    assert m.EXP_COLLISION_CODE in m.UNRESOLVED_DECISIONS


# ---------------------------------------------------------------------------
# Classification: third_party default, tighten-only to external (E3-D12)
# ---------------------------------------------------------------------------


def test_classify_source_defaults_third_party(tmp_path):
    bundled = tmp_path / "bundled"
    user = tmp_path / "user"
    other = tmp_path / "other"
    for d in (bundled, user, other):
        d.mkdir()
    assert m.classify_source(str(bundled), bundled_root=str(bundled)) == m.SOURCE_BUNDLED
    assert m.classify_source(str(user), user_root=str(user)) == m.SOURCE_USER
    assert m.classify_source(str(other), bundled_root=str(bundled), user_root=str(user)) == (
        m.SOURCE_THIRD_PARTY
    )


def test_tighten_source_class_only_tightens():
    external_info = m.ManifestInfo(
        path="x",
        directory=".",
        schema_version=1,
        algorithm="sha256",
        min_core_version=None,
        tags=(),
        source_class=m.SOURCE_EXTERNAL,
        integrity=None,
        integrity_usable=False,
    )
    assert m.tighten_source_class(m.SOURCE_THIRD_PARTY, external_info) == m.SOURCE_EXTERNAL
    assert m.tighten_source_class(m.SOURCE_EXTERNAL, external_info) == m.SOURCE_EXTERNAL
    assert m.tighten_source_class(m.SOURCE_THIRD_PARTY, None) == m.SOURCE_THIRD_PARTY


def test_source_class_external_is_tighten_only_marker(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "source_class": "external"})
    result = m.load_manifest(str(directory))
    assert result.info.source_class == m.SOURCE_EXTERNAL
    assert any(issue.unresolved == "U-3" for issue in result.issues)


@pytest.mark.parametrize("value", ["bundled", "user", "BUNDLED", "trusted", 1, True])
def test_source_class_trust_grant_ignored(tmp_path, value):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "source_class": value})
    result = m.load_manifest(str(directory))
    assert result.info.source_class is None
    assert "source_class_ignored" in _codes(result)
    assert any(issue.unresolved == "U-2" for issue in result.issues)


# ---------------------------------------------------------------------------
# Algorithm / signature / advisory / unknown fields
# ---------------------------------------------------------------------------


def test_unsupported_algorithm_top_level(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "algorithm": "md5"})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_UNSUPPORTED
    assert "unsupported_algorithm" in _codes(result)
    assert not result.usable_for_integrity


def test_unsupported_algorithm_in_integrity(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {"algorithm": "sha1", "files": {"a.json": _HEX_A}},
        },
    )
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_UNSUPPORTED
    assert result.info.integrity is None


def test_signature_present_is_ignored(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {
            "schema_version": 1,
            "integrity": {"files": {"a.json": _HEX_A}, "signature": {"keyid": "deadbeef"}},
        },
    )
    result = m.load_manifest(str(directory))
    assert result.info.integrity.signature is None
    assert "signature_ignored" in _codes(result)


def test_min_core_version_invalid_is_advisory_ignored(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "min_core_version": 123})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert result.info.min_core_version is None
    assert "invalid_min_core_version" in _codes(result)


def test_tags_invalid_entries_dropped(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "tags": ["ok", 1, None]})
    result = m.load_manifest(str(directory))
    assert result.info.tags == ("ok",)
    assert "invalid_tag" in _codes(result)


def test_unknown_fields_ignored_as_data(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(
        directory,
        {"schema_version": 1, "something_new": {"x": 1}, "integrity": {"files": {}}},
    )
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert "unknown_field" in _codes(result)
    assert any(issue.unresolved == "U-9" for issue in result.issues)


def test_integrity_missing_files_is_malformed(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "integrity": {"algorithm": "sha256"}})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_MALFORMED
    assert result.info.integrity is None


def test_no_integrity_section_is_ok_but_not_usable(tmp_path):
    directory = tmp_path / "pack"
    _write_manifest(directory, {"schema_version": 1, "tags": ["x"]})
    result = m.load_manifest(str(directory))
    assert result.status == m.STATUS_OK
    assert not result.usable_for_integrity


# ---------------------------------------------------------------------------
# Enumeration
# ---------------------------------------------------------------------------


def test_enumerate_node_files_sorted_and_json_only(tmp_path):
    directory = tmp_path / "pack"
    (directory / "sub").mkdir(parents=True)
    (directory / "b.json").write_text("{}", encoding="utf-8")
    (directory / "a.json").write_text("{}", encoding="utf-8")
    (directory / "sub" / "c.json").write_text("{}", encoding="utf-8")
    (directory / m.MANIFEST_NAME).write_text("{}", encoding="utf-8")
    (directory / "notes.txt").write_text("x", encoding="utf-8")

    files = m.enumerate_node_files(str(directory))
    assert files == ["a.json", "b.json", "sub/c.json"]
    assert m.MANIFEST_NAME not in files


def test_enumerate_missing_directory(tmp_path):
    assert m.enumerate_node_files(str(tmp_path / "nope")) == []


# ---------------------------------------------------------------------------
# Standalone guarantee + non-executable data
# ---------------------------------------------------------------------------


def test_module_is_standalone_and_non_executable():
    source = Path(m.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported = set()
    called_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                called_names.add(func.id)

    # No coupling to the registry or the (separately authorized) integrity module.
    assert not any(name.endswith("registry") for name in imported)
    assert not any(name.endswith("integrity") for name in imported)
    # No dynamic execution primitives; manifest fields are data only.
    assert "importlib" not in imported
    assert "subprocess" not in imported
    assert "exec" not in called_names
    assert "eval" not in called_names


def test_unresolved_decisions_documented():
    for code in ("U-1", "U-2", "U-3", "U-4", "U-5", "U-6", "U-7", "U-8", "U-9"):
        assert code in m.UNRESOLVED_DECISIONS
