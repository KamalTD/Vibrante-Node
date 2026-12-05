"""
Manifest parsing and discovery for Vibrante-Node (P7-B4.10 / E3-D12..E3-D17).

STANDALONE MODULE
-----------------
This module is intentionally independent of ``src.core.registry`` and of the
future ``src.core.integrity`` module. It performs *no* SHA-256 file reads, no
registry mutation, and no enforcement: it only parses/validates the
``vibrante-nodes.manifest`` sidecar and classifies directories/keys. The registry
will orchestrate it in a separately authorized task.

Manifest fields are DATA ONLY. No field is ever executed, and no field triggers
plugin entry-point execution.

OWNER-APPROVED FOR DESIGN (P7-B4.5.9)
-------------------------------------
- Filename ``vibrante-nodes.manifest`` (no ``.json`` extension on purpose, so the
  existing node walker -- which matches ``.json`` -- never treats it as a node).
- JSON field ``schema_version``.
- Max size 1 MiB, enforced with a bounded read of at most 1 MiB + 1 byte.
- Integrity-map keys: normalized relative POSIX paths.
- Reject absolute / drive / UNC / traversal / resolved-symlink-escape keys.
- Duplicate JSON keys: warn, last occurrence wins.
- Windows matching is case-insensitive, with case-only collisions reported.
- Environment expansion: ``${VAR}`` and ``$VAR`` everywhere; ``%VAR%`` on Windows
  only; ``$$`` -> literal ``$``; undefined or malformed variables cause the
  affected path entry to be skipped with a warning; expansion happens before
  normalization, canonicalization, and trusted-root classification.
- A manifest may tighten classification to ``external`` but must never grant
  ``bundled`` or ``user`` trust.
- Integrity-map keys are passed through the same expansion (E3-D14) *before*
  normalization and containment, so a key is only ever validated
  post-expansion. An undefined or malformed expression skips the entry with a
  structured issue; unresolved variable syntax is never accepted as a literal
  path.
- Case-only collisions are detected on the *normalized* keys (M2), so
  ``A/./b.json`` and ``a/b.json`` collide on Windows.
- An empty, well-formed ``integrity.files`` map is not usable for verification
  (M3) and emits ``empty_integrity_map``; ``status`` remains ``ok``.
- A map with an unresolved key collision (case-only ``U-6`` or post-expansion
  ``EXP-COLLISION``) is likewise not usable (R4); ``status`` remains ``ok``.

UNRESOLVED (P7-B4.5.9) -- NOT decided here
------------------------------------------
Unresolved cases are recorded as issues carrying an ``unresolved`` code (``U-x``
or ``EXP-COLLISION``) instead of inventing behavior. See
``UNRESOLVED_DECISIONS``. This module does not enforce any registry-level policy
(block vs fallback); it only reports facts.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MANIFEST_NAME: str = "vibrante-nodes.manifest"
SCHEMA_VERSION: int = 1
MAX_MANIFEST_BYTES: int = 1024 * 1024  # 1 MiB
ALGORITHM: str = "sha256"

# Source classifications (E3-D12).
SOURCE_BUNDLED: str = "bundled"
SOURCE_USER: str = "user"
SOURCE_THIRD_PARTY: str = "third_party"
SOURCE_EXTERNAL: str = "external"

# Load-status values (coarse classification; the registry decides enforcement).
STATUS_OK: str = "ok"
STATUS_ABSENT: str = "absent"
STATUS_MALFORMED: str = "malformed"
STATUS_UNSUPPORTED: str = "unsupported"
STATUS_OVERSIZED: str = "oversized"
STATUS_UNREADABLE: str = "unreadable"

# Unresolved-case identifier for post-expansion normalization collisions. This is
# deliberately not a numbered ``U-x`` owner decision: the owner list does not
# cover it, so it is documented, reported, and left undecided.
EXP_COLLISION_CODE: str = "EXP-COLLISION"

# Unresolved owner decisions (P7-B4.5.9). Exposed so callers cannot mistake an
# unresolved case for settled behavior.
UNRESOLVED_DECISIONS: Mapping[str, str] = {
    "U-1": "Malformed manifests for non-external directories: fallback vs block.",
    "U-2": "Invalid or trust-granting source_class values.",
    "U-3": "Scope of a manifest-declared external classification (beyond its own dir).",
    "U-4": "Missing hashes for files added after manifest generation.",
    "U-5": "Interaction between newly added files and duplicate node_id resolution.",
    "U-6": "Case-distinct files on filesystems that permit them.",
    "U-7": "Whether duplicate JSON keys should do anything beyond warning and last-wins.",
    "U-8": "Edge cases involving $$ combinations.",
    "U-9": "Unapproved schema fields or aliases.",
    EXP_COLLISION_CODE: "Two distinct integrity keys collapsing to one normalized key "
    "after environment expansion has no approved winner.",
}

_KNOWN_TOP_LEVEL = frozenset(
    {"schema_version", "algorithm", "min_core_version", "tags", "source_class", "integrity"}
)
_KNOWN_INTEGRITY = frozenset({"algorithm", "files", "signature"})

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

_MISSING = object()

# Reason -> issue code for a rejected integrity key.
_KEY_REASON_CODE = {
    "empty": "invalid_key",
    "absolute": "absolute_key",
    "unc": "unc_key",
    "drive": "drive_key",
    "traversal": "traversal_key",
}


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ManifestIssue:
    """A single non-fatal or fatal observation about a manifest."""

    code: str
    message: str
    unresolved: Optional[str] = None  # "U-x" when the case is not owner-decided


@dataclass(frozen=True)
class ManifestIntegrity:
    """Parsed integrity section (no verification is performed here)."""

    algorithm: str
    files: Mapping[str, str]  # normalized relative POSIX path -> lowercase hex
    signature: Optional[Any] = None  # reserved; always None in this phase


@dataclass(frozen=True)
class ManifestInfo:
    """Best-effort, validated view of a manifest (populated when schema is ok)."""

    path: str
    directory: str
    schema_version: int
    algorithm: str
    min_core_version: Optional[str]
    tags: Tuple[str, ...]
    source_class: Optional[str]
    integrity: Optional[ManifestIntegrity]
    integrity_usable: bool
    issues: Tuple[ManifestIssue, ...] = ()


@dataclass(frozen=True)
class ManifestLoadResult:
    """Outcome of :func:`load_manifest`. Never raises."""

    status: str
    path: Optional[str]
    info: Optional[ManifestInfo]
    issues: Tuple[ManifestIssue, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK

    @property
    def usable_for_integrity(self) -> bool:
        """True only when a non-empty, collision-free integrity map is present.

        Semantics (M3/R4): ``integrity.files`` must be present, contain at least
        one entry that survived validation, and contain no unresolved key
        collision (Windows case-only collisions or post-expansion exact
        collisions). An empty map or a collided map verifies nothing
        deterministically and is therefore **not** usable; ``status`` stays
        ``ok`` because the manifest is still well-formed. Enforcement policy
        (block vs fallback per source class) remains the registry's
        responsibility.
        """
        return (
            self.status == STATUS_OK
            and self.info is not None
            and self.info.integrity_usable
        )


@dataclass(frozen=True)
class ExpansionResult:
    """Result of environment-variable expansion over a raw path string."""

    value: str
    unresolved: Tuple[str, ...] = ()
    malformed: Tuple[str, ...] = ()

    @property
    def has_unresolved(self) -> bool:
        return bool(self.unresolved) or bool(self.malformed)


@dataclass(frozen=True)
class KeyValidation:
    """Syntactic validation of an integrity-map key."""

    normalized: Optional[str]
    reason: Optional[str]  # None when valid


@dataclass(frozen=True)
class KeyResolution:
    """Syntactic + filesystem (symlink-aware) resolution of an integrity key."""

    normalized: Optional[str]
    path: Optional[str]
    reason: Optional[str]
    within: bool


# ---------------------------------------------------------------------------
# Environment-variable expansion (E3-D14)
# ---------------------------------------------------------------------------


def expand_env(
    raw: str,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> ExpansionResult:
    """Expand ``${VAR}`` / ``$VAR`` (all platforms) and ``%VAR%`` (Windows only).

    - ``$$`` becomes a literal ``$``.
    - Undefined variables are recorded in ``unresolved`` and left in place.
    - Malformed syntax (e.g. an unclosed ``${`` or ``%``) is recorded in
      ``malformed`` and left in place.
    Expansion is performed *before* any normalization/classification.
    """
    envmap: Mapping[str, str] = os.environ if env is None else env
    plat = os.name if platform is None else platform

    out: List[str] = []
    unresolved: List[str] = []
    malformed: List[str] = []

    def _substitute(name: str, token: str) -> None:
        if name in envmap:
            out.append(str(envmap[name]))
        else:
            out.append(token)
            unresolved.append(name)

    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "$":
            nxt = raw[i + 1] if i + 1 < n else ""
            if nxt == "$":
                out.append("$")
                i += 2
                continue
            if nxt == "{":
                close = raw.find("}", i + 2)
                if close == -1:
                    malformed.append(raw[i:])
                    out.append(raw[i:])
                    break
                name = raw[i + 2 : close]
                if not name:
                    malformed.append(raw[i : close + 1])
                    out.append(raw[i : close + 1])
                else:
                    _substitute(name, raw[i : close + 1])
                i = close + 1
                continue
            match = _NAME_RE.match(raw, i + 1)
            if match:
                name = match.group(0)
                _substitute(name, raw[i : i + 1 + len(name)])
                i += 1 + len(name)
                continue
            out.append("$")
            i += 1
            continue
        if ch == "%" and plat == "nt":
            close = raw.find("%", i + 1)
            if close == -1 or close == i + 1:
                malformed.append(raw[i:])
                out.append(raw[i:])
                break
            name = raw[i + 1 : close]
            _substitute(name, raw[i : close + 1])
            i = close + 1
            continue
        out.append(ch)
        i += 1

    return ExpansionResult("".join(out), tuple(unresolved), tuple(malformed))


def resolve_path(
    raw: str,
    base_dir: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> Tuple[Optional[str], ExpansionResult]:
    """Expand then normalize a path. Returns ``(normalized_path_or_None, expansion)``.

    ``None`` is returned when expansion left unresolved/malformed syntax -- the
    caller must skip the entry (a path with unresolved variable syntax is never
    used).
    """
    expansion = expand_env(raw, env=env, platform=platform)
    if expansion.has_unresolved:
        return None, expansion
    path = expansion.value
    if base_dir is not None and not os.path.isabs(path):
        path = os.path.join(base_dir, path)
    return os.path.normpath(path), expansion


# ---------------------------------------------------------------------------
# Integrity-key validation (E3-D13)
# ---------------------------------------------------------------------------


def validate_key(key: Any) -> KeyValidation:
    """Syntactically validate an integrity-map key.

    Accepts only normalized relative POSIX paths. Rejects empty keys, absolute
    paths, drive paths, UNC paths, and traversal that escapes the tree.
    """
    if not isinstance(key, str) or key == "":
        return KeyValidation(None, "empty")
    k = key.replace("\\", "/")
    if k.startswith("//"):
        return KeyValidation(None, "unc")
    if k.startswith("/"):
        return KeyValidation(None, "absolute")
    if _DRIVE_RE.match(k):
        return KeyValidation(None, "drive")
    normalized = posixpath.normpath(k)
    if normalized in (".", "..") or normalized.startswith("../") or normalized.startswith("/"):
        return KeyValidation(None, "traversal")
    return KeyValidation(normalized, None)


def is_within(base: str, target: str) -> bool:
    """True when ``target`` is inside ``base`` after realpath + normcase."""
    try:
        base_real = os.path.normcase(os.path.realpath(base))
        target_real = os.path.normcase(os.path.realpath(target))
    except (OSError, ValueError):
        return False
    if base_real == target_real:
        return True
    try:
        return os.path.commonpath([base_real, target_real]) == base_real
    except ValueError:
        return False


def resolve_integrity_key(key: Any, manifest_dir: str) -> KeyResolution:
    """Validate a key and confirm it resolves inside ``manifest_dir``.

    The filesystem check uses ``realpath`` so a symlink that escapes the
    manifest directory is rejected even when the key is syntactically relative.
    """
    kv = validate_key(key)
    if kv.normalized is None:
        return KeyResolution(None, None, kv.reason, False)
    abs_path = os.path.join(manifest_dir, *kv.normalized.split("/"))
    if not is_within(manifest_dir, abs_path):
        return KeyResolution(kv.normalized, abs_path, "escape", False)
    return KeyResolution(kv.normalized, abs_path, None, True)


def detect_case_collisions(
    keys: Any,
    *,
    platform: Optional[str] = None,
) -> List[Tuple[str, str]]:
    """Return case-only collisions between keys on case-insensitive platforms.

    On non-Windows platforms this returns an empty list. On Windows, keys that
    fold to the same value (lower-cased, with ``/`` and ``\\`` treated as the
    same separator) but differ in original spelling are reported as
    ``(first_seen, colliding)`` pairs. Folding is derived from the explicit
    ``platform`` argument, not the running host, so behavior and tests are
    deterministic across machines. The *handling* of such collisions remains an
    unresolved owner decision (``U-6``).
    """
    plat = os.name if platform is None else platform
    if plat != "nt":
        return []
    seen: Dict[str, str] = {}
    collisions: List[Tuple[str, str]] = []
    for key in keys:
        if not isinstance(key, str):
            continue
        folded = key.replace("\\", "/").lower()
        if folded in seen and seen[folded] != key:
            collisions.append((seen[folded], key))
        else:
            seen.setdefault(folded, key)
    return collisions


def normalize_hash(value: Any) -> Optional[str]:
    """Return the lowercase 64-char SHA-256 hex for ``value`` or ``None``."""
    if not isinstance(value, str) or not _HASH_RE.match(value):
        return None
    return value.lower()


# ---------------------------------------------------------------------------
# Classification (E3-D12)
# ---------------------------------------------------------------------------


def classify_source(
    directory: str,
    *,
    bundled_root: Optional[str] = None,
    user_root: Optional[str] = None,
    manifest_declared_external: bool = False,
) -> str:
    """Classify a node directory per the approved location/declaration policy.

    A directory without a manifest is the caller's concern: passing
    ``manifest_declared_external=False`` yields the ``third_party`` default for
    any directory that is outside the trusted roots.
    """
    if manifest_declared_external:
        return SOURCE_EXTERNAL
    if bundled_root is not None and is_within(bundled_root, directory):
        return SOURCE_BUNDLED
    if user_root is not None and is_within(user_root, directory):
        return SOURCE_USER
    return SOURCE_THIRD_PARTY


def tighten_source_class(location_class: str, info: Optional[ManifestInfo]) -> str:
    """Apply a manifest's tighten-only classification.

    A manifest may upgrade a location class to ``external`` but can never grant
    ``bundled``/``user`` trust. Returns the (possibly tightened) class.
    """
    if (
        info is not None
        and info.source_class == SOURCE_EXTERNAL
        and location_class != SOURCE_EXTERNAL
    ):
        return SOURCE_EXTERNAL
    return location_class


# ---------------------------------------------------------------------------
# Discovery / enumeration
# ---------------------------------------------------------------------------


def find_manifest(directory: str) -> Optional[str]:
    """Return the manifest path directly inside ``directory`` (direct child)."""
    if not directory:
        return None
    candidate = os.path.join(directory, MANIFEST_NAME)
    return candidate if os.path.isfile(candidate) else None


def enumerate_node_files(directory: str) -> List[str]:
    """Deterministically enumerate ``.json`` node files as relative POSIX paths.

    Traversal is sorted for determinism (E3-D17) and matches only ``.json`` so a
    ``.manifest`` file is never enumerated as a node.
    """
    results: List[str] = []
    if not isinstance(directory, str) or not os.path.isdir(directory):
        return results
    for root, dirnames, filenames in os.walk(directory):
        dirnames.sort()
        for filename in sorted(filenames):
            if filename.endswith(".json"):
                rel = os.path.relpath(os.path.join(root, filename), directory)
                results.append(rel.replace(os.sep, "/"))
    return results


# ---------------------------------------------------------------------------
# Manifest loading (E3-D15 bounded read; E3-D13/E3-D14 applied)
# ---------------------------------------------------------------------------


def _build_integrity(
    integ: Any,
    directory: str,
    platform: Optional[str],
    issues: List[ManifestIssue],
    *,
    env: Optional[Mapping[str, str]] = None,
) -> Tuple[Optional[ManifestIntegrity], bool, str]:
    if not isinstance(integ, dict):
        issues.append(ManifestIssue("invalid_integrity", "integrity must be an object"))
        return None, False, STATUS_MALFORMED

    for key in integ:
        if key not in _KNOWN_INTEGRITY:
            issues.append(
                ManifestIssue(
                    "unknown_field",
                    f"ignored unknown integrity field {key!r}; fields are never executable",
                    unresolved="U-9",
                )
            )

    declared_algorithm = integ.get("algorithm", None)
    if declared_algorithm is not None:
        if not (
            isinstance(declared_algorithm, str)
            and declared_algorithm.strip().lower() == ALGORITHM
        ):
            issues.append(
                ManifestIssue(
                    "unsupported_algorithm",
                    f"unsupported integrity algorithm {declared_algorithm!r}; only "
                    f"{ALGORITHM!r} is supported",
                )
            )
            return None, False, STATUS_UNSUPPORTED

    files_raw = integ.get("files", None)
    if not isinstance(files_raw, dict):
        issues.append(
            ManifestIssue("invalid_integrity", "integrity.files must be an object")
        )
        return None, False, STATUS_MALFORMED

    built: Dict[str, str] = {}
    built_source: Dict[str, str] = {}
    collision_detected = False
    for raw_key, raw_val in files_raw.items():
        # E3-D14: expand before normalization, canonicalization and containment.
        expansion = expand_env(raw_key, env=env, platform=platform)
        if expansion.unresolved:
            issues.append(
                ManifestIssue(
                    "unresolved_env_var",
                    f"skipped integrity key {raw_key!r}: undefined environment "
                    f"variable(s) {', '.join(sorted(set(expansion.unresolved)))}",
                )
            )
            continue
        if expansion.malformed:
            issues.append(
                ManifestIssue(
                    "malformed_env_expr",
                    f"skipped integrity key {raw_key!r}: malformed environment "
                    f"expression(s) {list(expansion.malformed)!r}",
                )
            )
            continue
        key = expansion.value
        kv = validate_key(key)
        if kv.normalized is None:
            issues.append(
                ManifestIssue(
                    _KEY_REASON_CODE.get(kv.reason or "empty", "invalid_key"),
                    f"rejected integrity key {key!r} ({kv.reason})",
                )
            )
            continue
        resolution = resolve_integrity_key(key, directory)
        if not resolution.within:
            issues.append(
                ManifestIssue(
                    "symlink_escape",
                    f"rejected integrity key {key!r}: resolves outside the "
                    "manifest directory",
                )
            )
            continue
        digest = normalize_hash(raw_val)
        if digest is None:
            issues.append(
                ManifestIssue("invalid_hash", f"invalid SHA-256 value for key {key!r}")
            )
            continue
        if kv.normalized in built:
            # Two distinct keys collapsed to one normalized key after expansion.
            # No approved winner exists, so keep the first and report it as
            # unresolved rather than silently overwriting (E3-D14 boundary).
            issues.append(
                ManifestIssue(
                    "expansion_key_collision",
                    f"integrity keys {built_source[kv.normalized]!r} and {raw_key!r} "
                    f"both normalize to {kv.normalized!r}; keeping the first entry",
                    unresolved=EXP_COLLISION_CODE,
                )
            )
            collision_detected = True
            continue
        built[kv.normalized] = digest
        built_source[kv.normalized] = raw_key

    # M2: detect case-only collisions *after* expansion and normalization. On
    # Windows two distinct normalized keys that fold to the same name denote a
    # single file; the winner is an unresolved owner decision (U-6), so both
    # entries are retained and the collision is reported rather than resolved.
    for first, second in detect_case_collisions(list(built.keys()), platform=platform):
        collision_detected = True
        issues.append(
            ManifestIssue(
                "case_collision",
                f"case-only path collision: {first!r} vs {second!r}",
                unresolved="U-6",
            )
        )

    signature = integ.get("signature", None)
    if signature is not None:
        issues.append(
            ManifestIssue(
                "signature_ignored",
                "signature is reserved and not enforced in this phase; node files are "
                "treated as unsigned",
            )
        )

    # M3: an empty integrity map is well-formed but verifies nothing, so it is not
    # usable as a basis for integrity verification (fail-closed, consistent with
    # E3-D5/E3-D12). Reaching this point with an empty map means either the
    # section listed no files or every listed entry was skipped/rejected.
    #
    # R4: a map with an unresolved key collision (case-only or post-expansion) is
    # likewise not usable -- a verifier cannot deterministically attribute a hash
    # to a single file while the winning key is an unresolved decision. This is
    # reflected only in *usability*; the manifest's syntax ``status`` stays OK.
    if not built:
        issues.append(
            ManifestIssue(
                "empty_integrity_map",
                "integrity.files is empty; no file can be verified, so the map is "
                "not usable for integrity verification",
            )
        )

    usable = bool(built) and not collision_detected

    return (
        ManifestIntegrity(algorithm=ALGORITHM, files=built, signature=None),
        usable,
        STATUS_OK,
    )


def _build_info(
    path: str,
    directory: str,
    data: Dict[str, Any],
    duplicates: List[str],
    *,
    env: Optional[Mapping[str, str]],
    platform: Optional[str],
) -> ManifestLoadResult:
    issues: List[ManifestIssue] = []

    for key in duplicates:
        issues.append(
            ManifestIssue(
                "duplicate_key",
                f"duplicate JSON key {key!r}; last occurrence wins",
                unresolved="U-7",
            )
        )

    schema_version = data.get("schema_version", _MISSING)
    if schema_version is _MISSING:
        issues.append(
            ManifestIssue(
                "missing_schema_version",
                "schema_version is required",
                unresolved="U-1",
            )
        )
        return ManifestLoadResult(STATUS_MALFORMED, path, None, tuple(issues))
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        issues.append(
            ManifestIssue(
                "invalid_schema_version",
                f"invalid schema_version: {schema_version!r}",
                unresolved="U-1",
            )
        )
        return ManifestLoadResult(STATUS_MALFORMED, path, None, tuple(issues))
    if schema_version < 1:
        issues.append(
            ManifestIssue(
                "invalid_schema_version",
                f"invalid schema_version: {schema_version!r}",
                unresolved="U-1",
            )
        )
        return ManifestLoadResult(STATUS_MALFORMED, path, None, tuple(issues))
    if schema_version > SCHEMA_VERSION:
        issues.append(
            ManifestIssue(
                "unsupported_schema_version",
                f"schema_version {schema_version} is newer than supported "
                f"{SCHEMA_VERSION}",
                unresolved="U-1",
            )
        )
        return ManifestLoadResult(STATUS_UNSUPPORTED, path, None, tuple(issues))

    status = STATUS_OK

    algorithm = data.get("algorithm", ALGORITHM)
    algorithm_ok = True
    if not (
        isinstance(algorithm, str) and algorithm.strip().lower() == ALGORITHM
    ):
        issues.append(
            ManifestIssue(
                "unsupported_algorithm",
                f"unsupported algorithm {algorithm!r}; only {ALGORITHM!r} is supported",
            )
        )
        algorithm_ok = False
        status = STATUS_UNSUPPORTED
        algorithm = ALGORITHM

    min_core_version = data.get("min_core_version", None)
    if min_core_version is not None and not isinstance(min_core_version, str):
        issues.append(
            ManifestIssue(
                "invalid_min_core_version",
                "min_core_version must be a string or null; ignored (advisory only)",
            )
        )
        min_core_version = None

    tags_raw = data.get("tags", [])
    tags: List[str] = []
    if isinstance(tags_raw, list):
        for tag in tags_raw:
            if isinstance(tag, str):
                tags.append(tag)
            else:
                issues.append(
                    ManifestIssue("invalid_tag", f"tag {tag!r} is not a string; ignored")
                )
    else:
        issues.append(ManifestIssue("invalid_tags", "tags must be a list; ignored"))

    declared_class: Optional[str] = None
    source_class = data.get("source_class", None)
    if source_class is not None:
        if isinstance(source_class, str) and source_class.strip().lower() == SOURCE_EXTERNAL:
            declared_class = SOURCE_EXTERNAL
            issues.append(
                ManifestIssue(
                    "source_class_external",
                    "manifest declares external (tighten-only); whether this affects "
                    "paths beyond its own directory is an unresolved owner decision",
                    unresolved="U-3",
                )
            )
        else:
            issues.append(
                ManifestIssue(
                    "source_class_ignored",
                    f"source_class {source_class!r} ignored; a manifest may only tighten "
                    "to 'external' and can never grant 'bundled'/'user' trust",
                    unresolved="U-2",
                )
            )

    for key in data:
        if key not in _KNOWN_TOP_LEVEL:
            issues.append(
                ManifestIssue(
                    "unknown_field",
                    f"ignored unknown field {key!r}; manifest fields are never executable",
                    unresolved="U-9",
                )
            )

    integrity: Optional[ManifestIntegrity] = None
    integrity_usable = False
    integ_raw = data.get("integrity", None)
    if integ_raw is not None:
        integrity, integ_usable, integ_status = _build_integrity(
            integ_raw, directory, platform, issues, env=env
        )
        integrity_usable = integ_usable and algorithm_ok
        if integ_status != STATUS_OK and status == STATUS_OK:
            status = integ_status

    info = ManifestInfo(
        path=path,
        directory=directory,
        schema_version=schema_version,
        algorithm=algorithm,
        min_core_version=min_core_version,
        tags=tuple(tags),
        source_class=declared_class,
        integrity=integrity,
        integrity_usable=integrity_usable,
        issues=tuple(issues),
    )
    return ManifestLoadResult(status=status, path=path, info=info, issues=tuple(issues))


def load_manifest(
    directory: str,
    *,
    env: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> ManifestLoadResult:
    """Locate, bounded-read, parse, and validate a manifest. Never raises.

    Enforcement (block vs fallback per source class) is the registry's decision;
    this function only returns facts and issues. Unresolved cases carry a ``U-x``
    code rather than invented behavior.
    """
    path = find_manifest(directory)
    if path is None:
        return ManifestLoadResult(STATUS_ABSENT, None, None, ())

    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        return ManifestLoadResult(
            STATUS_UNREADABLE, path, None, (ManifestIssue("unreadable", str(exc)),)
        )

    if len(raw) > MAX_MANIFEST_BYTES:
        return ManifestLoadResult(
            STATUS_OVERSIZED,
            path,
            None,
            (
                ManifestIssue(
                    "oversized",
                    f"manifest exceeds the {MAX_MANIFEST_BYTES}-byte limit and is invalid",
                ),
            ),
        )

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return ManifestLoadResult(
            STATUS_MALFORMED,
            path,
            None,
            (
                ManifestIssue(
                    "malformed_json",
                    f"manifest is not valid UTF-8: {exc}",
                    unresolved="U-1",
                ),
            ),
        )

    duplicates: List[str] = []

    def _pairs_hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        obj: Dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                duplicates.append(key)
            obj[key] = value
        return obj

    try:
        data = json.loads(text, object_pairs_hook=_pairs_hook)
    except (json.JSONDecodeError, ValueError) as exc:
        return ManifestLoadResult(
            STATUS_MALFORMED,
            path,
            None,
            (ManifestIssue("malformed_json", str(exc), unresolved="U-1"),),
        )

    if not isinstance(data, dict):
        return ManifestLoadResult(
            STATUS_MALFORMED,
            path,
            None,
            (
                ManifestIssue(
                    "not_an_object",
                    "manifest root is not a JSON object",
                    unresolved="U-1",
                ),
            ),
        )

    return _build_info(path, directory, data, duplicates, env=env, platform=platform)
