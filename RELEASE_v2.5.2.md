# Vibrante-Node v2.5.2 — Release Notes

**Released:** 2026-12-05
**Type:** Patch — the Houdini integration plugin ships again; licensing decisions recorded. No runtime behaviour change versus v2.5.1.

---

## Summary

v2.5.1 left `plugins/houdini/` out of the PyPI packages while its ownership was
unrecorded. The owner authored the plugin, and the chain of title is now on
record, so the plugin is back in the `vibrante-node` package. This release also
records the licensing decisions for the standalone Windows, AppImage and Debian
builds.

---

## Houdini plugin is back

- `plugins/houdini/` (200 Houdini node definitions, launcher scripts, shelf,
  menu and Python panel) is included in the `vibrante-node` wheel and sdist again.
- `plugins/houdini/PROVENANCE.md` records the owner declaration and the git
  chain of title.
- Local credential overrides (`vibrante_node.local.json`) can never ship: they
  are excluded in `setup.py`, `MANIFEST.in` and the release build, and the
  build fails if one reaches a package.
- The "plugin not shipped" notes were removed from the documentation.

The plugin is part of the GUI package only; `vibrante-node-runtime` and
`vibrante-mcp` are unchanged in content.

## Licensing decisions

Recorded in `packaging/LICENSING_DECISIONS.md`:

| Channel | Decision |
|---|---|
| PyPI (`vibrante-node`, `vibrante-node-runtime`, `vibrante-mcp`) | Released. PyQt5 is declared as a dependency, never bundled |
| Windows `.zip`, Linux AppImage | Not released until the GUI moves from PyQt5 / QScintilla (GPL-3.0) to PySide6 (LGPL-3.0), planned for 2.6.0 |
| Debian `.deb` | Self-hosted non-free package on PySide6, from 2.6.0 |

The PyQt5-based Windows `.zip`, AppImage and `.deb` attached to the v2.5.0
GitHub release were withdrawn for the same reason.

## Build

- `.gitattributes` keeps Linux shell scripts on LF line endings.
- The Linux release workflow runs manually only, so no standalone bundle can
  be attached to a release automatically.
- `tools/check_build_inputs.py`: 54 gates, including the plugin provenance
  record, credential-file exclusion and the one-folder PyInstaller layout.

## Upgrade

```bash
pip install -U "vibrante-node==2.5.2"        # GUI + Houdini plugin
pip install -U "vibrante-mcp==2.5.2"         # standalone MCP server
```

To use the installed plugin, set `VIBRANTE_NODE_APP` in your Houdini package
file (`vibrante_node.json`) to the installed package folder. Find it with:

```bash
python -c "import vibrante_node, os; print(os.path.dirname(vibrante_node.__file__))"
```

A source checkout keeps working as before.
