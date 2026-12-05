"""Regression tests for template-placeholder handling in vibrante_config.

The source tree ships ``plugins/houdini/vibrante_node.json`` as a *template*.
Several of its values embed a token inside a path, e.g.
``<VIBRANTE_ASSET_STORAGE>/production_memory.jsonl``.  Before the fix,
``_is_placeholder`` only recognised values that both started and ended with
``<``/``>``, so these embedded-token values were exported to ``os.environ`` and
the runtime pointed its databases at a literal ``<VIBRANTE_ASSET_STORAGE>``
directory.  That only happened when no real Houdini package file existed
(fresh installs, CI), which is why it passed on a configured developer machine.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.utils import vibrante_config

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = REPO_ROOT / "plugins" / "houdini" / "vibrante_node.json"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "<PYTHON EXE PATH>",
        "<path to your local Fab Library folder>",
        "<VIBRANTE_ASSET_STORAGE>/production_memory.jsonl",
        "<VIBRANTE_ASSET_STORAGE>\\asset_graph.jsonl",
        "  <VIBRANTE_ASSET_STORAGE>/x.jsonl  ",
        "E:/db/<project>/memory.jsonl",
        "$HOME/vibrante",
        "${VIBRANTE_ASSET_STORAGE}/x.jsonl",
    ],
)
def test_template_values_are_placeholders(value):
    assert vibrante_config._is_placeholder(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "E:/vibrante_db/production_memory.jsonl",
        r"C:\Users\artist\vibrante\asset_graph.jsonl",
        "/mnt/studio/vibrante_db/knowledge_graph.jsonl",
        "relative/path.jsonl",
        "sk-not-a-real-token-but-a-real-looking-value",
        "a > b",  # stray '>' without an opening '<' is not a template token
    ],
)
def test_real_values_are_not_placeholders(value):
    assert vibrante_config._is_placeholder(value) is False


@pytest.fixture
def isolated_apply(monkeypatch):
    """Run apply_vibrante_config with no live Houdini and a clean VIBRANTE_* env."""
    for key in [k for k in os.environ if k.startswith("VIBRANTE_")]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(vibrante_config, "read_from_houdini_session", lambda: {})
    monkeypatch.setattr(vibrante_config, "_applied", False)

    def _run(config_path: Path) -> dict:
        monkeypatch.setenv("VIBRANTE_CONFIG_PATH", str(config_path))
        before = set(os.environ)
        vibrante_config.apply_vibrante_config(force=True)
        added = {k: os.environ[k] for k in set(os.environ) - before}
        # apply_vibrante_config writes os.environ directly; undo it so no
        # value can leak into later tests.
        for k in added:
            monkeypatch.delenv(k, raising=False)
        return added

    return _run


@pytest.mark.skipif(not TEMPLATE.is_file(), reason="source-tree template not present")
def test_shipped_template_exports_nothing(isolated_apply):
    """The shipped template contains only placeholders, so nothing is exported."""
    added = isolated_apply(TEMPLATE)
    assert added == {}, f"template placeholders leaked into os.environ: {sorted(added)}"


def test_embedded_token_paths_are_not_exported(isolated_apply, tmp_path):
    cfg = tmp_path / "vibrante_node.json"
    cfg.write_text(
        json.dumps(
            {
                "env": [
                    {"VIBRANTE_ASSET_STORAGE": "<root folder for Vibrante databases>"},
                    {"VIBRANTE_PRODUCTION_MEMORY_PATH": "<VIBRANTE_ASSET_STORAGE>/production_memory.jsonl"},
                    {"VIBRANTE_ASSET_GRAPH_PATH": "<VIBRANTE_ASSET_STORAGE>/asset_graph.jsonl"},
                    {"VIBRANTE_FAB_LIBRARY": "E:/fab_library"},
                ]
            }
        ),
        encoding="utf-8",
    )
    added = isolated_apply(cfg)
    assert added == {"VIBRANTE_FAB_LIBRARY": "E:/fab_library"}


def test_existing_environment_still_wins(isolated_apply, tmp_path, monkeypatch):
    cfg = tmp_path / "vibrante_node.json"
    cfg.write_text(
        json.dumps({"env": [{"VIBRANTE_FAB_LIBRARY": "E:/from_file"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("VIBRANTE_FAB_LIBRARY", "D:/from_shell")
    isolated_apply(cfg)
    assert os.environ["VIBRANTE_FAB_LIBRARY"] == "D:/from_shell"
