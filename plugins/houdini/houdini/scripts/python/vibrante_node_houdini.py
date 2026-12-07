"""
Vibrante-Node Houdini Integration Module
=========================================
Provides functions to launch and integrate Vibrante-Node Pipeline Editor
with SideFX Houdini. This module is automatically importable inside Houdini
when the Vibrante-Node package is installed.

Architecture (Command Server + Subprocess):
    Vibrante-Node runs as a subprocess with PyQt5 for its UI.  A JSON-RPC
    command server (vibrante_hou_server) runs inside Houdini's Python
    process.  Houdini-specific nodes in Vibrante-Node send commands over
    a TCP socket to the server, which executes them on Houdini's main
    thread via hdefereval.  This allows Vibrante-Node workflows to
    create nodes, set parameters, and manipulate the live Houdini scene.

Functions:
    launch()                      - Launch Vibrante-Node with Houdini Python on PYTHONPATH
    launch_with_context()         - Launch with current HIP file context
    get_houdini_python_path()     - Discover Houdini's Python site-packages path
    setup_env()                   - Build environment dict for subprocess launch
    open_houdini_scripts_folder() - Open the Houdini-specific scripts directory
    open_houdini_nodes_folder()   - Open the Houdini-specific nodes directory
    show_about()                  - Show about dialog
"""

import os
import sys
import glob
import subprocess
import platform
import datetime


def _subprocess_log_path():
    """Path to the rolling subprocess log used for crash diagnostics.

    Lives in the user's home directory so it works for any install location
    and survives uninstalls. Header lines (timestamp + python + script) are
    prepended on each launch so multiple sessions can be told apart.
    """
    return os.path.join(os.path.expanduser("~"), ".vibrante_node_subprocess.log")


# This file lives at <app_root>/plugins/houdini/houdini/scripts/python/.
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_PLUGIN_ROOT = os.path.normpath(os.path.join(_THIS_DIR, "..", "..", ".."))  # .../plugins/houdini


def _is_source_checkout(root):
    """A git checkout / extracted source tree: <root>/src/main.py exists."""
    return bool(root) and os.path.isfile(os.path.join(root, "src", "main.py"))


def _is_installed_package(root):
    """A pip install: <root> is site-packages/vibrante_node (has app.py + plugins/)."""
    return (
        bool(root)
        and os.path.isfile(os.path.join(root, "app.py"))
        and os.path.isdir(os.path.join(root, "plugins", "houdini"))
    )


def get_app_root():
    """Return the Vibrante-Node application root directory.

    Two layouts are supported:

    * **Source checkout** -- ``<root>/src/main.py`` and ``<root>/plugins/houdini``.
    * **pip install** (``pip install vibrante-node``) -- ``<root>`` is the
      installed ``vibrante_node`` package folder inside site-packages; it holds
      ``app.py`` and ``plugins/houdini`` while ``src/`` sits next to it.

    Resolution order:
    1. VIBRANTE_NODE_APP environment variable (set by the Houdini package JSON)
    2. Derived from this file's location (plugins/houdini/houdini/scripts/python/)
    """
    env_root = os.environ.get("VIBRANTE_NODE_APP", "")
    if env_root and os.path.isdir(env_root):
        env_root = os.path.normpath(env_root)
        if _is_installed_package(env_root):
            return env_root
        # A site-packages folder was given instead of the package folder.
        # Check this before the checkout test: site-packages also contains
        # src/main.py (installed by the GUI wheel) but has no plugins/ folder.
        candidate = os.path.join(env_root, "vibrante_node")
        if _is_installed_package(candidate):
            return candidate
        return env_root  # source checkout, or invalid (launch() reports it)

    app_root = os.path.normpath(os.path.join(_PLUGIN_ROOT, "..", ".."))
    if _is_source_checkout(app_root) or _is_installed_package(app_root):
        return app_root

    return ""


def _site_packages_for(app_root):
    """site-packages folder of a pip-installed app root, else ''."""
    if _is_installed_package(app_root):
        return os.path.dirname(app_root)
    return ""


def _launch_command(app_root, python_exe):
    """Return (argv, cwd, extra_pythonpath) to start the editor, or None.

    Source checkout: ``python src/main.py`` with the checkout as cwd.
    pip install:     ``python -m vibrante_node.app`` -- the same entry point
                     as the ``vibrante-node`` console script.
    """
    if _is_source_checkout(app_root):
        return [python_exe, os.path.join(app_root, "src", "main.py")], app_root, ""
    if _is_installed_package(app_root):
        site = _site_packages_for(app_root)
        return [python_exe, "-m", "vibrante_node.app"], os.path.expanduser("~"), site
    return None


def get_houdini_python_path():
    """Discover and return Houdini's Python site-packages directory.

    Houdini ships its own Python installation. The hou module and other
    Houdini Python packages live in a version-specific directory under $HFS.
    Common locations:
        - $HFS/python3.11libs    (Houdini 20.5+)
        - $HFS/python3.10libs    (Houdini 20.0)
        - $HFS/python3.9libs     (Houdini 19.5)
        - $HFS/houdini/python3.Xlibs  (some builds)

    Returns:
        str: Path to Houdini's Python packages directory, or empty string.
    """
    try:
        import hou
        hfs = hou.expandString("$HFS")
    except ImportError:
        hfs = os.environ.get("HFS", "")

    if not hfs:
        return ""

    candidates = []

    # Direct children of $HFS
    for entry in glob.glob(os.path.join(hfs, "python3.*libs")):
        if os.path.isdir(entry):
            candidates.append(entry)

    # Under $HFS/houdini/
    for entry in glob.glob(os.path.join(hfs, "houdini", "python3.*libs")):
        if os.path.isdir(entry):
            candidates.append(entry)

    if not candidates:
        return ""

    # Prefer the highest Python version
    candidates.sort(reverse=True)
    return candidates[0]


def _plugin_subdir(name):
    """Path to plugins/houdini/<name> for the resolved app root (either layout)."""
    app_root = get_app_root()
    if app_root:
        path = os.path.join(app_root, "plugins", "houdini", name)
        if os.path.isdir(path):
            return path
    # Fall back to the plugin this file belongs to.
    path = os.path.join(_PLUGIN_ROOT, name)
    return path if os.path.isdir(path) else ""


def _get_houdini_scripts_dir():
    """Return the path to Houdini-specific scripts inside the plugin."""
    return _plugin_subdir("v_scripts_houdini")


def _get_houdini_nodes_dir():
    """Return the path to Houdini-specific nodes inside the plugin."""
    return _plugin_subdir("v_nodes_houdini")


def setup_env(hip_file="", extra_env=None):
    """Build a complete environment dictionary for launching Vibrante-Node.

    Ensures:
    1. PYTHONPATH includes Houdini's Python packages (so import hou works)
    2. PATH includes $HFS/bin (so _hou.pyd / DLLs can be loaded)
    3. v_scripts_path includes Houdini-specific scripts
    4. v_nodes_dir includes Houdini-specific node definitions
    5. VIBRANTE_NODE_APP is set
    6. HIP context variables are passed when applicable

    Args:
        hip_file: Path to current .hip file (empty string if unsaved)
        extra_env: Additional environment variables dict to merge

    Returns:
        dict: Environment dictionary for subprocess.Popen
    """
    env = os.environ.copy()

    # Strip Houdini-specific Python variables that interfere with system Python.
    # Houdini sets PYTHONHOME/PYTHONSTARTUP pointing to its own Python install;
    # if left in place, the system Python cannot find its own standard library.
    for key in ("PYTHONHOME", "PYTHONSTARTUP"):
        env.pop(key, None)

    app_root = get_app_root()
    if app_root:
        env["VIBRANTE_NODE_APP"] = app_root

    # 1. PYTHONPATH -- add Houdini's Python packages so `import hou` works directly
    hou_python = get_houdini_python_path()
    existing_pythonpath = env.get("PYTHONPATH", "")
    pythonpath_parts = [p for p in existing_pythonpath.split(os.pathsep) if p.strip()]

    if hou_python and hou_python not in pythonpath_parts:
        pythonpath_parts.insert(0, hou_python)

    env["PYTHONPATH"] = os.pathsep.join(pythonpath_parts)

    # 1b. PATH -- add $HFS/bin so the system Python can load Houdini's
    #     compiled modules (_hou.pyd / _hou.so) and their DLL dependencies.
    try:
        import hou
        hfs = hou.expandString("$HFS")
    except ImportError:
        hfs = os.environ.get("HFS", "")

    if hfs:
        hfs_bin = os.path.join(hfs, "bin")
        existing_path = env.get("PATH", "")
        if hfs_bin not in existing_path:
            env["PATH"] = hfs_bin + os.pathsep + existing_path
        # Preserve HFS so hou module can find Houdini resources
        env["HFS"] = hfs

    # 2. v_scripts_path -- add Houdini-specific scripts directory
    hou_scripts = _get_houdini_scripts_dir()
    if hou_scripts:
        existing_scripts = env.get("v_scripts_path", "")
        if existing_scripts:
            env["v_scripts_path"] = existing_scripts + os.pathsep + hou_scripts
        else:
            env["v_scripts_path"] = hou_scripts

    # 3. v_nodes_dir -- add Houdini-specific nodes directory
    hou_nodes = _get_houdini_nodes_dir()
    if hou_nodes:
        existing_nodes = env.get("v_nodes_dir", "")
        if existing_nodes:
            env["v_nodes_dir"] = existing_nodes + os.pathsep + hou_nodes
        else:
            env["v_nodes_dir"] = hou_nodes

    # 4. Mark that we are running in Houdini integration mode (subprocess)
    # Note: "subprocess" (not "direct") tells qt_compat.py to use PyQt5,
    # since PySide2 is only available inside Houdini's own process.
    env["VIBRANTE_HOUDINI_MODE"] = "subprocess"

    # 5. HIP Context
    if hip_file:
        env["VIBRANTE_HIP_FILE"] = hip_file
        env["VIBRANTE_HIP_NAME"] = os.path.splitext(os.path.basename(hip_file))[0]

    # 6. Houdini version info
    try:
        import hou
        env["VIBRANTE_HOUDINI_VERSION"] = ".".join(str(x) for x in hou.applicationVersion())
        env["VIBRANTE_HOUDINI_BUILD"] = str(hou.applicationVersionString())
    except ImportError:
        pass

    if extra_env:
        env.update(extra_env)

    return env


def _find_system_python():
    """Locate system Python 3.11 that has PyQt5 installed.

    Since Houdini 20.5 uses Python 3.11, the system Python must also be 3.11
    to ensure ABI compatibility when importing the hou module directly.

    Resolution order:
    1. VIBRANTE_PYTHON_EXE environment variable (user override)
    2. Windows Registry (most reliable -- works regardless of PATH)
    3. Windows Python Launcher (py -3.11)
    4. Scan common Windows install paths (python.exe and python*.exe)
    5. Probe common Python names on PATH

    Returns:
        str: Path to Python executable with PyQt5, or empty string.
    """
    # 1. User override -- trust it unconditionally if the file exists.
    # Houdini's environment can interfere with the PyQt5 import test even after
    # stripping PYTHONHOME, causing a valid explicit override to be silently skipped.
    user_python = os.environ.get("VIBRANTE_PYTHON_EXE", "")
    if user_python and os.path.isfile(user_python):
        return user_python

    # 1b. pip install: the interpreter that owns the site-packages folder the
    # package was installed into already has PyQt5 and every dependency.
    owner = _python_owning_install(get_app_root())
    if owner:
        return owner

    create_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
    clean_env = _clean_env_for_test()

    # 2. Windows Registry -- find all installed Python versions
    if platform.system() == "Windows":
        found = _find_python_from_registry()
        if found:
            return found

    # 3. Windows Python Launcher (py -3.11)
    if platform.system() == "Windows":
        try:
            result = subprocess.run(
                ["py", "-3.11", "-c", "import PyQt5; import sys; print(sys.executable)"],
                capture_output=True, text=True, timeout=10,
                creationflags=create_flags,
                env=clean_env,
            )
            if result.returncode == 0 and result.stdout.strip():
                exe = result.stdout.strip()
                if os.path.isfile(exe):
                    return exe
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass

    # 4. Scan common Windows install paths (any python*.exe)
    if platform.system() == "Windows":
        search_roots = []
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            search_roots.append(os.path.join(local_app, "Programs", "Python"))
        for drive in ("C:", "D:"):
            search_roots.append(drive + "\\")
            search_roots.append(drive + "\\Program Files")

        for root in search_roots:
            if not os.path.isdir(root):
                continue
            for entry in sorted(os.listdir(root), reverse=True):
                if not entry.lower().startswith("python"):
                    continue
                dir_path = os.path.join(root, entry)
                if not os.path.isdir(dir_path):
                    continue
                # Try any python*.exe in this directory
                for exe_name in sorted(glob.glob(os.path.join(dir_path, "python*.exe")), reverse=True):
                    if _test_pyqt5(exe_name):
                        return exe_name

    # 5. Probe common names on PATH
    names = ("python", "python3", "python311", "python3.11")
    for name in names:
        try:
            result = subprocess.run(
                [name, "-c", "import PyQt5; import sys; print(sys.executable)"],
                capture_output=True, text=True, timeout=10,
                creationflags=create_flags,
                env=clean_env,
            )
            if result.returncode == 0 and result.stdout.strip():
                exe = result.stdout.strip()
                if os.path.isfile(exe):
                    return exe
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue

    return ""


def _python_owning_install(app_root):
    """Return the python executable whose site-packages holds a pip install.

    Covers a plain interpreter (<prefix>/Lib/site-packages on Windows,
    <prefix>/lib/pythonX.Y/site-packages on Linux) and virtual environments.
    """
    site = _site_packages_for(app_root)
    if not site:
        return ""
    if platform.system() == "Windows":
        prefix = os.path.normpath(os.path.join(site, "..", ".."))
        candidates = [
            os.path.join(prefix, "python.exe"),
            os.path.join(prefix, "Scripts", "python.exe"),
        ]
    else:
        prefix = os.path.normpath(os.path.join(site, "..", "..", ".."))
        pyver = os.path.basename(os.path.dirname(site))  # e.g. python3.11
        candidates = [
            os.path.join(prefix, "bin", pyver),
            os.path.join(prefix, "bin", "python3"),
            os.path.join(prefix, "bin", "python"),
        ]
    for exe in candidates:
        if os.path.isfile(exe) and _test_pyqt5(exe):
            return exe
    return ""


def _find_python_from_registry():
    """Search the Windows Registry for installed Python interpreters.

    Checks both HKLM and HKCU under SOFTWARE\\Python\\PythonCore\\
    for InstallPath entries. Tests each found python.exe for PyQt5.

    Returns:
        str: Path to a Python executable with PyQt5, or empty string.
    """
    if platform.system() != "Windows":
        return ""

    import winreg

    candidates = []

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
                     winreg.KEY_READ | winreg.KEY_WOW64_32KEY):
            try:
                core_key = winreg.OpenKey(hive, r"SOFTWARE\Python\PythonCore", 0, view)
            except OSError:
                continue

            try:
                i = 0
                while True:
                    try:
                        version = winreg.EnumKey(core_key, i)
                        i += 1
                    except OSError:
                        break

                    try:
                        path_key = winreg.OpenKey(
                            hive,
                            rf"SOFTWARE\Python\PythonCore\{version}\InstallPath",
                            0, view
                        )
                        install_path, _ = winreg.QueryValueEx(path_key, "")
                        winreg.CloseKey(path_key)

                        if install_path and os.path.isdir(install_path):
                            # Find any python*.exe in the install directory
                            for exe in glob.glob(os.path.join(install_path, "python*.exe")):
                                if os.path.isfile(exe):
                                    candidates.append(exe)
                    except OSError:
                        pass
            finally:
                winreg.CloseKey(core_key)

    # Test candidates for PyQt5 (prefer higher versions first)
    candidates.sort(reverse=True)
    for exe in candidates:
        if _test_pyqt5(exe):
            return exe

    return ""


def _clean_env_for_test():
    """Create a clean environment for testing system Python.

    Houdini sets PYTHONHOME, PYTHONPATH, etc. pointing to its own Python.
    These interfere with system Python, so we strip them out.
    """
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP"):
        env.pop(key, None)
    return env


def _test_pyqt5(python_exe):
    """Test whether a Python executable can import PyQt5."""
    try:
        create_flags = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        env = _clean_env_for_test()
        result = subprocess.run(
            [python_exe, "-c", "import PyQt5; print('ok')"],
            capture_output=True, text=True, timeout=10,
            creationflags=create_flags,
            env=env,
        )
        return result.returncode == 0 and "ok" in result.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


def _ensure_command_server():
    """Start the Houdini command server if not already running.

    The command server allows the Vibrante-Node subprocess to send
    commands back to the live Houdini session (create nodes, set
    parameters, etc.).

    Returns:
        int or None: Port number the server is listening on, or None.
    """
    try:
        import vibrante_hou_server
        if vibrante_hou_server.is_running():
            return vibrante_hou_server.get_port()
        return vibrante_hou_server.start()
    except ImportError:
        print("[Vibrante-Node] Warning: vibrante_hou_server module not found")
        return None
    except Exception as e:
        print(f"[Vibrante-Node] Warning: Failed to start command server: {e}")
        return None


def launch(hip_file="", extra_env=None):
    """Launch Vibrante-Node as a subprocess with Houdini Python on PYTHONPATH.

    The application is started as an independent process. Closing Houdini
    will NOT close Vibrante-Node and vice-versa.

    Architecture: Vibrante-Node runs as a subprocess with PyQt5.  A JSON-RPC
    command server (vibrante_hou_server) runs inside Houdini so that
    Houdini-specific nodes in Vibrante-Node can create/modify nodes in the
    live Houdini session.

    Args:
        hip_file:  Current .hip file path to pass as context (optional).
        extra_env: Additional environment variables to pass (merged last).
    """
    app_root = get_app_root()
    if not app_root:
        _show_error(
            "Cannot find Vibrante-Node installation.\n\n"
            "Please set VIBRANTE_NODE_APP in vibrante_node.json\n"
            "to the correct path."
        )
        return

    if not (_is_source_checkout(app_root) or _is_installed_package(app_root)):
        _show_error(
            "VIBRANTE_NODE_APP does not point to a Vibrante-Node installation:\n"
            f"{app_root}\n\n"
            "Use either a source checkout (the folder containing src/main.py) or,\n"
            "for `pip install vibrante-node`, the folder printed by:\n"
            '  python -c "import vibrante_node, os; '
            'print(os.path.dirname(vibrante_node.__file__))"'
        )
        return

    env = setup_env(hip_file=hip_file, extra_env=extra_env)

    # Start the Houdini command server so Vibrante-Node can talk back
    port = _ensure_command_server()
    if port:
        env["VIBRANTE_HOU_PORT"] = str(port)

    # Find system Python with PyQt5 (Houdini's Python doesn't have PyQt5)
    python_exe = _find_system_python()
    if not python_exe:
        _show_error(
            "Cannot find a Python installation with PyQt5.\n\n"
            "Install Vibrante-Node into a Python that matches Houdini's\n"
            "Python version (3.11 for Houdini 20.5):\n"
            "  pip install vibrante-node\n\n"
            "Or set VIBRANTE_PYTHON_EXE to the correct Python path."
        )
        return

    # Log key environment variables for debugging
    print(f"[Vibrante-Node] Python: {python_exe}")
    print(f"[Vibrante-Node] PYTHONPATH: {env.get('PYTHONPATH', '')}")
    print(f"[Vibrante-Node] HFS: {env.get('HFS', '(not set)')}")
    print(f"[Vibrante-Node] Command server port: {port or '(not started)'}")
    print(f"[Vibrante-Node] PATH (first 3): {os.pathsep.join(env.get('PATH', '').split(os.pathsep)[:3])}")

    log_path = _subprocess_log_path()
    log_handle = None
    try:
        # Rotate if the log has grown beyond 5 MB — keeps the file from
        # filling the user's home dir after many sessions, without losing
        # the most recent crash.
        try:
            if os.path.getsize(log_path) > 5 * 1024 * 1024:
                os.remove(log_path)
        except OSError:
            pass

        log_handle = open(log_path, "a", encoding="utf-8", buffering=1)
        argv, cwd, extra_path = _launch_command(app_root, python_exe)
        if extra_path:
            parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
            if extra_path not in parts:
                parts.append(extra_path)
            env["PYTHONPATH"] = os.pathsep.join(parts)
        log_handle.write(
            "\n" + ("=" * 78) + "\n"
            f"[{datetime.datetime.now().isoformat(timespec='seconds')}] "
            f"launch {' '.join(argv)} (cwd={cwd})\n"
            + ("=" * 78) + "\n"
        )
        log_handle.flush()

        create_flags = subprocess.CREATE_NEW_PROCESS_GROUP if platform.system() == "Windows" else 0
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            creationflags=create_flags,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )

        print(f"[Vibrante-Node] Subprocess log: {log_path}")
        _show_status(f"Vibrante-Node launched (PID: {proc.pid}) -- log: {log_path}")

    except Exception as e:
        if log_handle is not None:
            try:
                log_handle.close()
            except OSError:
                pass
        _show_error(f"Failed to launch Vibrante-Node:\n{str(e)}")


def launch_with_context():
    """Launch Vibrante-Node with the current HIP file context.

    Passes the current .hip file path and Houdini version as environment
    variables. Inside Vibrante-Node scripts, these are accessible via:
        os.environ.get('VIBRANTE_HIP_FILE')
        os.environ.get('VIBRANTE_HIP_NAME')
        os.environ.get('VIBRANTE_HOUDINI_VERSION')
    """
    try:
        import hou
        hip_file = hou.hipFile.path()
    except ImportError:
        hip_file = ""

    launch(hip_file=hip_file)


def launch_inprocess():
    """Launch Vibrante-Node as a subprocess with live HIP context.

    Originally this ran the UI inside Houdini's Python process using PySide2,
    but that causes segfaults due to metaclass incompatibilities between
    PySide2 (Houdini's Qt binding) and the PyQt5-based widget classes in
    Vibrante-Node.

    This now launches as a standalone subprocess (like launch_with_context)
    while passing all HIP context environment variables so Houdini scripts
    in Vibrante-Node can still access the current scene.

    Call from Houdini's Python Shell:
        import vibrante_node_houdini
        vibrante_node_houdini.launch_inprocess()
    """
    print("[Vibrante-Node] Launching with HIP context (subprocess mode)...")
    launch_with_context()
    _show_status("Vibrante-Node launched with HIP context")


def open_houdini_scripts_folder():
    """Open the Houdini-specific scripts directory in the file manager.

    Creates the directory if it does not exist. Users can place .py scripts
    here that will appear in Vibrante-Node's Scripts menu when launched
    from Houdini.
    """
    scripts_dir = _get_houdini_scripts_dir()
    if not scripts_dir:
        _show_error("Cannot determine Vibrante-Node app root.")
        return

    if not os.path.exists(scripts_dir):
        os.makedirs(scripts_dir)

    _open_folder(scripts_dir)


def open_houdini_nodes_folder():
    """Open the Houdini-specific nodes directory in the file manager.

    Creates the directory if it does not exist. Users can place node
    definition .json files here that will appear in Vibrante-Node's
    Library panel when launched from Houdini.
    """
    nodes_dir = _get_houdini_nodes_dir()
    if not nodes_dir:
        _show_error("Cannot determine Vibrante-Node app root.")
        return

    if not os.path.exists(nodes_dir):
        os.makedirs(nodes_dir)

    _open_folder(nodes_dir)


def show_about():
    """Show an about dialog for the Vibrante-Node Houdini integration."""
    app_root = get_app_root()
    hou_python = get_houdini_python_path()
    sys_python = _find_system_python()

    try:
        import hou
        hou_ver = hou.applicationVersionString()
    except ImportError:
        hou_ver = "(not available)"

    nodes_dir = _get_houdini_nodes_dir()
    scripts_dir = _get_houdini_scripts_dir()
    nodes_ok = "OK" if (nodes_dir and os.path.isdir(nodes_dir)) else "MISSING"
    scripts_ok = "OK" if (scripts_dir and os.path.isdir(scripts_dir)) else "MISSING"

    msg = (
        "Vibrante-Node Pipeline Editor - Houdini Integration\n"
        "====================================================\n\n"
        f"App Root:            {app_root or '(not found)'}\n"
        f"Houdini Version:     {hou_ver}\n"
        f"Houdini Python Libs: {hou_python or '(not found)'}\n"
        f"System Python:       {sys_python or '(not found)'}\n\n"
        "Houdini Plugin Paths (passed to subprocess on launch):\n"
        f"  v_nodes_dir    = {nodes_dir or '(not found)'}  [{nodes_ok}]\n"
        f"  v_scripts_path = {scripts_dir or '(not found)'}  [{scripts_ok}]\n\n"
        "Architecture:\n"
        "  Vibrante-Node runs in system Python 3.11 (with PyQt5).\n"
        "  A JSON-RPC command server runs inside Houdini (port 18811).\n"
        "  Houdini nodes in Vibrante-Node send commands to the server\n"
        "  to create/modify nodes in the live Houdini session.\n\n"
        "Environment Variables (vibrante_node.json):\n"
        "  VIBRANTE_NODE_APP    - Path to Vibrante-Node installation\n"
        "  VIBRANTE_PYTHON_EXE  - Override system Python path\n\n"
        "Environment Variables (set automatically on launch):\n"
        "  VIBRANTE_HOU_PORT    - Command server port (default: 18811)\n"
        "  VIBRANTE_HIP_FILE    - Current HIP file (Launch with Context)\n"
        "  v_nodes_dir          - Extra node dirs (v_nodes_houdini folder)\n"
        "  v_scripts_path       - Extra scripts dirs (v_scripts_houdini folder)\n\n"
        "Copyright 2026 Mahmoud Kamal - KamalTD\n"
    )

    try:
        import hou
        hou.ui.displayMessage(msg, title="About Vibrante-Node Integration")
    except (ImportError, AttributeError):
        print(msg)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _open_folder(path):
    """Cross-platform folder opener."""
    if platform.system() == "Windows":
        os.startfile(path)
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _show_error(message):
    """Show an error message in Houdini UI or print to console."""
    try:
        import hou
        hou.ui.displayMessage(
            message,
            title="Vibrante-Node",
            severity=hou.severityType.Error
        )
    except (ImportError, AttributeError):
        print(f"ERROR: {message}")


def _show_status(message):
    """Show a status message in Houdini or print to console."""
    try:
        import hou
        hou.ui.setStatusMessage(message, severity=hou.severityType.Message)
    except (ImportError, AttributeError):
        print(message)
