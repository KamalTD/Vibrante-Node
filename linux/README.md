# Vibrante-Node — Linux Installation Guide

> **v2.5.3 — AppImage and `.deb` are not published for 2.5.x.** The 2.5.0
> AppImage and `.deb` (and the Windows `.zip`) were withdrawn from GitHub on
> 2026-12-05: they bundled PyQt5/QScintilla (GPL-3.0-only) together with the
> Commercial-licensed node definitions and Houdini plugin, and those licences
> cannot both be honoured in one bundle (see
> [`packaging/LICENSING_DECISIONS.md`](../packaging/LICENSING_DECISIONS.md)).
> They return in **2.6.0**, which moves the GUI to **PySide6 (LGPL-3.0)**; the
> `.deb` will be a self-hosted *non-free* package.

For 2.5.x (current release **v2.5.3**), **pip from PyPI is the only supported
install method** on Linux:

| Method | Best for | Requires |
|--------|----------|----------|
| [pip (PyPI)](#method-1-pip-recommended) | Everyone on 2.5.x — desktop users, Houdini/Prism users, pipelines | Python 3.10 – 3.13 |
| [AppImage](#method-2-appimage-coming-in-260) | Not available for 2.5.x — returns in 2.6.0 | — |
| [.deb package](#method-3-deb-coming-in-260) | Not available for 2.5.x — returns in 2.6.0 (self-hosted, non-free) | — |

---

## Method 1: pip (Recommended)

Works on any distro with Python 3.10, 3.11, 3.12 or 3.13.  Integrates with
your existing Python environment, so the Houdini bridge and Prism plugins can
import your studio's libraries.

`pip install vibrante-node` installs the visual editor and the Houdini plugin;
the Qt-free core (`vibrante-node-runtime`) and PyQt5 are pulled in
automatically as dependencies.  For the headless MCP server without Qt/GUI,
install `vibrante-mcp` instead (`pip install vibrante-mcp`, then run
`vibrante-mcp`).

### Ubuntu 22.04 / 24.04

```bash
# Ensure Python 3.10+ and system PyQt5 are available
sudo apt install python3 python3-pip python3-pyqt5

# Install Vibrante-Node
pip install vibrante-node

# Launch
vibrante-node
```

### Rocky Linux 9 / AlmaLinux 9

> **Note:** Rocky 9's default Python is 3.9.  Install 3.11 (the VFX
> Reference Platform version) from EPEL or the Python 3 Software
> Collections before continuing.

```bash
# Enable EPEL and install Python 3.11
sudo dnf install epel-release
sudo dnf install python3.11 python3.11-pip

# Install Vibrante-Node under Python 3.11
python3.11 -m pip install vibrante-node

# Launch
vibrante-node
```

### Fedora 40+

```bash
pip install vibrante-node
vibrante-node
```

### Optional extras

```bash
# Add the full QScintilla code editor (syntax highlighting + autocomplete)
pip install "vibrante-node[editor]"

# Add Gemini AI chat integration
pip install "vibrante-node[ai]"

# Add the MCP protocol dependency
pip install "vibrante-node[mcp]"

# Everything at once
pip install "vibrante-node[all]"
```

### Wayland note (Ubuntu 24.04 / Fedora 40+)

PyQt5's Wayland backend is fragile.  If the app crashes on startup, force X11:

```bash
QT_QPA_PLATFORM=xcb vibrante-node
```

To make this permanent, add the following to `~/.bashrc` or `~/.profile`:

```bash
export QT_QPA_PLATFORM=xcb
```

---

## Method 2: AppImage (coming in 2.6.0)

**Not published for 2.5.x.**  A self-contained x86_64 AppImage returns in
2.6.0, built on PySide6 (LGPL-3.0).  Until then, use
[Method 1: pip](#method-1-pip-recommended).

If you still have the withdrawn 2.5.0 AppImage, replace it with the pip
install.

---

## Method 3: .deb (coming in 2.6.0)

**Not published for 2.5.x.**  A `.deb` for Ubuntu/Debian returns in 2.6.0 as
a self-hosted *non-free* package on PySide6.  Until then, use
[Method 1: pip](#method-1-pip-recommended).

If you installed the withdrawn 2.5.0 `.deb`, remove it before switching to
pip:

```bash
sudo dpkg -r vibrante-node
```

Maintainers: build instructions for both artifacts remain in
[BUILDING.md](BUILDING.md).

---

## Troubleshooting

### "Could not connect to display" / blank window on startup

Force X11 mode:

```bash
QT_QPA_PLATFORM=xcb vibrante-node
```

If you are running in a desktop session without Xwayland, install it:

```bash
# Ubuntu
sudo apt install xwayland

# Fedora / Rocky
sudo dnf install xorg-x11-server-Xwayland
```

### "libxcb-icccm.so.4: cannot open shared object file"

Install the missing xcb library:

```bash
# Ubuntu / Debian
sudo apt install libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0

# Fedora / Rocky
sudo dnf install xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil
```

### Houdini bridge: SELinux blocking the TCP connection (Rocky / Alma)

The Houdini bridge connects on TCP port 18811 (localhost only).  If you
see `ConnectionRefusedError` and SELinux is in enforcing mode, allow it:

```bash
sudo setsebool -P nis_enabled 1
# or, more precisely:
sudo semanage port -a -t http_port_t -p tcp 18811
```

### "ImportError: No module named PyQt5" (pip install)

The `vibrante-node` pip package declares `PyQt5` as a dependency, but on
some distros pip cannot build the Qt platform plugin from source.  Install
the system package instead and link it into your virtual environment:

```bash
# Ubuntu
sudo apt install python3-pyqt5
pip install --no-deps vibrante-node   # skip PyQt5, use system one
```

### No Houdini/Prism nodes appear

Prism and Houdini nodes need your studio's Python libraries.  Install
Vibrante-Node with pip into the Python interpreter where Prism, houdini, and
studio packages are importable.

---

## User data location

Vibrante-Node stores your custom nodes and workflows in:

```
~/.local/share/vibrante-node/
```

This directory is created automatically on first launch.  Back it up
regularly — it is NOT managed by the package manager.
