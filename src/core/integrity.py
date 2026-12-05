"""
Standalone file-integrity verification for Vibrante-Node (P7-B4.11 / S2).

STANDALONE MODULE
-----------------
This module is intentionally independent of ``src.core.registry`` and of node
execution. It performs SHA-256 file reads and computes *facts* (raw verification
results) plus an *explicit, undecided-aware* policy projection. It does **not**
wire itself into the loader, does not mutate the registry, does not execute node
code, and does not perform signature verification.

Import direction (reviewed, R5/R6): ``integrity`` may import ``manifest``;
``manifest`` must never import ``integrity``. Only ``manifest`` is imported here.

FACTS vs POLICY
---------------
- ``FileVerification.status`` (``VERIFY_*``) is an immutable *fact*. A mismatch is
  never rewritten by policy.
- ``FilePolicy``/``ManifestOutcome``/``PolicyEvaluation``/``IntegrityReport``
  (``POLICY_*``) are the *policy projection*. Policy is confined to
  :func:`evaluate_manifest_outcome` and :func:`apply_source_class_policy`.

UNRESOLVED OWNER DECISIONS (NOT decided here)
---------------------------------------------
Every cell that an owner has not approved resolves to ``unresolved`` carrying the
exact question/decision identifier (``Q-S2-1``..``Q-S2-9``, ``U-1``..``U-11``,
``EXP-COLLISION``) or the documented non-numbered ``UNDECIDED`` marker. The
``warn_allow`` and ``allow`` policy values are **reserved** and are never emitted
until an owner decision resolves a cell.

Scope: ``coverage_scope = "json_only"`` (``.py`` / ``plugins/houdini/*`` coverage
is explicitly unresolved, Q-S2-7). A green report is therefore not whole-package
verification.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Tuple

from src.core import manifest

__all__ = [
    "ALGORITHM",
    "DEFAULT_CHUNK_SIZE",
    "SUPPORTED_ALGORITHMS",
    "COVERAGE_SCOPE",
    # VERIFY_* (raw facts)
    "VERIFY_VERIFIED",
    "VERIFY_MISSING",
    "VERIFY_UNREADABLE",
    "VERIFY_MISMATCHED",
    "VERIFY_MALFORMED",
    "VERIFY_UNVERIFIED",
    "VERIFY_ESCAPE",
    "VERIFY_NOT_A_FILE",
    "VERIFY_UNSTABLE",
    "VERIFY_UNSUPPORTED",
    "VERIFY_TOO_LARGE",
    # POLICY_* (projection)
    "POLICY_VERIFIED",
    "POLICY_BLOCK",
    "POLICY_UNRESOLVED",
    "POLICY_WARN_ALLOW",
    "POLICY_ALLOW",
    "POLICY_PRECEDENCE",
    # manifest outcome reasons
    "MANIFEST_REASON_ABSENT",
    "MANIFEST_REASON_MALFORMED",
    "MANIFEST_REASON_UNSUPPORTED",
    "MANIFEST_REASON_OVERSIZED",
    "MANIFEST_REASON_UNREADABLE",
    "MANIFEST_REASON_MISSING_INTEGRITY",
    "MANIFEST_REASON_EMPTY_MAP",
    "MANIFEST_REASON_COLLISION_UNUSABLE",
    "MANIFEST_REASON_USABLE",
    "MANIFEST_REASON_INCONSISTENT",
    "MANIFEST_REASON_UNKNOWN_STATUS",
    "MANIFEST_REASONS",
    "MANIFEST_REASONS_POLICY",
    "MANIFEST_REASONS_INVALID",
    # unresolved identifiers
    "Q_S2_1",
    "Q_S2_2",
    "Q_S2_3",
    "Q_S2_4",
    "Q_S2_5",
    "Q_S2_6",
    "Q_S2_7",
    "Q_S2_8",
    "Q_S2_9",
    "U1",
    "UNDECIDED_CODE",
    # errors
    "ManifestContractError",
    # dataclasses
    "FileFingerprint",
    "FileHashResult",
    "FileVerification",
    "FilePolicy",
    "ManifestFacts",
    "ManifestOutcome",
    "PolicyEvaluation",
    "IntegrityIssue",
    "IntegrityReport",
    # functions
    "hash_file",
    "hash_fileobj",
    "fingerprint_file",
    "verify_file",
    "verify_files",
    "collect_undeclared",
    "undeclared_verifications",
    "classify_manifest_facts",
    "evaluate_manifest_outcome",
    "apply_source_class_policy",
    "verify_integrity",
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALGORITHM: str = manifest.ALGORITHM  # "sha256" (single source of truth)
DEFAULT_CHUNK_SIZE: int = 65536  # bounded-memory streaming read size
SUPPORTED_ALGORITHMS: frozenset = frozenset({ALGORITHM})
COVERAGE_SCOPE: str = "json_only"

# Raw verification facts (audit trail; never rewritten by policy).
VERIFY_VERIFIED: str = "verified"
VERIFY_MISSING: str = "missing"
VERIFY_UNREADABLE: str = "unreadable"
VERIFY_MISMATCHED: str = "mismatched"
VERIFY_MALFORMED: str = "malformed"
VERIFY_UNVERIFIED: str = "unverified"
VERIFY_ESCAPE: str = "escape"
VERIFY_NOT_A_FILE: str = "not_a_file"
VERIFY_UNSTABLE: str = "unstable"
VERIFY_UNSUPPORTED: str = "unsupported"
VERIFY_TOO_LARGE: str = "too_large"

# Policy projection values. ``warn_allow``/``allow`` are reserved: no code path
# emits them until an owner decision resolves a policy cell.
POLICY_VERIFIED: str = "verified"
POLICY_BLOCK: str = "block"
POLICY_UNRESOLVED: str = "unresolved"
POLICY_WARN_ALLOW: str = "warn_allow"
POLICY_ALLOW: str = "allow"

# Strictest first.
POLICY_PRECEDENCE: Tuple[str, ...] = (
    POLICY_BLOCK,
    POLICY_UNRESOLVED,
    POLICY_WARN_ALLOW,
    POLICY_ALLOW,
    POLICY_VERIFIED,
)

# Manifest-outcome reasons (stable discriminators).
MANIFEST_REASON_ABSENT: str = "absent"
MANIFEST_REASON_MALFORMED: str = "malformed"
MANIFEST_REASON_UNSUPPORTED: str = "unsupported"
MANIFEST_REASON_OVERSIZED: str = "oversized"
MANIFEST_REASON_UNREADABLE: str = "unreadable"
MANIFEST_REASON_MISSING_INTEGRITY: str = "missing_integrity_section"
MANIFEST_REASON_EMPTY_MAP: str = "empty_map"
MANIFEST_REASON_COLLISION_UNUSABLE: str = "collision_unusable"
MANIFEST_REASON_USABLE: str = "usable_manifest"
MANIFEST_REASON_INCONSISTENT: str = "inconsistent"
MANIFEST_REASON_UNKNOWN_STATUS: str = "unknown_status"

MANIFEST_REASONS: frozenset = frozenset(
    {
        MANIFEST_REASON_ABSENT,
        MANIFEST_REASON_MALFORMED,
        MANIFEST_REASON_UNSUPPORTED,
        MANIFEST_REASON_OVERSIZED,
        MANIFEST_REASON_UNREADABLE,
        MANIFEST_REASON_MISSING_INTEGRITY,
        MANIFEST_REASON_EMPTY_MAP,
        MANIFEST_REASON_COLLISION_UNUSABLE,
        MANIFEST_REASON_USABLE,
        MANIFEST_REASON_INCONSISTENT,
        MANIFEST_REASON_UNKNOWN_STATUS,
    }
)
MANIFEST_REASONS_POLICY: frozenset = MANIFEST_REASONS - {
    MANIFEST_REASON_INCONSISTENT,
    MANIFEST_REASON_UNKNOWN_STATUS,
}
MANIFEST_REASONS_INVALID: frozenset = frozenset(
    {MANIFEST_REASON_INCONSISTENT, MANIFEST_REASON_UNKNOWN_STATUS}
)

_EXPECTED_STATUSES: frozenset = frozenset(
    {
        manifest.STATUS_OK,
        manifest.STATUS_ABSENT,
        manifest.STATUS_MALFORMED,
        manifest.STATUS_UNSUPPORTED,
        manifest.STATUS_OVERSIZED,
        manifest.STATUS_UNREADABLE,
    }
)

_COLLISION_ISSUE_CODES: frozenset = frozenset(
    {"case_collision", "expansion_key_collision"}
)

# Unresolved owner questions (preserved verbatim; never decided here).
Q_S2_1: str = "Q-S2-1"
Q_S2_2: str = "Q-S2-2"
Q_S2_3: str = "Q-S2-3"
Q_S2_4: str = "Q-S2-4"
Q_S2_5: str = "Q-S2-5"
Q_S2_6: str = "Q-S2-6"
Q_S2_7: str = "Q-S2-7"
Q_S2_8: str = "Q-S2-8"
Q_S2_9: str = "Q-S2-9"

# U-1 is the only numbered owner decision referenced by this module (malformed
# manifests for non-external directories). It is sourced from the manifest
# module's ``UNRESOLVED_DECISIONS`` so the two modules cannot drift.
U1: str = "U-1"
assert U1 in manifest.UNRESOLVED_DECISIONS  # pragma: no cover - contract guard

# Documented, non-numbered marker for defensive file states that no owner
# question covers. Mirrors the manifest module's ``EXP-COLLISION`` precedent:
# it records an undecided cell rather than inventing policy.
UNDECIDED_CODE: str = "UNDECIDED"

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")

# Module-level open seam so tests can exercise the unreadable path deterministically.
_OPEN = open


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ManifestContractError(Exception):
    """An S1 result violates its documented contract (a defect, not a state).

    Raised only for the non-policy manifest reasons ``inconsistent`` and
    ``unknown_status``. It is **not** an ``OSError``, so it propagates per the
    error taxonomy instead of becoming a verification result; the policy layer
    never invents a decision for such input.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FileFingerprint:
    """Change-detection *heuristic* only -- not cryptographic proof of identity."""

    path: str
    algorithm: str
    size: Optional[int]
    digest: Optional[str]
    mtime_ns: Optional[int]


@dataclass(frozen=True)
class FileHashResult:
    """Raw outcome of hashing a byte stream (no expected value involved)."""

    path: Optional[str]
    algorithm: str
    digest: Optional[str]
    size: Optional[int]
    error: Optional[str] = None
    too_large: bool = False


@dataclass(frozen=True)
class FileVerification:
    """Immutable raw verification *fact* for one declared/undeclared file."""

    path: str
    status: str  # VERIFY_*
    expected: Optional[str]
    actual: Optional[str]
    size: Optional[int]
    algorithm: str
    detail: Optional[str] = None


@dataclass(frozen=True)
class FilePolicy:
    """Policy projection for one file (``POLICY_*`` + unresolved identifier)."""

    path: str
    policy: str
    unresolved: Optional[str]
    reason: str


@dataclass(frozen=True)
class ManifestFacts:
    """Classified manifest facts (status + usability + stable reason)."""

    status: str
    usable: bool
    reason: str


@dataclass(frozen=True)
class ManifestOutcome:
    """Manifest-level policy projection."""

    policy: str
    reason: str
    status: str
    usable: bool
    unresolved: Optional[str] = None


@dataclass(frozen=True)
class PolicyEvaluation:
    """Aggregate of the manifest outcome and every file policy."""

    policy: str
    blocked: bool
    has_unresolved: bool
    unresolved_codes: Tuple[str, ...]
    manifest_outcome: ManifestOutcome
    files: Tuple[FilePolicy, ...]


@dataclass(frozen=True)
class IntegrityIssue:
    """A single structured observation about a verification run."""

    code: str
    message: str
    unresolved: Optional[str] = None


@dataclass(frozen=True)
class IntegrityReport:
    """Deterministic, immutable result of :func:`verify_integrity`."""

    directory: str
    source_class: str
    manifest_status: str
    manifest_usable: bool
    coverage_scope: str
    policy: str
    blocked: bool
    has_unresolved: bool
    unresolved_codes: Tuple[str, ...]
    manifest_outcome: ManifestOutcome
    files: Tuple[FileVerification, ...]
    policies: Tuple[FilePolicy, ...]
    undeclared: Tuple[str, ...]
    issues: Tuple[IntegrityIssue, ...]


def _to_integrity_issue(issue) -> IntegrityIssue:
    """Normalize an issue to the single public ``IntegrityIssue`` contract.

    S1 ``manifest.ManifestIssue`` and S2 ``IntegrityIssue`` carry exactly the same
    three fields (``code``, ``message``, ``unresolved``) and nothing else, so
    normalization preserves every field and intentionally omits no information.
    Consequently ``IntegrityReport.issues`` is always a tuple of ``IntegrityIssue``
    objects, regardless of whether an issue originated in S1 or S2.
    """
    if isinstance(issue, IntegrityIssue):
        return issue
    return IntegrityIssue(
        code=getattr(issue, "code", "issue"),
        message=getattr(issue, "message", ""),
        unresolved=getattr(issue, "unresolved", None),
    )


@dataclass(frozen=True)
class _StatSig:
    size: int
    mtime_ns: int


# ---------------------------------------------------------------------------
# Hashing primitives (bounded memory)
# ---------------------------------------------------------------------------


def _require_algorithm(algorithm: str) -> None:
    if not isinstance(algorithm, str) or algorithm.strip().lower() not in SUPPORTED_ALGORITHMS:
        raise ValueError(f"unsupported algorithm {algorithm!r}; supported: {sorted(SUPPORTED_ALGORITHMS)}")


def _require_chunk_size(chunk_size: int) -> None:
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError(f"chunk_size must be a positive int, got {chunk_size!r}")


def hash_fileobj(
    fileobj,
    *,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
) -> FileHashResult:
    """Hash a binary file object with fixed-size reads.

    Every read uses exactly ``chunk_size`` bytes (never ``read()`` / ``read(-1)``),
    so peak memory is bounded by ``chunk_size`` regardless of file size. Reading
    is refused with ``too_large`` once more than ``max_bytes`` bytes are seen
    (when ``max_bytes`` is not ``None``).
    """
    _require_algorithm(algorithm)
    _require_chunk_size(chunk_size)
    if max_bytes is not None:
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
            raise ValueError(f"max_bytes must be a non-negative int or None, got {max_bytes!r}")

    hasher = hashlib.new(algorithm)
    name = getattr(fileobj, "name", None)
    size = 0
    while True:
        chunk = fileobj.read(chunk_size)
        if not chunk:
            break
        size += len(chunk)
        if max_bytes is not None and size > max_bytes:
            return FileHashResult(name, algorithm, None, size, "exceeds max_bytes", True)
        hasher.update(chunk)
    return FileHashResult(name, algorithm, hasher.hexdigest(), size, None, False)


def hash_file(
    path: str,
    *,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
) -> FileHashResult:
    """Stream-hash a file. Expected ``OSError`` conditions are returned, not raised."""
    _require_algorithm(algorithm)
    _require_chunk_size(chunk_size)
    try:
        with _OPEN(path, "rb") as handle:
            return hash_fileobj(
                handle, algorithm=algorithm, chunk_size=chunk_size, max_bytes=max_bytes
            )
    except OSError as exc:
        return FileHashResult(path, algorithm, None, None, str(exc), False)


def _stat_signature(path: str) -> Optional[_StatSig]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    mtime_ns = getattr(st, "st_mtime_ns", None)
    if mtime_ns is None:  # pragma: no cover - Windows always provides it
        mtime_ns = int(st.st_mtime * 1_000_000_000)
    return _StatSig(int(st.st_size), int(mtime_ns))


def fingerprint_file(
    path: str,
    *,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
) -> FileFingerprint:
    """Return a change-detection fingerprint (heuristic, not proof of identity)."""
    _require_algorithm(algorithm)
    sig = _stat_signature(path)
    if sig is None:
        return FileFingerprint(path, algorithm, None, None, None)
    hashed = hash_file(
        path, algorithm=algorithm, chunk_size=chunk_size, max_bytes=max_bytes
    )
    return FileFingerprint(path, algorithm, sig.size, hashed.digest, sig.mtime_ns)


# ---------------------------------------------------------------------------
# File verification (facts only)
# ---------------------------------------------------------------------------


def verify_file(
    directory: str,
    rel_path: str,
    expected_digest,
    *,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
) -> FileVerification:
    """Verify one declared file against ``expected_digest`` and return a fact.

    Expected filesystem conditions (``OSError``) map to ``missing`` /
    ``not_a_file`` / ``unreadable``. Non-``OSError`` defects propagate.
    Constant-time comparison is used via :func:`hmac.compare_digest`.
    """
    if not isinstance(algorithm, str) or algorithm.strip().lower() not in SUPPORTED_ALGORITHMS:
        return FileVerification(
            rel_path, VERIFY_UNSUPPORTED, None, None, None, str(algorithm),
            f"unsupported algorithm {algorithm!r}",
        )

    expected = manifest.normalize_hash(expected_digest)
    if expected is None:
        return FileVerification(
            rel_path, VERIFY_MALFORMED, None, None, None, algorithm,
            "expected digest is not a 64-char SHA-256 hex value",
        )

    resolution = manifest.resolve_integrity_key(rel_path, directory)
    if not resolution.within or resolution.path is None:
        return FileVerification(
            rel_path, VERIFY_ESCAPE, expected, None, None, algorithm,
            f"key does not resolve inside the manifest directory ({resolution.reason})",
        )
    abs_path = resolution.path

    if os.path.isdir(abs_path):
        return FileVerification(
            rel_path, VERIFY_NOT_A_FILE, expected, None, None, algorithm,
            "path exists but is not a regular file",
        )

    pre = _stat_signature(abs_path)
    if pre is None:
        if not os.path.lexists(abs_path):
            return FileVerification(
                rel_path, VERIFY_MISSING, expected, None, None, algorithm,
                "declared file is absent",
            )
        return FileVerification(
            rel_path, VERIFY_UNREADABLE, expected, None, None, algorithm,
            "cannot stat declared file",
        )

    if max_bytes is not None and pre.size > max_bytes:
        return FileVerification(
            rel_path, VERIFY_TOO_LARGE, expected, None, pre.size, algorithm,
            f"file exceeds max_bytes={max_bytes}",
        )

    try:
        with _OPEN(abs_path, "rb") as handle:
            hashed = hash_fileobj(
                handle, algorithm=algorithm, chunk_size=chunk_size, max_bytes=max_bytes
            )
    except FileNotFoundError:
        return FileVerification(
            rel_path, VERIFY_MISSING, expected, None, None, algorithm,
            "declared file is absent",
        )
    except OSError as exc:
        return FileVerification(
            rel_path, VERIFY_UNREADABLE, expected, None, None, algorithm, str(exc)
        )

    if hashed.too_large:
        return FileVerification(
            rel_path, VERIFY_TOO_LARGE, expected, None, hashed.size, algorithm,
            "file exceeds max_bytes while hashing",
        )
    if hashed.digest is None:
        return FileVerification(
            rel_path, VERIFY_UNREADABLE, expected, None, hashed.size, algorithm, hashed.error
        )

    post = _stat_signature(abs_path)
    if post is None:
        return FileVerification(
            rel_path, VERIFY_UNSTABLE, expected, hashed.digest, hashed.size, algorithm,
            "file could not be re-statted after hashing",
        )
    if post != pre:
        return FileVerification(
            rel_path, VERIFY_UNSTABLE, expected, hashed.digest, hashed.size, algorithm,
            "file changed while it was being hashed",
        )

    status = (
        VERIFY_VERIFIED
        if hmac.compare_digest(hashed.digest, expected)
        else VERIFY_MISMATCHED
    )
    return FileVerification(
        rel_path, status, expected, hashed.digest, hashed.size, algorithm, None
    )


def verify_files(
    directory: str,
    integrity_map: Mapping[str, str],
    *,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
) -> Tuple[FileVerification, ...]:
    """Verify every declared key, deterministically ordered by normalized path."""
    if not isinstance(integrity_map, Mapping):
        return ()
    return tuple(
        verify_file(
            directory, key, integrity_map[key],
            algorithm=algorithm, chunk_size=chunk_size, max_bytes=max_bytes,
        )
        for key in sorted(integrity_map)
    )


def _fold_path_for_platform(path: str, platform: str) -> str:
    """Normalize an integrity path for cross-source comparison.

    Separators are unified to ``/`` on all platforms. On ``nt`` the result is
    additionally case-folded so a single physical file is never both verified
    (through a manifest key) and reported undeclared merely because the manifest
    and the filesystem disagree on letter case. Other platforms keep exact case.
    """
    normalized = path.replace("\\", "/")
    if platform == "nt":
        return normalized.lower()
    return normalized


def collect_undeclared(
    directory: str,
    integrity_map: Mapping[str, str],
    *,
    platform: Optional[str] = None,
) -> Tuple[str, ...]:
    """Enumerated ``.json`` node files not covered by the declared integrity map.

    Comparison is case-insensitive on Windows (E3-D13/U-6 context) and exact
    elsewhere, so a case-only mismatch between a manifest key and an on-disk file
    does not double-count one physical file. Original on-disk spelling is
    preserved in the returned paths for diagnostics. This does not affect
    canonical containment, symlink rejection, or collision handling, which are
    all performed by ``manifest``.
    """
    plat = os.name if platform is None else platform
    declared = set()
    if isinstance(integrity_map, Mapping):
        for key in integrity_map:
            if isinstance(key, str):
                declared.add(_fold_path_for_platform(key, plat))
    return tuple(
        path
        for path in manifest.enumerate_node_files(directory)
        if _fold_path_for_platform(path, plat) not in declared
    )


def undeclared_verifications(
    directory: str, rel_paths: Sequence[str], *, algorithm: str = ALGORITHM
) -> Tuple[FileVerification, ...]:
    """Represent undeclared files as ``unverified`` facts (no expected digest)."""
    return tuple(
        FileVerification(
            path, VERIFY_UNVERIFIED, None, None, None, algorithm,
            "no expected digest (undeclared file)",
        )
        for path in rel_paths
    )


# ---------------------------------------------------------------------------
# Defensive manifest classification
# ---------------------------------------------------------------------------


def classify_manifest_facts(result: manifest.ManifestLoadResult) -> ManifestFacts:
    """Total, defensive classification of an S1 result. Never raises.

    Unknown statuses and combinations S1 cannot produce are reported as explicit
    non-policy reasons (``inconsistent`` / ``unknown_status``); they are never
    silently mapped to ``collision_unusable`` or any other usable-policy case.
    """
    st = result.status
    usable = result.usable_for_integrity
    info = result.info

    if st not in _EXPECTED_STATUSES:
        return ManifestFacts(st, usable, MANIFEST_REASON_UNKNOWN_STATUS)

    if st == manifest.STATUS_ABSENT:
        return ManifestFacts(st, usable, MANIFEST_REASON_ABSENT)
    if st == manifest.STATUS_MALFORMED:
        return ManifestFacts(st, usable, MANIFEST_REASON_MALFORMED)
    if st == manifest.STATUS_UNSUPPORTED:
        return ManifestFacts(st, usable, MANIFEST_REASON_UNSUPPORTED)
    if st == manifest.STATUS_OVERSIZED:
        return ManifestFacts(st, usable, MANIFEST_REASON_OVERSIZED)
    if st == manifest.STATUS_UNREADABLE:
        return ManifestFacts(st, usable, MANIFEST_REASON_UNREADABLE)

    # st is exactly STATUS_OK from here on.
    integrity = info.integrity if info is not None else None

    if usable:
        # S1: usable=True requires info, a non-empty map, and no collision.
        if info is None or integrity is None or not integrity.files:
            return ManifestFacts(st, usable, MANIFEST_REASON_INCONSISTENT)
        if any(issue.code in _COLLISION_ISSUE_CODES for issue in result.issues):
            # Defensive: genuine S1 never reports usable=True with a collision.
            return ManifestFacts(st, usable, MANIFEST_REASON_INCONSISTENT)
        return ManifestFacts(st, usable, MANIFEST_REASON_USABLE)

    # usable is False and status is OK -> exactly one of three well-defined cases.
    if info is None:
        return ManifestFacts(st, usable, MANIFEST_REASON_INCONSISTENT)
    if integrity is None:
        return ManifestFacts(st, usable, MANIFEST_REASON_MISSING_INTEGRITY)
    if not integrity.files:
        return ManifestFacts(st, usable, MANIFEST_REASON_EMPTY_MAP)
    if any(issue.code in _COLLISION_ISSUE_CODES for issue in result.issues):
        return ManifestFacts(st, usable, MANIFEST_REASON_COLLISION_UNUSABLE)
    # Non-empty map, not usable, but not demonstrably collision-unusable.
    return ManifestFacts(st, usable, MANIFEST_REASON_INCONSISTENT)


# ---------------------------------------------------------------------------
# Policy projection
# ---------------------------------------------------------------------------


def _manifest_unresolved_for_non_external(reason: str) -> str:
    if reason == MANIFEST_REASON_MALFORMED:
        return U1
    if reason in (MANIFEST_REASON_MISSING_INTEGRITY, MANIFEST_REASON_EMPTY_MAP,
                  MANIFEST_REASON_COLLISION_UNUSABLE):
        return Q_S2_4
    return Q_S2_1


def evaluate_manifest_outcome(*, source_class: str, facts: ManifestFacts) -> ManifestOutcome:
    """Project manifest-level facts to a policy value (never invents policy)."""
    if facts.reason in MANIFEST_REASONS_INVALID:
        raise ManifestContractError(
            facts.reason, f"status={facts.status!r} usable={facts.usable!r}"
        )
    if facts.reason not in MANIFEST_REASONS_POLICY:  # pragma: no cover - contract guard
        raise ManifestContractError(facts.reason, "reason is not a known policy reason")

    if facts.reason == MANIFEST_REASON_USABLE:
        return ManifestOutcome(POLICY_VERIFIED, facts.reason, facts.status, facts.usable, None)

    if source_class == manifest.SOURCE_EXTERNAL:
        # E3-D12: external fails closed for every non-usable manifest.
        return ManifestOutcome(POLICY_BLOCK, facts.reason, facts.status, facts.usable, None)

    code = _manifest_unresolved_for_non_external(facts.reason)
    return ManifestOutcome(POLICY_UNRESOLVED, facts.reason, facts.status, facts.usable, code)


def _file_policy(verification: FileVerification, source_class: str) -> FilePolicy:
    st = verification.status
    path = verification.path

    if st == VERIFY_VERIFIED:
        return FilePolicy(path, POLICY_VERIFIED, None, "hash matches the declared value")

    if st == VERIFY_UNVERIFIED:
        # Undeclared file: whether a missing hash is covered is an owner question.
        code = Q_S2_6 if source_class == manifest.SOURCE_EXTERNAL else Q_S2_5
        return FilePolicy(path, POLICY_UNRESOLVED, code, "no expected digest (undeclared)")

    if st == VERIFY_TOO_LARGE:
        # Q-S2-8 covers the max-size mandate *and* the too_large policy.
        return FilePolicy(path, POLICY_UNRESOLVED, Q_S2_8, "file exceeds max_bytes")

    if source_class == manifest.SOURCE_EXTERNAL:
        # E3-D5/E3-D12: only a verified hash is acceptable for external sources.
        return FilePolicy(
            path, POLICY_BLOCK, None,
            f"external source requires successful verification (got {st})",
        )

    # Non-external source classes.
    if st == VERIFY_MISMATCHED:
        return FilePolicy(path, POLICY_BLOCK, None, "declared hash mismatch (E3-D1)")
    if st == VERIFY_ESCAPE:
        return FilePolicy(path, POLICY_BLOCK, None, "key escapes the manifest directory (E3-D13)")
    if st == VERIFY_MISSING:
        return FilePolicy(path, POLICY_UNRESOLVED, Q_S2_2, "declared file is absent")
    if st in (VERIFY_UNREADABLE, VERIFY_UNSTABLE, VERIFY_NOT_A_FILE):
        return FilePolicy(
            path, POLICY_UNRESOLVED, Q_S2_3,
            f"declared file is not a plain readable file ({st})",
        )
    # Defensive/uncovered states (unreachable for genuine declared files).
    return FilePolicy(
        path, POLICY_UNRESOLVED, UNDECIDED_CODE, f"verification state not owner-decided ({st})"
    )


def apply_source_class_policy(
    verifications: Sequence[FileVerification],
    *,
    source_class: str,
    facts: ManifestFacts,
) -> PolicyEvaluation:
    """Aggregate the manifest outcome and every file policy deterministically."""
    manifest_outcome = evaluate_manifest_outcome(source_class=source_class, facts=facts)
    files = tuple(_file_policy(v, source_class) for v in verifications)

    outcomes = (manifest_outcome,) + files
    policies = [o.policy for o in outcomes]
    unresolved_codes = tuple(
        sorted({o.unresolved for o in outcomes if o.unresolved})
    )
    policy = next(p for p in POLICY_PRECEDENCE if p in set(policies))
    blocked = any(p == POLICY_BLOCK for p in policies)
    has_unresolved = any(p == POLICY_UNRESOLVED for p in policies)
    return PolicyEvaluation(
        policy=policy,
        blocked=blocked,
        has_unresolved=has_unresolved,
        unresolved_codes=unresolved_codes,
        manifest_outcome=manifest_outcome,
        files=files,
    )


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def verify_integrity(
    directory: str,
    *,
    source_class: Optional[str] = None,
    bundled_root: Optional[str] = None,
    user_root: Optional[str] = None,
    algorithm: str = ALGORITHM,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = None,
    platform: Optional[str] = None,
    manifest_result: Optional[manifest.ManifestLoadResult] = None,
) -> IntegrityReport:
    """Verify the ``.json`` node files of ``directory`` and project policy.

    Read-only and non-executing. If ``manifest_result`` is supplied it is used
    instead of re-loading; otherwise ``manifest.load_manifest(directory,
    platform=platform)`` is called. If ``source_class`` is ``None`` it is derived
    from ``bundled_root``/``user_root`` plus the manifest's tighten-only
    declaration. ``platform`` (default: the running host) is a deterministic seam
    forwarded to manifest loading and to case-insensitive undeclared-file
    reconciliation on Windows.
    """
    result = (
        manifest_result
        if manifest_result is not None
        else manifest.load_manifest(directory, platform=platform)
    )

    if source_class is None:
        location = manifest.classify_source(
            directory, bundled_root=bundled_root, user_root=user_root
        )
        source_class = manifest.tighten_source_class(location, result.info)

    facts = classify_manifest_facts(result)

    declared = {}
    if result.info is not None and result.info.integrity is not None:
        declared = dict(result.info.integrity.files)

    verifications = list(
        verify_files(
            directory, declared,
            algorithm=algorithm, chunk_size=chunk_size, max_bytes=max_bytes,
        )
    )
    undeclared = collect_undeclared(directory, declared, platform=platform)
    verifications.extend(undeclared_verifications(directory, undeclared, algorithm=algorithm))

    evaluation = apply_source_class_policy(
        verifications, source_class=source_class, facts=facts
    )

    issues = [_to_integrity_issue(issue) for issue in result.issues]
    undeclared_code = (
        Q_S2_6 if source_class == manifest.SOURCE_EXTERNAL else Q_S2_5
    )
    for path in undeclared:
        issues.append(
            IntegrityIssue(
                "undeclared_file",
                f"{path} is not covered by the manifest integrity map",
                unresolved=undeclared_code,
            )
        )

    return IntegrityReport(
        directory=directory,
        source_class=source_class,
        manifest_status=result.status,
        manifest_usable=facts.usable,
        coverage_scope=COVERAGE_SCOPE,
        policy=evaluation.policy,
        blocked=evaluation.blocked,
        has_unresolved=evaluation.has_unresolved,
        unresolved_codes=evaluation.unresolved_codes,
        manifest_outcome=evaluation.manifest_outcome,
        files=tuple(verifications),
        policies=evaluation.files,
        undeclared=undeclared,
        issues=tuple(issues),
    )
