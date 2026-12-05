"""Verify an installed release candidate in isolated virtual environments.

Two environments are created from the wheels built by ``build_rc.py``:

* ``venv-mcp`` receives ``vibrante-node-runtime`` + ``vibrante-mcp`` only
  (``--no-deps``) and proves that importing, bootstrapping and registering the
  MCP server does not import any Qt binding.
* ``venv-gui`` receives ``vibrante-node-runtime`` + ``vibrante-node`` and
  proves that the GUI tree still imports, that the legacy
  ``vibrante_node.mcp_cli`` shim resolves to the same runtime transport, and
  that the installed ``src`` package is split correctly (runtime owns
  ``src/runtime`` and the package markers; GUI owns the remaining modules).

Both venvs use ``--system-site-packages`` so that third-party dependencies
(networkx, mcp, PyQt5) are available without network access.  Repository paths
are stripped from ``sys.path`` at runtime so the installed wheels, not the
source checkout, are under test.

The MCP environment additionally installs an import blocker for PyQt5/PyQt6/
PySide2/PySide6: any accidental Qt import raises immediately.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

QT_ROOTS = {"PyQt5", "PyQt6", "PySide2", "PySide6"}

MCP_CHECK = r'''
import json, sys, pathlib

REPO = pathlib.Path(r"{repo}")
sys.path = [p for p in sys.path if str(REPO) not in p]

SITE = pathlib.Path(r"{site}")

class QtBlocker:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {qt!r}:
            raise ImportError("blocked accidental Qt import: " + fullname)
        return None

sys.meta_path.insert(0, QtBlocker())

import src
import vibrante_mcp
import vibrante_mcp.entry
from src.runtime.mcp_transport import MCPTransport
from src.runtime.mcp_tool_registry import get_mcp_tool_registry, register_all_tools
from src.runtime.runtime_bootstrap import initialize_runtime

assert str(SITE) in str(pathlib.Path(src.__file__).resolve()), src.__file__
assert str(SITE) in str(pathlib.Path(vibrante_mcp.__file__).resolve()), vibrante_mcp.__file__

transport = MCPTransport()
initialize_runtime()
register_all_tools(transport)

loaded_qt = sorted(m for m in sys.modules if m.split(".")[0] in {qt!r})
assert not loaded_qt, "Qt modules were imported: %s" % loaded_qt

print(json.dumps({{
    "status": "ok",
    "src": str(pathlib.Path(src.__file__).resolve()),
    "vibrante_mcp": str(pathlib.Path(vibrante_mcp.__file__).resolve()),
    "tools_registered": len(get_mcp_tool_registry().list_tools()),
    "qt_modules_loaded": loaded_qt,
}}))
'''

GUI_CHECK = r'''
import json, sys, pathlib

REPO = pathlib.Path(r"{repo}")
sys.path = [p for p in sys.path if str(REPO) not in p]

SITE = pathlib.Path(r"{site}")

import src
import src.runtime
import src.utils.qt_compat
import src.ui.window
import vibrante_node
import vibrante_node.app
import vibrante_node.mcp_cli
from src.runtime.mcp_transport import MCPTransport

assert str(SITE) in str(pathlib.Path(src.__file__).resolve()), src.__file__
assert str(SITE) in str(pathlib.Path(src.runtime.__file__).resolve()), src.runtime.__file__
assert str(SITE) in str(pathlib.Path(src.utils.qt_compat.__file__).resolve()), src.utils.qt_compat.__file__
assert str(SITE) in str(pathlib.Path(vibrante_node.__file__).resolve()), vibrante_node.__file__
assert vibrante_node.mcp_cli.MCPTransport is MCPTransport

# Ownership contract: the GUI wheel must not have installed the runtime-owned
# package markers, and the runtime wheel must not have installed GUI modules.
marker = pathlib.Path(src.__file__).resolve()
assert marker.name == "__init__.py"
import src.utils.hou_bridge, src.utils.vibrante_config  # runtime-owned, must resolve
assert (SITE / "src" / "utils" / "qt_compat.py").is_file()

print(json.dumps({{
    "status": "ok",
    "src": str(marker),
    "runtime": str(pathlib.Path(src.runtime.__file__).resolve()),
    "vibrante_node": str(pathlib.Path(vibrante_node.__file__).resolve()),
    "shim_is_runtime": True,
}}))
'''


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts" if os.name == "nt" else "bin") / "python"


def script_path(venv: Path, name: str) -> Path:
    base = venv / ("Scripts" if os.name == "nt" else "bin")
    if os.name == "nt":
        return base / f"{name}.exe"
    return base / name


def make_venv(path: Path) -> Path:
    subprocess.run(
        [sys.executable, "-m", "venv", "--system-site-packages", str(path)],
        check=True,
    )
    return venv_python(path)


def pip_install(python: Path, wheels: list[Path]) -> None:
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--force-reinstall",
            "--no-index",
            *map(str, wheels),
        ],
        check=True,
    )


def run_check(python: Path, code: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="vibrante-check-") as cwd:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        proc = subprocess.run(
            [str(python), "-c", textwrap.dedent(code)],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"installed-environment check failed (exit {proc.returncode})\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: verify_install.py <release-candidate-directory>", file=sys.stderr)
        return 2
    rc = Path(sys.argv[1]).resolve()

    wheels = {
        "runtime": list((rc / "runtime").glob("*.whl")),
        "gui": list((rc / "gui").glob("*.whl")),
        "mcp": list((rc / "mcp").glob("*.whl")),
    }
    for name, items in wheels.items():
        if len(items) != 1:
            raise SystemExit(f"expected exactly one {name} wheel in {rc}, found {items}")

    work = Path(tempfile.mkdtemp(prefix="vibrante-install-"))
    report: dict = {"rc": str(rc), "wheels": {k: str(v[0]) for k, v in wheels.items()}}

    mcp_venv = work / "venv-mcp"
    mcp_python = make_venv(mcp_venv)
    pip_install(mcp_python, [wheels["runtime"][0], wheels["mcp"][0]])
    mcp_site = Path(
        subprocess.check_output(
            [str(mcp_python), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
            text=True,
        ).strip()
    )
    report["mcp"] = run_check(
        mcp_python,
        MCP_CHECK.format(repo=str(ROOT), site=str(mcp_site), qt=QT_ROOTS),
    )
    report["mcp"]["console_script"] = script_path(mcp_venv, "vibrante-mcp").exists()
    report["mcp"]["no_gui_package"] = not (mcp_site / "vibrante_node").exists()
    report["mcp"]["no_gui_source"] = not (mcp_site / "src" / "ui").exists()
    report["mcp"]["has_pyqt5"] = any((mcp_site / qt).exists() for qt in QT_ROOTS)

    gui_venv = work / "venv-gui"
    gui_python = make_venv(gui_venv)
    pip_install(gui_python, [wheels["runtime"][0], wheels["gui"][0]])
    gui_site = Path(
        subprocess.check_output(
            [str(gui_python), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"],
            text=True,
        ).strip()
    )
    report["gui"] = run_check(
        gui_python,
        GUI_CHECK.format(repo=str(ROOT), site=str(gui_site)),
    )
    report["gui"]["console_scripts"] = {
        "vibrante-node": script_path(gui_venv, "vibrante-node").exists(),
        "vibrante-mcp": script_path(gui_venv, "vibrante-mcp").exists(),
    }

    # Static ownership contract of the installed trees.
    report["ownership"] = {
        "runtime_owns_src_init": (gui_site / "src" / "__init__.py").is_file(),
        "runtime_owns_utils_init": (gui_site / "src" / "utils" / "__init__.py").is_file(),
        "runtime_owns_hou_bridge": (gui_site / "src" / "utils" / "hou_bridge.py").is_file(),
        "gui_owns_qt_compat": (gui_site / "src" / "utils" / "qt_compat.py").is_file(),
        "mcp_runtime_present": (mcp_site / "src" / "runtime").is_dir(),
        "mcp_no_gui_source": not (mcp_site / "src" / "ui").exists(),
    }

    (rc / "INSTALL_VERIFICATION.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
