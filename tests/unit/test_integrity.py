"""P7-B4.11 / S2 -- unit tests for the standalone integrity module.

Scope: ``src/core/integrity.py`` only. These tests exercise streaming SHA-256
hashing, raw verification facts, defensive manifest classification, the explicit
manifest-level outcome, per-file policy, and deterministic aggregation. They do
NOT touch the registry, execute node code, wire policy into the loader, or
perform signature verification.

Everything is self-contained under ``tmp_path``; no repository files are
written. Unresolved owner decisions (``Q-S2-1``..``Q-S2-9``, ``U-1``..
``U-11``, ``EXP-COLLISION``) are asserted to be *reported*, never assigned
invented semantics.
"""

import hashlib
import io
import re
from pathlib import Path

import pytest

from src.core import integrity
from src.core import manifest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HEX_A = "aa" * 32
_HEX_B = "bb" * 32

_ALL_VERIFY_STATES = (
    integrity.VERIFY_VERIFIED,
    integrity.VERIFY_MISSING,
    integrity.VERIFY_UNREADABLE,
    integrity.VERIFY_MISMATCHED,
    integrity.VERIFY_MALFORMED,
    integrity.VERIFY_UNVERIFIED,
    integrity.VERIFY_ESCAPE,
    integrity.VERIFY_NOT_A_FILE,
    integrity.VERIFY_UNSTABLE,
    integrity.VERIFY_UNSUPPORTED,
    integrity.VERIFY_TOO_LARGE,
)

_ALL_SOURCE_CLASSES = (
    manifest.SOURCE_BUNDLED,
    manifest.SOURCE_THIRD_PARTY,
    manifest.SOURCE_USER,
    manifest.SOURCE_EXTERNAL,
)


def _codes(result) -> set:
    return {issue.code for issue in result.issues}


def _write_manifest(directory: Path, obj) -> Path:
    import json

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / manifest.MANIFEST_NAME
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fabricated_result(
    *,
    status=manifest.STATUS_OK,
    issues=(),
    files=None,
    integrity_usable=False,
    integrity=True,
    info=True,
):
    """Build a *contract-valid* ``ManifestLoadResult`` using the real S1 signatures.

    The instance is always constructible; some combinations are deliberately
    semantically inconsistent (they are what the defensive classifier must
    catch). ``usable_for_integrity`` is a derived property, so e.g. ``info=False``
    can never yield ``usable is True``.
    """
    integ = (
        manifest.ManifestIntegrity(integrity_module_algorithm(), dict(files or {}), None)
        if integrity
        else None
    )
    i = (
        manifest.ManifestInfo(
            path="m",
            directory=".",
            schema_version=1,
            algorithm=integrity_module_algorithm(),
            min_core_version=None,
            tags=(),
            source_class=None,
            integrity=integ,
            integrity_usable=integrity_usable,
            issues=tuple(issues),
        )
        if info
        else None
    )
    return manifest.ManifestLoadResult(status=status, path="m", info=i, issues=tuple(issues))


def integrity_module_algorithm() -> str:
    return integrity.ALGORITHM


class _SpyReader:
    """A binary reader that records every ``read`` size and forbids whole-file reads."""

    def __init__(self, data: bytes, name: str = "spy") -> None:
        self._bio = io.BytesIO(data)
        self.reads = []
        self.name = name

    def read(self, size=-1):
        self.reads.append(size)
        if size is None or size < 0:
            raise AssertionError(f"whole-file read requested (size={size!r})")
        return self._bio.read(size)


# ---------------------------------------------------------------------------
# Hashing primitives
# ---------------------------------------------------------------------------


def test_default_chunk_size_is_bounded():
    assert integrity.DEFAULT_CHUNK_SIZE == 65536


def test_hash_fileobj_uses_exactly_chunk_size_reads():
    data = b"x" * (integrity.DEFAULT_CHUNK_SIZE * 2 + 7)
    spy = _SpyReader(data)
    result = integrity.hash_fileobj(spy, chunk_size=1024)
    assert result.digest == _sha256(data)
    assert result.size == len(data)
    assert result.error is None
    # Every read used exactly chunk_size; nothing read the whole file at once.
    assert spy.reads, "expected at least one read"
    assert all(size == 1024 for size in spy.reads)
    assert -1 not in spy.reads and None not in spy.reads
    assert len(spy.reads) >= 3  # streamed, not slurped


def test_hash_fileobj_empty_stream():
    spy = _SpyReader(b"")
    result = integrity.hash_fileobj(spy, chunk_size=8)
    assert result.digest == _sha256(b"")
    assert result.size == 0


def test_hash_fileobj_too_large():
    spy = _SpyReader(b"y" * 100)
    result = integrity.hash_fileobj(spy, chunk_size=16, max_bytes=10)
    assert result.too_large is True
    assert result.digest is None
    assert result.size > 10


@pytest.mark.parametrize("bad", [0, -1, -5, True, 1.5, "x", None])
def test_hash_fileobj_rejects_bad_chunk_size(bad):
    with pytest.raises(ValueError):
        integrity.hash_fileobj(io.BytesIO(b"a"), chunk_size=bad)


@pytest.mark.parametrize("bad", ["md5", "sha1", "", None, 1])
def test_hash_fileobj_rejects_unsupported_algorithm(bad):
    with pytest.raises(ValueError):
        integrity.hash_fileobj(io.BytesIO(b"a"), algorithm=bad)


def test_hash_file_missing_returns_error(tmp_path):
    result = integrity.hash_file(str(tmp_path / "nope.bin"))
    assert result.digest is None
    assert result.error is not None


def test_hash_file_roundtrip(tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"hello world")
    result = integrity.hash_file(str(path))
    assert result.digest == _sha256(b"hello world")
    assert result.size == 11


def test_fingerprint_file_heuristic(tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"abc")
    fp = integrity.fingerprint_file(str(path))
    assert fp.digest == _sha256(b"abc")
    assert fp.size == 3
    assert fp.mtime_ns is not None
    missing = integrity.fingerprint_file(str(tmp_path / "gone.bin"))
    assert missing.digest is None and missing.size is None


# ---------------------------------------------------------------------------
# verify_file -- raw facts
# ---------------------------------------------------------------------------


def test_verify_file_verified(tmp_path):
    path = tmp_path / "a.json"
    path.write_bytes(b"hello")
    v = integrity.verify_file(str(tmp_path), "a.json", _sha256(b"hello"))
    assert v.status == integrity.VERIFY_VERIFIED
    assert v.expected == _sha256(b"hello")
    assert v.actual == _sha256(b"hello")


def test_verify_file_mismatched_keeps_fact(tmp_path):
    (tmp_path / "a.json").write_bytes(b"hello")
    v = integrity.verify_file(str(tmp_path), "a.json", _HEX_A)
    assert v.status == integrity.VERIFY_MISMATCHED
    assert v.expected == _HEX_A
    assert v.actual == _sha256(b"hello")


def test_verify_file_missing(tmp_path):
    v = integrity.verify_file(str(tmp_path), "nope.json", _HEX_A)
    assert v.status == integrity.VERIFY_MISSING


def test_verify_file_not_a_file(tmp_path):
    (tmp_path / "adir").mkdir()
    v = integrity.verify_file(str(tmp_path), "adir", _HEX_A)
    assert v.status == integrity.VERIFY_NOT_A_FILE


def test_verify_file_escape(tmp_path):
    v = integrity.verify_file(str(tmp_path), "../escape.json", _HEX_A)
    assert v.status == integrity.VERIFY_ESCAPE


def test_verify_file_malformed_expected(tmp_path):
    (tmp_path / "a.json").write_bytes(b"hello")
    v = integrity.verify_file(str(tmp_path), "a.json", "not-a-hash")
    assert v.status == integrity.VERIFY_MALFORMED


def test_verify_file_unsupported_algorithm(tmp_path):
    (tmp_path / "a.json").write_bytes(b"hello")
    v = integrity.verify_file(str(tmp_path), "a.json", _HEX_A, algorithm="md5")
    assert v.status == integrity.VERIFY_UNSUPPORTED


def test_verify_file_too_large(tmp_path):
    (tmp_path / "big.json").write_bytes(b"z" * 100)
    v = integrity.verify_file(str(tmp_path), "big.json", _HEX_A, max_bytes=10)
    assert v.status == integrity.VERIFY_TOO_LARGE
    assert v.size == 100


def test_verify_file_unreadable_via_open_seam(tmp_path, monkeypatch):
    (tmp_path / "a.json").write_bytes(b"hello")

    def boom(*args, **kwargs):
        raise PermissionError("denied by test")

    monkeypatch.setattr(integrity, "_OPEN", boom)
    v = integrity.verify_file(str(tmp_path), "a.json", _HEX_A)
    assert v.status == integrity.VERIFY_UNREADABLE


def test_verify_file_unstable(tmp_path, monkeypatch):
    (tmp_path / "a.json").write_bytes(b"hello")
    expected = _sha256(b"hello")

    real = integrity._stat_signature
    state = {"calls": 0}

    def flaky(path):
        sig = real(path)
        if sig is None:
            return None
        state["calls"] += 1
        if state["calls"] >= 2:
            return integrity._StatSig(sig.size, sig.mtime_ns + 1)
        return sig

    monkeypatch.setattr(integrity, "_stat_signature", flaky)
    v = integrity.verify_file(str(tmp_path), "a.json", expected)
    assert v.status == integrity.VERIFY_UNSTABLE


def test_verify_file_missing_post_stat_is_unstable(tmp_path, monkeypatch):
    # F-3 (P7-B4.13): if the post-hash stat cannot be completed, the stability
    # check is inconclusive and the file must NOT be reported verified -- even
    # when the content hash matches.
    (tmp_path / "a.json").write_bytes(b"hello")
    expected = _sha256(b"hello")

    real = integrity._stat_signature
    state = {"calls": 0}

    def flaky(path):
        state["calls"] += 1
        if state["calls"] >= 2:
            return None  # post-hash stat unavailable
        return real(path)

    monkeypatch.setattr(integrity, "_stat_signature", flaky)
    v = integrity.verify_file(str(tmp_path), "a.json", expected)
    assert v.status == integrity.VERIFY_UNSTABLE
    assert v.actual == expected  # content matched, stability was inconclusive
    assert state["calls"] >= 2


# ---------------------------------------------------------------------------
# verify_files / collect_undeclared / undeclared_verifications
# ---------------------------------------------------------------------------


def test_verify_files_is_deterministic(tmp_path):
    (tmp_path / "b.json").write_bytes(b"b")
    (tmp_path / "a.json").write_bytes(b"a")
    mapping = {"b.json": _sha256(b"b"), "a.json": _sha256(b"a")}
    result = integrity.verify_files(str(tmp_path), mapping)
    assert [v.path for v in result] == ["a.json", "b.json"]
    assert all(v.status == integrity.VERIFY_VERIFIED for v in result)


def test_collect_undeclared(tmp_path):
    (tmp_path / "a.json").write_bytes(b"a")
    (tmp_path / "b.json").write_bytes(b"b")
    (tmp_path / "note.txt").write_bytes(b"n")  # not a node file
    undeclared = integrity.collect_undeclared(str(tmp_path), {"a.json": _HEX_A})
    assert undeclared == ("b.json",)


def test_collect_undeclared_windows_reconciles_case(tmp_path):
    # F-2 (P7-B4.13): manifest declares ``a.json`` while the on-disk file is
    # ``A.json``. On Windows the same physical file must not be counted as both
    # declared and undeclared.
    (tmp_path / "A.json").write_bytes(b"a")
    undeclared = integrity.collect_undeclared(
        str(tmp_path), {"a.json": _HEX_A}, platform="nt"
    )
    assert undeclared == ()


def test_collect_undeclared_windows_keeps_distinct_file(tmp_path):
    (tmp_path / "A.json").write_bytes(b"a")
    (tmp_path / "b.json").write_bytes(b"b")
    undeclared = integrity.collect_undeclared(
        str(tmp_path), {"a.json": _HEX_A}, platform="nt"
    )
    # A genuinely distinct undeclared JSON file is still reported.
    assert undeclared == ("b.json",)


def test_collect_undeclared_non_windows_is_exact_case(tmp_path):
    # Non-Windows behavior is unchanged: comparison stays case-sensitive.
    (tmp_path / "A.json").write_bytes(b"a")
    undeclared = integrity.collect_undeclared(
        str(tmp_path), {"a.json": _HEX_A}, platform="posix"
    )
    assert undeclared == ("A.json",)


def test_verify_integrity_windows_case_not_double_counted(tmp_path):
    import os

    d = tmp_path / "pack"
    d.mkdir(parents=True, exist_ok=True)
    content = b"payload"
    (d / "A.json").write_bytes(content)  # on-disk spelling differs from the key
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {"files": {"a.json": _sha256(content)}},
        },
    )
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_USER, platform="nt"
    )
    # The case-reconciled physical file is never simultaneously declared+undeclared.
    assert report.undeclared == ()
    if os.name == "nt":
        assert report.files[0].status == integrity.VERIFY_VERIFIED


def test_undeclared_verifications(tmp_path):
    result = integrity.undeclared_verifications(str(tmp_path), ("b.json",))
    assert result[0].status == integrity.VERIFY_UNVERIFIED
    assert result[0].expected is None


# ---------------------------------------------------------------------------
# Defensive manifest classification
# ---------------------------------------------------------------------------


def test_manifest_algorithm_is_shared_with_s1():
    assert integrity.ALGORITHM == manifest.ALGORITHM == "sha256"


@pytest.mark.parametrize(
    "status,reason",
    [
        (manifest.STATUS_ABSENT, integrity.MANIFEST_REASON_ABSENT),
        (manifest.STATUS_MALFORMED, integrity.MANIFEST_REASON_MALFORMED),
        (manifest.STATUS_UNSUPPORTED, integrity.MANIFEST_REASON_UNSUPPORTED),
        (manifest.STATUS_OVERSIZED, integrity.MANIFEST_REASON_OVERSIZED),
        (manifest.STATUS_UNREADABLE, integrity.MANIFEST_REASON_UNREADABLE),
    ],
)
def test_classify_documented_non_ok_statuses(status, reason):
    facts = integrity.classify_manifest_facts(_fabricated_result(status=status))
    assert facts.reason == reason


def test_classify_status_ok_usable_manifest_inconsistent():
    fabricated = _fabricated_result(
        files={"a.json": _HEX_A}, integrity_usable=True
    )
    assert fabricated.usable_for_integrity is True
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_USABLE
    )


def test_classify_ok_empty_map():
    fabricated = _fabricated_result(files={}, integrity_usable=False)
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_EMPTY_MAP
    )


def test_classify_ok_missing_integrity_section():
    fabricated = _fabricated_result(integrity=False, integrity_usable=False)
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_MISSING_INTEGRITY
    )


def test_classify_ok_usable_true_missing_integrity_is_inconsistent():
    fabricated = _fabricated_result(integrity=False, integrity_usable=True)
    assert fabricated.usable_for_integrity is True
    facts = integrity.classify_manifest_facts(fabricated)
    assert facts.reason == integrity.MANIFEST_REASON_INCONSISTENT
    with pytest.raises(integrity.ManifestContractError):
        integrity.evaluate_manifest_outcome(
            source_class=manifest.SOURCE_USER, facts=facts
        )


def test_classify_ok_usable_true_empty_files_is_inconsistent():
    fabricated = _fabricated_result(files={}, integrity_usable=True)
    assert fabricated.usable_for_integrity is True
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_INCONSISTENT
    )


def test_usable_true_with_info_none_is_unrepresentable():
    # R6: under the S1 contract, usable_for_integrity requires ``info``, so the
    # "usable=True with info=None" state cannot be constructed at all. This is a
    # property assertion, not a classifier case.
    fabricated = _fabricated_result(info=False, integrity_usable=True)
    assert fabricated.usable_for_integrity is False
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_INCONSISTENT
    )


def test_usable_true_with_collision_code_is_inconsistent():
    # R6 optional guard: genuine S1 never reports usable=True with a collision.
    issue = manifest.ManifestIssue("case_collision", "fabricated", unresolved="U-6")
    fabricated = _fabricated_result(
        files={"a.json": _HEX_A, "b.json": _HEX_B},
        integrity_usable=True,
        issues=(issue,),
    )
    assert fabricated.usable_for_integrity is True
    assert integrity.classify_manifest_facts(fabricated).reason == (
        integrity.MANIFEST_REASON_INCONSISTENT
    )


def test_classify_ok_nonempty_no_collision_is_inconsistent():
    fabricated = _fabricated_result(
        files={"a.json": _HEX_A}, integrity_usable=False, issues=()
    )
    facts = integrity.classify_manifest_facts(fabricated)
    assert facts.reason == integrity.MANIFEST_REASON_INCONSISTENT
    with pytest.raises(integrity.ManifestContractError):
        integrity.evaluate_manifest_outcome(
            source_class=manifest.SOURCE_USER, facts=facts
        )


@pytest.mark.parametrize("bad_status", ["bogus", "", None, "OK"])
def test_classify_unknown_status(bad_status):
    fabricated = _fabricated_result(status=bad_status)
    facts = integrity.classify_manifest_facts(fabricated)
    assert facts.reason == integrity.MANIFEST_REASON_UNKNOWN_STATUS
    with pytest.raises(integrity.ManifestContractError):
        integrity.evaluate_manifest_outcome(
            source_class=manifest.SOURCE_THIRD_PARTY, facts=facts
        )


def test_classify_never_silently_collision_unusable():
    # Every fabricated non-genuine input must avoid the collision classification.
    cases = [
        _fabricated_result(integrity=False, integrity_usable=True),
        _fabricated_result(info=False, integrity_usable=True),
        _fabricated_result(files={}, integrity_usable=True),
        _fabricated_result(files={"a.json": _HEX_A}, integrity_usable=False),
        _fabricated_result(status="bogus"),
    ]
    for fabricated in cases:
        assert integrity.classify_manifest_facts(fabricated).reason != (
            integrity.MANIFEST_REASON_COLLISION_UNUSABLE
        )


def test_classify_reason_values_are_stable_and_deterministic():
    fabricated = _fabricated_result(files={}, integrity_usable=False)
    first = integrity.classify_manifest_facts(fabricated).reason
    assert first in integrity.MANIFEST_REASONS
    assert integrity.classify_manifest_facts(fabricated).reason == first


# ---------------------------------------------------------------------------
# Genuine loader-backed fixtures (exercise the real S1 loader)
# ---------------------------------------------------------------------------


def test_genuine_usable_map_classifies_usable(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(
        d, {"schema_version": 1, "integrity": {"files": {"a.json": _HEX_A}}}
    )
    result = manifest.load_manifest(str(d))
    assert result.usable_for_integrity is True
    assert integrity.classify_manifest_facts(result).reason == (
        integrity.MANIFEST_REASON_USABLE
    )


def test_genuine_empty_map_classifies_empty(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(d, {"schema_version": 1, "integrity": {"files": {}}})
    result = manifest.load_manifest(str(d))
    assert result.status == manifest.STATUS_OK
    assert result.usable_for_integrity is False
    assert "empty_integrity_map" in _codes(result)
    assert integrity.classify_manifest_facts(result).reason == (
        integrity.MANIFEST_REASON_EMPTY_MAP
    )


def test_genuine_missing_integrity_section(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(d, {"schema_version": 1, "tags": ["x"]})
    result = manifest.load_manifest(str(d))
    assert result.status == manifest.STATUS_OK
    assert result.usable_for_integrity is False
    assert integrity.classify_manifest_facts(result).reason == (
        integrity.MANIFEST_REASON_MISSING_INTEGRITY
    )


def test_genuine_case_collision_fixture(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}},
        },
    )
    result = manifest.load_manifest(str(d), platform="nt")
    assert result.status == manifest.STATUS_OK
    assert "case_collision" in _codes(result)
    assert result.usable_for_integrity is False
    assert integrity.classify_manifest_facts(result).reason == (
        integrity.MANIFEST_REASON_COLLISION_UNUSABLE
    )


def test_genuine_expansion_collision_fixture(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {
                "files": {"${P}/x.json": _HEX_A, "${Q}/x.json": _HEX_B}
            },
        },
    )
    result = manifest.load_manifest(str(d), env={"P": "s", "Q": "s"}, platform="nt")
    assert result.status == manifest.STATUS_OK
    assert "expansion_key_collision" in _codes(result)
    assert result.usable_for_integrity is False
    assert integrity.classify_manifest_facts(result).reason == (
        integrity.MANIFEST_REASON_COLLISION_UNUSABLE
    )


# ---------------------------------------------------------------------------
# File policy
# ---------------------------------------------------------------------------


def _file_fact(status: str) -> integrity.FileVerification:
    actual = _HEX_A if status == integrity.VERIFY_VERIFIED else None
    return integrity.FileVerification(
        "a.json", status, _HEX_A, actual, 1, integrity.ALGORITHM
    )


def test_file_policy_external_fails_closed():
    for status in _ALL_VERIFY_STATES:
        policy = integrity._file_policy(_file_fact(status), manifest.SOURCE_EXTERNAL)
        if status in (integrity.VERIFY_VERIFIED, integrity.VERIFY_UNVERIFIED,
                      integrity.VERIFY_TOO_LARGE):
            continue
        assert policy.policy == integrity.POLICY_BLOCK, status


def test_file_policy_external_undeclared_is_unresolved_not_block():
    policy = integrity._file_policy(_file_fact(integrity.VERIFY_UNVERIFIED), manifest.SOURCE_EXTERNAL)
    assert policy.policy == integrity.POLICY_UNRESOLVED
    assert policy.unresolved == integrity.Q_S2_6


def test_file_policy_nonexternal_undeclared_is_qs25():
    policy = integrity._file_policy(_file_fact(integrity.VERIFY_UNVERIFIED), manifest.SOURCE_USER)
    assert policy.policy == integrity.POLICY_UNRESOLVED
    assert policy.unresolved == integrity.Q_S2_5


def test_file_policy_nonexternal_mismatch_blocks():
    for sc in (manifest.SOURCE_BUNDLED, manifest.SOURCE_THIRD_PARTY, manifest.SOURCE_USER):
        policy = integrity._file_policy(_file_fact(integrity.VERIFY_MISMATCHED), sc)
        assert policy.policy == integrity.POLICY_BLOCK


def test_file_policy_nonexternal_missing_is_qs22():
    policy = integrity._file_policy(_file_fact(integrity.VERIFY_MISSING), manifest.SOURCE_THIRD_PARTY)
    assert policy.policy == integrity.POLICY_UNRESOLVED
    assert policy.unresolved == integrity.Q_S2_2


def test_file_policy_nonexternal_unreadable_states_are_qs23():
    for status in (integrity.VERIFY_UNREADABLE, integrity.VERIFY_UNSTABLE, integrity.VERIFY_NOT_A_FILE):
        policy = integrity._file_policy(_file_fact(status), manifest.SOURCE_USER)
        assert policy.policy == integrity.POLICY_UNRESOLVED
        assert policy.unresolved == integrity.Q_S2_3


def test_file_policy_too_large_is_qs28_all_classes():
    for sc in _ALL_SOURCE_CLASSES:
        policy = integrity._file_policy(_file_fact(integrity.VERIFY_TOO_LARGE), sc)
        assert policy.policy == integrity.POLICY_UNRESOLVED
        assert policy.unresolved == integrity.Q_S2_8


def test_undecided_code_is_not_a_numbered_decision():
    assert integrity.UNDECIDED_CODE == "UNDECIDED"
    assert not integrity.UNDECIDED_CODE.startswith("U-")
    assert not integrity.UNDECIDED_CODE.startswith("Q-")
    policy = integrity._file_policy(_file_fact(integrity.VERIFY_UNSUPPORTED), manifest.SOURCE_USER)
    assert policy.policy == integrity.POLICY_UNRESOLVED
    assert policy.unresolved == integrity.UNDECIDED_CODE


def test_reserved_policy_values_never_emitted():
    emitted = set()
    for status in _ALL_VERIFY_STATES:
        for sc in _ALL_SOURCE_CLASSES:
            emitted.add(integrity._file_policy(_file_fact(status), sc).policy)
    assert integrity.POLICY_WARN_ALLOW not in emitted
    assert integrity.POLICY_ALLOW not in emitted
    assert emitted <= {
        integrity.POLICY_VERIFIED,
        integrity.POLICY_BLOCK,
        integrity.POLICY_UNRESOLVED,
    }


# ---------------------------------------------------------------------------
# Manifest outcome + aggregation
# ---------------------------------------------------------------------------


def test_manifest_outcome_usable_is_verified():
    facts = integrity.ManifestFacts(manifest.STATUS_OK, True, integrity.MANIFEST_REASON_USABLE)
    outcome = integrity.evaluate_manifest_outcome(source_class=manifest.SOURCE_USER, facts=facts)
    assert outcome.policy == integrity.POLICY_VERIFIED
    assert outcome.unresolved is None


def test_manifest_outcome_external_unusable_blocks():
    for reason in (
        integrity.MANIFEST_REASON_ABSENT,
        integrity.MANIFEST_REASON_MALFORMED,
        integrity.MANIFEST_REASON_UNSUPPORTED,
        integrity.MANIFEST_REASON_OVERSIZED,
        integrity.MANIFEST_REASON_UNREADABLE,
        integrity.MANIFEST_REASON_MISSING_INTEGRITY,
        integrity.MANIFEST_REASON_EMPTY_MAP,
        integrity.MANIFEST_REASON_COLLISION_UNUSABLE,
    ):
        facts = integrity.ManifestFacts(manifest.STATUS_OK, False, reason)
        outcome = integrity.evaluate_manifest_outcome(
            source_class=manifest.SOURCE_EXTERNAL, facts=facts
        )
        assert outcome.policy == integrity.POLICY_BLOCK, reason


@pytest.mark.parametrize(
    "reason,code",
    [
        (integrity.MANIFEST_REASON_ABSENT, integrity.Q_S2_1),
        (integrity.MANIFEST_REASON_MALFORMED, integrity.U1),
        (integrity.MANIFEST_REASON_UNSUPPORTED, integrity.Q_S2_1),
        (integrity.MANIFEST_REASON_OVERSIZED, integrity.Q_S2_1),
        (integrity.MANIFEST_REASON_UNREADABLE, integrity.Q_S2_1),
        (integrity.MANIFEST_REASON_MISSING_INTEGRITY, integrity.Q_S2_4),
        (integrity.MANIFEST_REASON_EMPTY_MAP, integrity.Q_S2_4),
        (integrity.MANIFEST_REASON_COLLISION_UNUSABLE, integrity.Q_S2_4),
    ],
)
def test_manifest_outcome_nonexternal_is_unresolved(reason, code):
    facts = integrity.ManifestFacts(manifest.STATUS_OK, False, reason)
    outcome = integrity.evaluate_manifest_outcome(
        source_class=manifest.SOURCE_USER, facts=facts
    )
    assert outcome.policy == integrity.POLICY_UNRESOLVED
    assert outcome.unresolved == code


def test_apply_policy_strictest_wins_and_codes_aggregate():
    facts = integrity.ManifestFacts(
        manifest.STATUS_OK, False, integrity.MANIFEST_REASON_EMPTY_MAP
    )
    verifications = (
        _file_fact(integrity.VERIFY_MISMATCHED),   # block
        _file_fact(integrity.VERIFY_MISSING),      # unresolved Q-S2-2
    )
    evaluation = integrity.apply_source_class_policy(
        verifications, source_class=manifest.SOURCE_USER, facts=facts
    )
    assert evaluation.policy == integrity.POLICY_BLOCK
    assert evaluation.blocked is True
    assert evaluation.has_unresolved is True
    assert evaluation.unresolved_codes == (integrity.Q_S2_2, integrity.Q_S2_4)
    assert evaluation.manifest_outcome.unresolved == integrity.Q_S2_4


def test_apply_policy_invalid_facts_raise():
    facts = integrity.ManifestFacts(
        manifest.STATUS_OK, True, integrity.MANIFEST_REASON_INCONSISTENT
    )
    with pytest.raises(integrity.ManifestContractError):
        integrity.apply_source_class_policy(
            (), source_class=manifest.SOURCE_USER, facts=facts
        )


def test_manifest_contract_error_is_not_oserror():
    assert not issubclass(integrity.ManifestContractError, OSError)


# ---------------------------------------------------------------------------
# verify_integrity -- end to end
# ---------------------------------------------------------------------------


def _zero_dir(tmp_path) -> str:
    d = tmp_path / "empty"
    d.mkdir()
    return str(d)


def test_A1_external_absent_zero_files(tmp_path):
    d = _zero_dir(tmp_path)
    result = manifest.load_manifest(d)
    report = integrity.verify_integrity(
        d, source_class=manifest.SOURCE_EXTERNAL, manifest_result=result
    )
    assert report.manifest_outcome.reason == integrity.MANIFEST_REASON_ABSENT
    assert report.manifest_outcome.policy == integrity.POLICY_BLOCK
    assert report.files == ()
    assert report.policies == ()
    assert report.undeclared == ()
    assert report.policy == integrity.POLICY_BLOCK
    assert report.blocked is True
    assert report.has_unresolved is False


def test_A2_nonexternal_absent_zero_files(tmp_path):
    d = _zero_dir(tmp_path)
    result = manifest.load_manifest(d)
    report = integrity.verify_integrity(
        d, source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.manifest_outcome.reason == integrity.MANIFEST_REASON_ABSENT
    assert report.manifest_outcome.policy == integrity.POLICY_UNRESOLVED
    assert report.manifest_outcome.unresolved == integrity.Q_S2_1
    assert report.policy == integrity.POLICY_UNRESOLVED
    assert report.blocked is False
    assert report.has_unresolved is True
    assert report.unresolved_codes == (integrity.Q_S2_1,)


def test_A3a_nonexternal_empty_map(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(d, {"schema_version": 1, "integrity": {"files": {}}})
    result = manifest.load_manifest(str(d))
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.manifest_outcome.reason == integrity.MANIFEST_REASON_EMPTY_MAP
    assert report.manifest_outcome.policy == integrity.POLICY_UNRESOLVED
    assert report.manifest_outcome.unresolved == integrity.Q_S2_4
    assert report.blocked is False
    assert report.has_unresolved is True


def test_A3b_nonexternal_collision_unusable(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(
        d,
        {"schema_version": 1, "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}}},
    )
    result = manifest.load_manifest(str(d), platform="nt")
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.manifest_outcome.reason == integrity.MANIFEST_REASON_COLLISION_UNUSABLE
    assert report.manifest_outcome.unresolved == integrity.Q_S2_4
    assert report.blocked is False
    assert report.has_unresolved is True


def test_A3c_nonexternal_missing_integrity_section(tmp_path):
    d = tmp_path / "pack"
    _write_manifest(d, {"schema_version": 1, "tags": ["x"]})
    result = manifest.load_manifest(str(d))
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.manifest_outcome.reason == integrity.MANIFEST_REASON_MISSING_INTEGRITY
    assert report.manifest_outcome.policy == integrity.POLICY_UNRESOLVED
    assert report.manifest_outcome.unresolved == integrity.Q_S2_4


def test_A3d_external_unusable_variants_block(tmp_path):
    fixtures = [
        {"schema_version": 1, "integrity": {"files": {}}},
        {"schema_version": 1, "tags": ["x"]},
        {
            "schema_version": 1,
            "integrity": {"files": {"A.json": _HEX_A, "a.json": _HEX_B}},
        },
    ]
    for i, obj in enumerate(fixtures):
        d = tmp_path / f"pack{i}"
        _write_manifest(d, obj)
        result = manifest.load_manifest(str(d), platform="nt")
        report = integrity.verify_integrity(
            str(d), source_class=manifest.SOURCE_EXTERNAL, manifest_result=result
        )
        assert report.manifest_outcome.policy == integrity.POLICY_BLOCK


def test_A4_external_absent_with_undeclared_file(tmp_path):
    d = tmp_path / "ext"
    d.mkdir()
    (d / "x.json").write_text("{}", encoding="utf-8")
    result = manifest.load_manifest(str(d))  # absent
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_EXTERNAL, manifest_result=result
    )
    assert report.manifest_outcome.policy == integrity.POLICY_BLOCK
    assert report.undeclared == ("x.json",)
    assert report.policies[0].policy == integrity.POLICY_UNRESOLVED
    assert report.policies[0].unresolved == integrity.Q_S2_6
    assert report.policy == integrity.POLICY_BLOCK
    assert report.blocked is True
    assert report.has_unresolved is True
    assert integrity.Q_S2_6 in report.unresolved_codes


def test_A5_nonexternal_manifest_unresolved_with_file_block(tmp_path):
    d = tmp_path / "pack"
    (d / "s").mkdir(parents=True)
    (d / "s" / "x.json").write_bytes(b"hello")
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {
                "files": {"${P}/x.json": _HEX_A, "${Q}/x.json": _HEX_B}
            },
        },
    )
    result = manifest.load_manifest(str(d), env={"P": "s", "Q": "s"}, platform="nt")
    assert "expansion_key_collision" in _codes(result)
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.manifest_outcome.policy == integrity.POLICY_UNRESOLVED
    assert report.manifest_outcome.unresolved == integrity.Q_S2_4
    assert report.policies[0].policy == integrity.POLICY_BLOCK
    assert report.policy == integrity.POLICY_BLOCK
    assert report.blocked is True
    assert report.has_unresolved is True
    assert integrity.Q_S2_4 in report.unresolved_codes


def test_usable_manifest_with_matching_file_is_fully_verified(tmp_path):
    d = tmp_path / "pack"
    d.mkdir(parents=True, exist_ok=True)
    content = b"node-content"
    (d / "a.json").write_bytes(content)
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {"files": {"a.json": _sha256(content)}},
        },
    )
    report = integrity.verify_integrity(str(d), source_class=manifest.SOURCE_USER)
    assert report.manifest_usable is True
    assert report.undeclared == ()
    assert report.policy == integrity.POLICY_VERIFIED
    assert report.blocked is False
    assert report.has_unresolved is False
    assert report.unresolved_codes == ()
    assert report.files[0].status == integrity.VERIFY_VERIFIED


def test_usable_manifest_mismatch_blocks(tmp_path):
    d = tmp_path / "pack"
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.json").write_bytes(b"actual")
    _write_manifest(
        d,
        {"schema_version": 1, "integrity": {"files": {"a.json": _HEX_A}}},
    )
    report = integrity.verify_integrity(str(d), source_class=manifest.SOURCE_USER)
    assert report.files[0].status == integrity.VERIFY_MISMATCHED
    assert report.policy == integrity.POLICY_BLOCK
    assert report.blocked is True


def test_report_field_names_and_scope(tmp_path):
    d = _zero_dir(tmp_path)
    report = integrity.verify_integrity(
        d, source_class=manifest.SOURCE_USER, manifest_result=manifest.load_manifest(d)
    )
    assert report.coverage_scope == "json_only"
    assert hasattr(report, "undeclared")
    assert not hasattr(report, "undecided")


def test_report_issues_are_integrity_issues(tmp_path):
    # F-1 (P7-B4.13): S1 ManifestIssue objects are normalized to the single
    # public IntegrityIssue contract at the report boundary.
    d = tmp_path / "pack"
    _write_manifest(
        d,
        {
            "schema_version": 1,
            "integrity": {"files": {"a.json": _HEX_A}},
            "unexpected_field": True,  # S1 emits an "unknown_field" issue (U-9)
        },
    )
    report = integrity.verify_integrity(str(d), source_class=manifest.SOURCE_USER)
    assert report.issues, "expected at least one S1-originated issue"
    assert all(isinstance(issue, integrity.IntegrityIssue) for issue in report.issues)
    assert not any(isinstance(issue, manifest.ManifestIssue) for issue in report.issues)
    unknown = next(i for i in report.issues if i.code == "unknown_field")
    assert unknown.unresolved == "U-9"  # field preservation
    assert isinstance(unknown.message, str) and unknown.message


def test_to_integrity_issue_preserves_all_fields():
    original = manifest.ManifestIssue("some_code", "some message", unresolved="U-1")
    normalized = integrity._to_integrity_issue(original)
    assert isinstance(normalized, integrity.IntegrityIssue)
    assert (normalized.code, normalized.message, normalized.unresolved) == (
        "some_code",
        "some message",
        "U-1",
    )
    # Idempotent for issues already in the public contract.
    assert integrity._to_integrity_issue(normalized) is normalized


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------


def _report_for(tmp_path, obj, *, source_class, platform=None, env=None):
    d = tmp_path / f"p_{len(list(tmp_path.iterdir()))}"
    _write_manifest(d, obj)
    result = manifest.load_manifest(str(d), platform=platform, env=env)
    return integrity.verify_integrity(
        str(d), source_class=source_class, manifest_result=result
    )


def test_invariant_blocked_iff_any_block(tmp_path):
    reports = [
        _report_for(tmp_path, {"schema_version": 1, "integrity": {"files": {}}},
                    source_class=manifest.SOURCE_EXTERNAL),
        _report_for(tmp_path, {"schema_version": 1, "integrity": {"files": {}}},
                    source_class=manifest.SOURCE_USER),
        _report_for(tmp_path, {"schema_version": 1, "tags": ["x"]},
                    source_class=manifest.SOURCE_USER),
    ]
    for report in reports:
        outcomes = [report.manifest_outcome.policy] + [p.policy for p in report.policies]
        assert report.blocked == (integrity.POLICY_BLOCK in outcomes)


def test_invariant_unresolved_visible_under_block(tmp_path):
    d = tmp_path / "pack"
    d.mkdir()
    (d / "x.json").write_text("{}", encoding="utf-8")
    result = manifest.load_manifest(str(d))
    report = integrity.verify_integrity(
        str(d), source_class=manifest.SOURCE_EXTERNAL, manifest_result=result
    )
    assert report.policy == integrity.POLICY_BLOCK
    assert report.has_unresolved is True
    assert integrity.Q_S2_6 in report.unresolved_codes


def test_invariant_verified_iff_no_block_no_unresolved(tmp_path):
    d = tmp_path / "pack"
    d.mkdir(parents=True, exist_ok=True)
    content = b"ok"
    (d / "a.json").write_bytes(content)
    _write_manifest(
        d, {"schema_version": 1, "integrity": {"files": {"a.json": _sha256(content)}}}
    )
    report = integrity.verify_integrity(str(d), source_class=manifest.SOURCE_USER)
    assert report.policy == integrity.POLICY_VERIFIED
    assert report.blocked is False
    assert report.has_unresolved is False


def test_zero_file_uses_manifest_outcome_only(tmp_path):
    d = _zero_dir(tmp_path)
    result = manifest.load_manifest(d)
    report = integrity.verify_integrity(
        d, source_class=manifest.SOURCE_USER, manifest_result=result
    )
    assert report.files == ()
    assert report.policies == ()
    assert report.policy == report.manifest_outcome.policy


# ---------------------------------------------------------------------------
# Reviewed import direction
# ---------------------------------------------------------------------------


def test_manifest_does_not_import_integrity():
    source = Path(manifest.__file__).read_text(encoding="utf-8")
    assert re.search(r"^\s*(from|import)\s+.*integrity", source, re.MULTILINE) is None


def test_integrity_imports_manifest():
    assert integrity.manifest is manifest
