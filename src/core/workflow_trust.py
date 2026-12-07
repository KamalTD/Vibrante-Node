"""Workflow trust gate.

A workflow file can carry executable Python: ``python_script`` nodes keep the
source in ``parameters["python_code"]``, and several node types run what they
are given (``*_headless`` / ``prism_eval`` / ``prism_monkey_patch`` via
``exec``, ``deadline_*`` via ``subprocess``).  Opening a workflow from an
unknown source and pressing *Run* would therefore execute that code with the
user's privileges.

This module decides whether a workflow needs the user's confirmation before it
runs, and remembers the user's decision per file **content** (SHA-256 of the
file bytes): editing a trusted file's code makes it untrusted again.

It is deliberately Qt-free so it can be unit-tested and reused by headless
entry points.  The GUI calls :func:`needs_confirmation` before execution and
:func:`trust` once the user agrees.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

# Node types that execute code or start processes from their parameters.
CODE_NODE_IDS = frozenset({
    "python_script",
    "prism_eval",
    "prism_monkey_patch",
    "houdini_headless",
    "maya_headless",
    "blender_headless",
    "deadline_houdini_submit",
    "deadline_maya_submit",
    "deadline_blender_submit",
    "deadline_job_status",
})

# Parameters that hold source code.
CODE_PARAM_KEYS = ("python_code", "code", "script")

_CONFIG_KEY = "trusted_workflow_hashes"
RECOVERED = "<recovered>"  # marker used by the GUI for autosave-restored tabs
_MAX_TRUSTED = 500


@dataclass
class CodeFinding:
    """One node in a workflow that can run code."""

    node_id: str
    instance_id: str
    reason: str
    preview: str = ""


@dataclass
class TrustReport:
    findings: List[CodeFinding] = field(default_factory=list)

    @property
    def has_code(self) -> bool:
        return bool(self.findings)

    def summary(self, limit: int = 8) -> str:
        lines = []
        for f in self.findings[:limit]:
            line = f"- {f.node_id}: {f.reason}"
            if f.preview:
                line += f'  (starts with: "{f.preview}")'
            lines.append(line)
        extra = len(self.findings) - limit
        if extra > 0:
            lines.append(f"- ... and {extra} more")
        return "\n".join(lines)


def _preview(code: str, width: int = 60) -> str:
    for line in code.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return s if len(s) <= width else s[: width - 3] + "..."
    return ""


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def inspect_nodes(nodes: Iterable[Any]) -> TrustReport:
    """Report every node that can execute code.

    *nodes* may be pydantic node models or plain dicts (``node_id``,
    ``instance_id``, ``parameters``).
    """
    report = TrustReport()
    for node in nodes or ():
        node_id = str(_attr(node, "node_id", "") or "")
        instance_id = str(_attr(node, "instance_id", "") or "")
        params = _attr(node, "parameters", None) or {}
        code = ""
        for key in CODE_PARAM_KEYS:
            value = params.get(key) if isinstance(params, dict) else None
            if isinstance(value, str) and value.strip():
                code = value
                break
        if code:
            report.findings.append(
                CodeFinding(node_id, instance_id, "embedded Python code", _preview(code))
            )
        elif node_id in CODE_NODE_IDS:
            report.findings.append(
                CodeFinding(node_id, instance_id, "runs code or external processes")
            )
    return report


def inspect_workflow(model: Any) -> TrustReport:
    """Inspect a ``WorkflowModel`` (or a dict with a ``nodes`` list)."""
    return inspect_nodes(_attr(model, "nodes", None) or [])


def file_digest(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def _config():
    from src.utils.config_manager import ConfigManager

    return ConfigManager()


def is_trusted(path: Optional[str], config: Any = None) -> bool:
    if not path:
        return False
    digest = file_digest(path)
    if digest is None:
        return False
    cfg = config if config is not None else _config()
    return digest in (cfg.get(_CONFIG_KEY, []) or [])


def trust(path: Optional[str], config: Any = None) -> bool:
    """Remember the current content of *path* as trusted."""
    if not path:
        return False
    digest = file_digest(path)
    if digest is None:
        return False
    cfg = config if config is not None else _config()
    trusted = [d for d in (cfg.get(_CONFIG_KEY, []) or []) if d != digest]
    trusted.insert(0, digest)
    cfg.set(_CONFIG_KEY, trusted[:_MAX_TRUSTED])
    return True


def _is_bundled(path: str) -> bool:
    """Workflows shipped inside the application are trusted."""
    try:
        from src.utils.paths import resource_path

        roots = [resource_path("workflows"), resource_path("vfx_workflows")]
    except Exception:
        return False
    try:
        real = os.path.realpath(path)
        return any(
            os.path.commonpath([real, os.path.realpath(r)]) == os.path.realpath(r)
            for r in roots
            if r and os.path.isdir(r)
        )
    except ValueError:  # different drives on Windows
        return False


def needs_confirmation(
    model: Any,
    source_path: Optional[str],
    config: Any = None,
) -> TrustReport:
    """Return the findings that require confirmation, or an empty report.

    Confirmation is required only for workflows **loaded from a file** that
    contain code-running nodes, are not bundled with the app, and whose current
    file content has not been trusted before.  Workflows the user built in the
    current session (no ``source_path``) are their own code and never prompt.
    """
    if not source_path:
        return TrustReport()
    report = inspect_workflow(model)
    if not report.has_code:
        return report
    # Autosave recovery has no file whose content could be trusted, and the
    # user cannot tell where the code came from: always ask.
    if source_path == RECOVERED:
        return report
    if _is_bundled(source_path) or is_trusted(source_path, config):
        return TrustReport()
    return report


def record_from_config(config: Any = None) -> Dict[str, int]:
    """Small diagnostic used by tests and the settings dialog."""
    cfg = config if config is not None else _config()
    return {"trusted_files": len(cfg.get(_CONFIG_KEY, []) or [])}
