# Vibrante-Node v2.5.4 — Release Notes

**Released:** 2026-12-09
**Type:** Patch — Houdini plugin works with `pip install vibrante-node`; PyPI metadata update.

---

## Upgrading

```bash
pip install -U "vibrante-node==2.5.4"        # GUI + Houdini plugin
pip install -U "vibrante-mcp==2.5.4"         # standalone MCP server
```

No workflow, node or configuration changes are needed.

---

## Fixed

### Houdini plugin could not launch the editor from a pip install

Since 2.5.2/2.5.3 the Houdini plugin ships inside the `vibrante-node` package,
but its launcher only understood a source checkout: it required
`<VIBRANTE_NODE_APP>/src/main.py`. In a pip install `src/` sits next to the
`vibrante_node` package in `site-packages`, so following the documented setup
stopped Houdini with *"Cannot find src/main.py"*.

`plugins/houdini/houdini/scripts/python/vibrante_node_houdini.py` now:

- accepts both layouts for `VIBRANTE_NODE_APP`: a source checkout, or the
  installed `vibrante_node` package folder; a `site-packages` folder is
  resolved to the package inside it;
- launches pip installs with `python -m vibrante_node.app` (the same entry
  point as the `vibrante-node` command) and keeps `python src/main.py` for
  checkouts;
- prefers the Python interpreter that owns the install (it already has PyQt5).

Setup for a pip install:

```bash
python -c "import vibrante_node, os; print(os.path.dirname(vibrante_node.__file__))"
```

Put the printed folder in `VIBRANTE_NODE_APP` in the Houdini package file
`vibrante_node.json`. The launch path was verified end to end against a real
PyPI install (the editor starts and registers all 200 Houdini plugin nodes).

## Changed

- PyPI metadata: development status **Beta**, Python 3.13 classifier, and
  Documentation / Changelog project URLs.
- Documentation, README and website synced with 2.5.x: pip is the install
  channel until 2.6.0; 169 built-in + 200 Houdini plugin nodes; 14 MCP tools;
  Python 3.10–3.13.
- Docs portal: licence footer on the index page; links to `.md` sources now
  point to portal pages or GitHub.

## Tests

- `tests/unit/test_houdini_plugin_launcher.py` — 8 tests (7 fail on the 2.5.3
  launcher).
