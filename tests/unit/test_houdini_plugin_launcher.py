"""Houdini plugin launcher must work for both install layouts.

Regression for 2.5.3: the plugin shipped inside `pip install vibrante-node`
but the launcher only knew the source-checkout layout (<root>/src/main.py), so
setting VIBRANTE_NODE_APP to the installed package folder failed with
"Cannot find src/main.py".

The module imports nothing from Houdini at load time, so it can be exercised
directly. `hou` is only imported inside functions we do not call here.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MODULE = REPO / "plugins" / "houdini" / "houdini" / "scripts" / "python" / "vibrante_node_houdini.py"


def _load():
    spec = importlib.util.spec_from_file_location("vibrante_node_houdini_under_test", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_pip_layout(tmp_path: Path) -> Path:
    """Fake site-packages: src/ next to vibrante_node/ (as the wheels install)."""
    site = tmp_path / "Lib" / "site-packages"
    pkg = site / "vibrante_node"
    (site / "src").mkdir(parents=True)
    (site / "src" / "main.py").write_text("# gui src\n")
    (pkg / "plugins" / "houdini" / "v_nodes_houdini").mkdir(parents=True)
    (pkg / "plugins" / "houdini" / "v_scripts_houdini").mkdir(parents=True)
    (pkg / "app.py").write_text("def main(): pass\n")
    return pkg


def _make_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text("# main\n")
    (root / "plugins" / "houdini" / "v_nodes_houdini").mkdir(parents=True)
    (root / "plugins" / "houdini" / "v_scripts_houdini").mkdir(parents=True)
    return root


@pytest.fixture
def mod(monkeypatch):
    monkeypatch.delenv("VIBRANTE_NODE_APP", raising=False)
    return _load()


def test_pip_install_package_folder_is_accepted(mod, tmp_path, monkeypatch):
    pkg = _make_pip_layout(tmp_path)
    monkeypatch.setenv("VIBRANTE_NODE_APP", str(pkg))
    root = mod.get_app_root()
    assert root == os.path.normpath(str(pkg))
    argv, cwd, extra = mod._launch_command(root, "python")
    assert argv == ["python", "-m", "vibrante_node.app"]
    assert extra == os.path.normpath(str(pkg.parent))  # site-packages on PYTHONPATH
    assert mod._get_houdini_nodes_dir().endswith(os.path.join("plugins", "houdini", "v_nodes_houdini"))


def test_site_packages_folder_is_resolved_to_the_package(mod, tmp_path, monkeypatch):
    pkg = _make_pip_layout(tmp_path)
    monkeypatch.setenv("VIBRANTE_NODE_APP", str(pkg.parent))
    assert mod.get_app_root() == str(pkg)


def test_source_checkout_still_launches_src_main(mod, tmp_path, monkeypatch):
    root = _make_checkout(tmp_path)
    monkeypatch.setenv("VIBRANTE_NODE_APP", str(root))
    resolved = mod.get_app_root()
    argv, cwd, extra = mod._launch_command(resolved, "python")
    assert argv == ["python", os.path.join(str(root), "src", "main.py")]
    assert cwd == str(root) and extra == ""


def test_unrelated_folder_is_not_launchable(mod, tmp_path, monkeypatch):
    monkeypatch.setenv("VIBRANTE_NODE_APP", str(tmp_path))
    assert mod._launch_command(mod.get_app_root(), "python") is None


def test_repository_checkout_is_found_without_env(mod):
    # This test file lives in the repo, so the module's own location resolves.
    assert mod.get_app_root() == os.path.normpath(str(REPO))
    assert os.path.isdir(mod._get_houdini_nodes_dir())


def test_python_owning_install_windows_layout(mod, tmp_path, monkeypatch):
    pkg = _make_pip_layout(tmp_path)
    exe = tmp_path / "python.exe"
    exe.write_text("")
    monkeypatch.setattr(mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(mod, "_test_pyqt5", lambda p: p == str(exe))
    assert mod._python_owning_install(str(pkg)) == str(exe)


def test_python_owning_install_none_for_checkout(mod, tmp_path):
    assert mod._python_owning_install(str(_make_checkout(tmp_path))) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="checks a real Windows pip install")
def test_real_pip_install_if_available(mod, monkeypatch):
    """Use an actual `pip install vibrante-node` when one exists in TMPDIR."""
    site = Path(os.environ.get("TMPDIR", "")) / "pypi_253" / "gui" / "Lib" / "site-packages"
    if not (site / "vibrante_node" / "app.py").is_file():
        pytest.skip("no local pip install of vibrante-node to check")
    monkeypatch.setenv("VIBRANTE_NODE_APP", str(site / "vibrante_node"))
    root = mod.get_app_root()
    argv, _, extra = mod._launch_command(root, "python")
    assert argv[1:] == ["-m", "vibrante_node.app"]
    assert (Path(extra) / "src" / "main.py").is_file()
    assert len(list(Path(mod._get_houdini_nodes_dir()).glob("*.json"))) == 200
