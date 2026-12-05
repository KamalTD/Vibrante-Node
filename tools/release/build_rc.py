"""Build and verify the Vibrante-Node release-candidate distributions.

This script implements the Option C1 distribution split without duplicating
source files in the repository:

    vibrante-node-runtime   owns src/__init__.py, src/runtime/**, and the two
                            Qt-free src/utils modules used by the runtime.
    vibrante-node           owns the GUI package (vibrante_node/**), the GUI
                            source tree (src/core, src/models, src/nodes,
                            src/ui, src/main.py) and all data directories.
    vibrante-mcp            owns only the new vibrante_mcp/ entry-point package.

Each distribution is staged into a temporary directory, built with
``python -m build --no-isolation`` and verified by inspecting the resulting
wheel/sdist contents and metadata.  Existing ``dist/`` artifacts are never
read, modified or deleted; artifacts land in a new timestamped directory
(default: ``<parent-of-repo>/release-rc/<UTC timestamp>``).

Usage:
    python tools/release/build_rc.py
    python tools/release/build_rc.py --rc-dir D:\\some\\dir
    python tools/release/build_rc.py --keep-stage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)

# Data directories bundled into the GUI wheel under vibrante_node/<dir>/.
DATA_DIRS = [
    "nodes",
    "icons",
    "docs",
    "workflows",
    "vfx_workflows",
    "examples",
    "node_examples",
    "website_examples",
    "plugins",
    "LICENSES",
]
# plugins/houdini/** is owner-authored (see plugins/houdini/PROVENANCE.md) and
# ships under plugins/houdini/LICENSE.  Local credential overrides
# (*.local.json) hold real tokens and are excluded from every stage.

# Individual files bundled into the GUI wheel under vibrante_node/.
DATA_FILES = ["splash.png", "logo.png", "LICENSE"]

# Licence payload every distribution must carry.  pyproject.toml of all three
# distributions declares license-files = LICENSE + LICENSES/* + these policy
# documents, so the build fails if any of them is missing from a stage.
LICENCE_FILES = ["LICENSE", "COMMERCIAL_LICENSE.md", "CLA.md"]
LICENCE_DIR = "LICENSES"

# src/utils modules owned by the runtime distribution.
RUNTIME_UTILS = ["__init__.py", "hou_bridge.py", "vibrante_config.py"]

IGNORE = shutil.ignore_patterns(
    "__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "*.local.json",
)


class BuildError(RuntimeError):
    """Raised when a release gate fails."""


def stage_licence_payload(stage: Path) -> None:
    """Copy the licence payload from the repository root into *stage*.

    The repository root is the single source of truth; the copies under
    packaging/runtime and packaging/mcp are only needed for ad-hoc builds.
    """
    for name in LICENCE_FILES:
        copy_file(ROOT / name, stage / name)
    copy_tree(ROOT / LICENCE_DIR, stage / LICENCE_DIR)


def read_version() -> str:
    text = (ROOT / "src" / "__init__.py").read_text(encoding="utf-8")
    match = VERSION_RE.search(text)
    if not match:
        raise BuildError("Could not find __version__ in src/__init__.py")
    return match.group(1)


def assert_pin(document: Path, expected: str) -> None:
    text = document.read_text(encoding="utf-8")
    pin = f"vibrante-node-runtime=={expected}"
    if pin not in text:
        raise BuildError(f"{document} does not pin {pin!r}; version drift detected")


def copy_file(src: Path, dst: Path) -> None:
    if not src.is_file():
        raise BuildError(f"Required file is missing: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def copy_tree(src: Path, dst: Path) -> None:
    if not src.is_dir():
        raise BuildError(f"Required directory is missing: {src}")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=IGNORE)


def stage_runtime(stage: Path, version: str) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "src" / "utils").mkdir(parents=True, exist_ok=True)

    copy_file(ROOT / "src" / "__init__.py", stage / "src" / "__init__.py")
    copy_tree(ROOT / "src" / "runtime", stage / "src" / "runtime")
    for name in RUNTIME_UTILS:
        copy_file(ROOT / "src" / "utils" / name, stage / "src" / "utils" / name)

    for name in ("pyproject.toml", "setup.py", "MANIFEST.in", "README.md"):
        copy_file(ROOT / "packaging" / "runtime" / name, stage / name)
    stage_licence_payload(stage)


def stage_gui(stage: Path, version: str) -> None:
    stage.mkdir(parents=True, exist_ok=True)

    for name in (
        "pyproject.toml",
        "setup.py",
        "MANIFEST.in",
        "README.md",
        "CHANGELOG.md",
        "splash.png",
        "logo.png",
    ):
        source = ROOT / name
        if source.is_file():
            copy_file(source, stage / name)
    stage_licence_payload(stage)

    # Third-party notices, dependency locks and the AppImage pin file are
    # referenced by setup.py (_DATA_FILES) and MANIFEST.in.
    copy_file(
        ROOT / "packaging" / "THIRD_PARTY_NOTICES.txt",
        stage / "packaging" / "THIRD_PARTY_NOTICES.txt",
    )
    copy_tree(ROOT / "packaging" / "locks", stage / "packaging" / "locks")
    copy_file(
        ROOT / "linux" / "appimage" / "requirements-appimage.txt",
        stage / "linux" / "appimage" / "requirements-appimage.txt",
    )

    # GUI source tree.  Runtime-owned files are removed from the stage so the
    # GUI build cannot accidentally ship them; setup.py additionally filters
    # the package markers that must be owned by the runtime distribution.
    copy_tree(ROOT / "src", stage / "src")
    shutil.rmtree(stage / "src" / "runtime", ignore_errors=True)
    for name in ("hou_bridge.py", "vibrante_config.py"):
        (stage / "src" / "utils" / name).unlink(missing_ok=True)

    copy_tree(ROOT / "vibrante_node", stage / "vibrante_node")

    for name in DATA_DIRS:
        copy_tree(ROOT / name, stage / name)

    # Deterministic documentation build: regenerate the portal (including
    # docs/portal/search.json) directly into the stage, never into the repo.
    docs_out = stage / "docs" / "portal"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "build_docs_portal.py"),
            "--src",
            str(ROOT / "docs_src"),
            "--out",
            str(docs_out),
        ],
        cwd=str(ROOT),
        check=True,
    )

    assert_pin(stage / "pyproject.toml", version)


def stage_mcp(stage: Path, version: str) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    copy_tree(ROOT / "vibrante_mcp", stage / "vibrante_mcp")
    for name in ("pyproject.toml", "MANIFEST.in", "README.md"):
        copy_file(ROOT / "packaging" / "mcp" / name, stage / name)
    stage_licence_payload(stage)

    assert_pin(stage / "pyproject.toml", version)
    mcp_version = re.search(
        r'^__version__\s*=\s*"([^"]+)"',
        (stage / "vibrante_mcp" / "__init__.py").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not mcp_version or mcp_version.group(1) != version:
        raise BuildError("vibrante_mcp/__init__.py version does not match src.__version__")


def build_distribution(name: str, stage: Path, out_root: Path) -> list[Path]:
    out_dir = out_root / name
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "build",
        "--no-isolation",
        "--wheel",
        "--sdist",
        "--outdir",
        str(out_dir),
    ]
    print(f"[build] {name}: {' '.join(cmd)} (cwd={stage})", flush=True)
    subprocess.run(cmd, cwd=str(stage), check=True)
    return sorted(out_dir.glob("*"))


def wheel_members(wheel: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as zf:
        return zf.namelist()


def sdist_members(sdist: Path) -> list[str]:
    with tarfile.open(sdist, "r:gz") as tf:
        return [m.name.split("/", 1)[1] if "/" in m.name else m.name for m in tf.getmembers()]


def wheel_metadata(wheel: Path) -> str:
    with zipfile.ZipFile(wheel) as zf:
        for name in zf.namelist():
            if name.endswith(".dist-info/METADATA"):
                return zf.read(name).decode("utf-8")
    raise BuildError(f"No METADATA member in {wheel}")


def require(members: list[str], prefix: str, label: str) -> None:
    if not any(m == prefix or m.startswith(prefix) for m in members):
        raise BuildError(f"{label}: required entry missing: {prefix}")


def forbid(members: list[str], prefix: str, label: str) -> None:
    bad = [m for m in members if m == prefix or m.startswith(prefix)]
    if bad:
        raise BuildError(f"{label}: forbidden entries present ({prefix}): {bad[:5]}")


def verify_artifacts(name: str, artifacts: list[Path], version: str) -> dict:
    wheels = [p for p in artifacts if p.suffix == ".whl"]
    sdists = [p for p in artifacts if p.name.endswith(".tar.gz")]
    if len(wheels) != 1 or len(sdists) != 1:
        raise BuildError(f"{name}: expected exactly one wheel and one sdist, got {artifacts}")

    wheel, sdist = wheels[0], sdists[0]
    members = wheel_members(wheel)
    metadata = wheel_metadata(wheel)
    label = wheel.name

    result = {
        "wheel": wheel.name,
        "sdist": sdist.name,
        "wheel_members": len(members),
        "metadata_ok": True,
    }

    if name == "runtime":
        for required in (
            "src/__init__.py",
            "src/runtime/__init__.py",
            "src/runtime/mcp_transport.py",
            "src/runtime/mcp_tool_registry.py",
            "src/utils/__init__.py",
            "src/utils/hou_bridge.py",
            "src/utils/vibrante_config.py",
        ):
            require(members, required, label)
        for forbidden in (
            "src/ui/",
            "src/core/",
            "src/nodes/",
            "vibrante_node/",
            "src/utils/qt_compat.py",
            "src/utils/paths.py",
            "src/utils/color_manager.py",
        ):
            forbid(members, forbidden, label)
        if "Requires-Dist: networkx" not in metadata:
            raise BuildError(f"{label}: missing networkx requirement")
        if "PyQt5" in metadata:
            raise BuildError(f"{label}: must not require PyQt5")
        # Only the dependency declarations matter here; the long description
        # (README) legitimately mentions the GUI package by name.
        requires = [
            line.split(":", 1)[1].strip()
            for line in metadata.splitlines()
            if line.startswith("Requires-Dist:")
        ]
        if any(re.match(r"vibrante-node(?![-\w])", req) for req in requires):
            raise BuildError(f"{label}: must not depend on the GUI distribution")

    elif name == "gui":
        for required in (
            "vibrante_node/app.py",
            "vibrante_node/mcp_cli.py",
            "vibrante_node/nodes/",
            "vibrante_node/vfx_workflows/",
            "vibrante_node/website_examples/",
            "vibrante_node/examples/",
            "vibrante_node/docs/validation.json",
            "vibrante_node/docs/portal/search.json",
            "vibrante_node/LICENSE",
            "vibrante_node/LICENSES/AGPL-3.0.txt",
            "vibrante_node/COMMERCIAL_LICENSE.md",
            "vibrante_node/CLA.md",
            "vibrante_node/THIRD_PARTY_NOTICES.txt",
            "src/main.py",
            "src/core/engine.py",
            "src/ui/window.py",
            "src/utils/qt_compat.py",
            "src/utils/paths.py",
        ):
            require(members, required, label)
        for forbidden in (
            "src/__init__.py",
            "src/utils/__init__.py",
            "src/runtime/",
            "src/utils/hou_bridge.py",
            "src/utils/vibrante_config.py",
            "vibrante_mcp/",
        ):
            forbid(members, forbidden, label)
        for required in (
            "vibrante_node/plugins/houdini/LICENSE",
            "vibrante_node/plugins/houdini/PROVENANCE.md",
            "vibrante_node/plugins/houdini/v_nodes_houdini/",
        ):
            require(members, required, label)
        if not any(m.startswith("vibrante_node/examples/") and m.endswith(".md") for m in members):
            raise BuildError(f"{label}: examples/*.md not packaged")
        if f"vibrante-node-runtime=={version}" not in metadata:
            raise BuildError(f"{label}: missing exact runtime pin =={version}")
        if "PyQt5" not in metadata:
            raise BuildError(f"{label}: missing PyQt5 requirement")

    elif name == "mcp":
        for required in (
            "vibrante_mcp/__init__.py",
            "vibrante_mcp/entry.py",
        ):
            require(members, required, label)
        for forbidden in ("src/", "vibrante_node/"):
            forbid(members, forbidden, label)
        if f"vibrante-node-runtime=={version}" not in metadata:
            raise BuildError(f"{label}: missing exact runtime pin =={version}")
        if "Requires-Dist: mcp" not in metadata:
            raise BuildError(f"{label}: missing mcp requirement")
        if "PyQt5" in metadata:
            raise BuildError(f"{label}: must not require PyQt5")

    else:
        raise BuildError(f"Unknown distribution: {name}")

    # Licence gates common to all three distributions (P8-13 / P8-16).
    if "License-Expression: LicenseRef-Vibrante-Node-Hybrid" not in metadata:
        raise BuildError(f"{label}: missing License-Expression LicenseRef-Vibrante-Node-Hybrid")
    for lic in ("LICENSE", "LICENSES/AGPL-3.0.txt", "COMMERCIAL_LICENSE.md", "CLA.md"):
        if not any(m.endswith(f".dist-info/licenses/{lic}") for m in members):
            raise BuildError(f"{label}: dist-info/licenses/{lic} missing")
    # The plugin belongs to the GUI distribution only, and no artifact may
    # carry a local credential override.
    if name != "gui":
        leaked = [m for m in members if "plugins/houdini/" in m]
        if leaked:
            raise BuildError(f"{label}: plugin files belong to the GUI wheel only: {leaked[:5]}")
    secrets = [m for m in members if m.endswith(".local.json")]
    if secrets:
        raise BuildError(f"{label}: local credential file in artifact: {secrets}")

    sdist_entries = sdist_members(sdist)
    if name == "runtime":
        require(sdist_entries, "src/runtime/", sdist.name)
        forbid(sdist_entries, "vibrante_node/", sdist.name)
        forbid(sdist_entries, "src/ui/", sdist.name)
    elif name == "gui":
        require(sdist_entries, "vibrante_node/", sdist.name)
        require(sdist_entries, "vfx_workflows/", sdist.name)
        require(sdist_entries, "website_examples/", sdist.name)
        require(sdist_entries, "docs/validation.json", sdist.name)
        require(sdist_entries, "LICENSES/AGPL-3.0.txt", sdist.name)
        require(sdist_entries, "packaging/THIRD_PARTY_NOTICES.txt", sdist.name)
        require(sdist_entries, "plugins/houdini/LICENSE", sdist.name)
        require(sdist_entries, "plugins/houdini/PROVENANCE.md", sdist.name)
    if any(e.endswith(".local.json") for e in sdist_entries):
        raise BuildError(f"{sdist.name}: local credential file in sdist")
        forbid(sdist_entries, "src/runtime/", sdist.name)
    elif name == "mcp":
        require(sdist_entries, "vibrante_mcp/", sdist.name)
        forbid(sdist_entries, "src/", sdist.name)

    result["metadata"] = {
        "has_pyqt5": "PyQt5" in metadata,
        "has_runtime_pin": f"vibrante-node-runtime=={version}" in metadata,
    }
    return result


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rc-dir",
        default=None,
        help="Release-candidate output root (default: <repo-parent>/release-rc/<timestamp>)",
    )
    parser.add_argument("--keep-stage", action="store_true", help="Keep staging directories")
    args = parser.parse_args()

    version = read_version()
    timestamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    rc_root = Path(args.rc_dir) if args.rc_dir else ROOT.parent / "release-rc" / timestamp
    rc_root.mkdir(parents=True, exist_ok=True)

    stage_root = Path(tempfile.mkdtemp(prefix="vibrante-b444-stage-"))
    report: dict = {
        "version": version,
        "created_utc": timestamp,
        "repo_root": str(ROOT),
        "rc_root": str(rc_root),
        "stage_root": str(stage_root),
        "distributions": {},
    }

    try:
        stages = {
            "runtime": stage_root / "runtime",
            "gui": stage_root / "gui",
            "mcp": stage_root / "mcp",
        }
        stage_runtime(stages["runtime"], version)
        stage_gui(stages["gui"], version)
        stage_mcp(stages["mcp"], version)

        for name, stage in stages.items():
            artifacts = build_distribution(name, stage, rc_root)
            report["distributions"][name] = {
                "artifacts": [],
                "verification": verify_artifacts(name, artifacts, version),
            }
            for artifact in artifacts:
                report["distributions"][name]["artifacts"].append(
                    {
                        "name": artifact.name,
                        "size": artifact.stat().st_size,
                        "sha256": sha256(artifact),
                    }
                )

        (rc_root / "RELEASE_CANDIDATE.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        lines = [f"{a['sha256']}  {a['name']}" for name in report["distributions"]
                 for a in report["distributions"][name]["artifacts"]]
        (rc_root / "SHA256SUMS.txt").write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
        print(f"RC artifacts: {rc_root}", flush=True)
        return 0
    finally:
        if not args.keep_stage:
            shutil.rmtree(stage_root, ignore_errors=True)
        else:
            print(f"Stage kept at: {stage_root}", flush=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        raise SystemExit(exc.returncode)
    except BuildError as exc:
        print(f"VERIFICATION FAILED: {exc}", file=sys.stderr)
        raise SystemExit(2)
