# Vibrante-Node v2.5.1 — Release Notes

**Released:** 2026-12-05
**Type:** Patch — licensing, packaging and distribution hygiene. No functional runtime change versus v2.5.0.

---

## Summary

v2.5.1 is the release-closure build for the 2.5 line. It ships the complete
licence payload with every distribution, removes Commercial plugin files from
the public packages, replaces vendor artwork with original badges, and makes
the PyPI build reproducible and self-verifying. Feature set, node library and
MCP tool surface (14 semantic tools) are identical to v2.5.0.

---

## Licensing

- **`LICENSES/` directory** shipped in all three distributions: verbatim
  AGPL-3.0, GPL-3.0 and LGPL-3.0 texts, CC BY 4.0 notice and a per-path scope map.
- **`LICENSE` clarified**: the Core Runtime (AGPL-3.0-or-later) explicitly
  excludes `src/utils/` and `src/nodes/base.py` (MIT); built-in node
  definitions (`nodes/*.json`) fall under the existing Commercial terms;
  CC BY 4.0 covers `docs/`, `docs_src/`, `examples/` and `node_examples/`.
- **Package metadata**: every wheel declares
  `License-Expression: LicenseRef-Vibrante-Node-Hybrid` and carries `LICENSE`,
  `LICENSES/*`, `COMMERCIAL_LICENSE.md` and `CLA.md` in `dist-info/licenses/`.
- **`COMMERCIAL_LICENSE.md`**: dangling `TRADEMARK_POLICY.md` references replaced
  by an inline trademark clause. The commercial grant itself is unchanged.
- **`THIRD_PARTY_NOTICES.txt`** bundled in the GUI package, with verbatim
  upstream texts and explicitly listed gaps.

## Distribution changes

- **`plugins/houdini/` is no longer included in the PyPI wheel or sdist.**
  It remains available in the source repository. Houdini users install the
  plugin from a source checkout (see *Integrations → Houdini* in the docs).
- **Icons**: `blender_icon.png`, `houdini_icon.png`, `maya_icon.jpg`,
  `prism_icon.png` and the Deadline image were replaced with original neutral
  letter badges at the same filenames and sizes. All node `icon_path`
  references keep working.
- **Docs**: CC BY 4.0 attribution footer on every page; `docs/LICENSE.txt`.

## Build & reproducibility

- Dependency locks in `packaging/locks/` and exact pins for the AppImage.
- New tooling: `tools/check_build_inputs.py` (51 build-input gates),
  `tools/gen_locks.py`, `tools/gen_third_party_notices.py`.
- `tools/release/build_rc.py` now gates every artifact on licence metadata,
  licence files and the absence of `plugins/`.

## Release channels

| Channel | Status |
|---|---|
| PyPI `vibrante-node-runtime`, `vibrante-node`, `vibrante-mcp` | Released |
| Windows standalone (PyInstaller) | Not released — bundled PyQt5/Qt licence compliance pending |
| Linux AppImage | Not released — same as Windows |
| Debian `.deb` | Not released — owner decision on node-definition licensing pending |

## Upgrade notes

```bash
pip install -U "vibrante-node==2.5.1"        # GUI (pulls vibrante-node-runtime==2.5.1)
pip install -U "vibrante-mcp==2.5.1"         # standalone MCP server
```

If you relied on `plugins/houdini/` from an installed wheel, point Houdini at a
source checkout of the repository instead.
