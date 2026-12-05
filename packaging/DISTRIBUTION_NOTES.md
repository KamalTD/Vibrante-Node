# Vibrante-Node distribution notes (C1 split)

These notes describe the three release-candidate distributions produced by
`tools/release/build_rc.py`. They are packaging notes, not a licensing opinion.

## Ownership

| Distribution | Installs | Must not install |
|---|---|---|
| `vibrante-node-runtime` | `src/__init__.py`, `src/runtime/**`, `src/utils/{__init__,hou_bridge,vibrante_config}.py` | GUI (`vibrante_node/**`), `src/core`, `src/models`, `src/nodes`, `src/ui`, Qt-coupled utils |
| `vibrante-node` | `vibrante_node/**`, GUI source (`src/main.py`, `src/core`, `src/models`, `src/nodes`, `src/ui`, Qt-coupled `src/utils/*`), bundled data | `src/runtime/**`, `src/__init__.py`, `src/utils/__init__.py`, `src/utils/{hou_bridge,vibrante_config}.py` |
| `vibrante-mcp` | `vibrante_mcp/**` only | any `src/**` or `vibrante_node/**` file |

Both the GUI wheel and the runtime wheel install into the same top-level `src`
package. Ownership is exclusive per file so that uninstalling one distribution
cannot delete files owned by the other. The GUI wheel omits the `src` and
`src.utils` package markers; the runtime wheel supplies them. The runtime
distribution is a hard, exactly-pinned dependency of the GUI distribution.

The GUI console script `vibrante-mcp` (`vibrante_node.mcp_cli:main`) is kept as
a compatibility shim. `vibrante-mcp` (the distribution) installs the canonical
`vibrante-mcp` console script via `vibrante_mcp.entry:main`. Both boot the same
`src.runtime` transport and register the same 14 tools; no runtime, protocol,
tool-name, transport or error-shape code was changed by the split.

## Deliberately excluded directories

`config/` and `semantic_packs/` are **not** shipped in either the wheel or the
sdist (verified by inspecting both).

Documented degradation:

* `config/semantic_vocabulary.json` — read lazily by
  `src/runtime/goal_decomposer.py` from the source-tree path. If the file is
  absent, `_load_vocabulary()` leaves the value `None`; the decomposer uses its
  built-in deterministic logic. This input is enrichment only.
* `config/artistic_constraints.json` — read lazily by
  `src/runtime/review_engine.py`. If absent, `_load_constraints()` leaves the
  value `None` and the review engine runs without the extra artistic
  constraints file.
* `semantic_packs/` — no Python module, JSON node, workflow or documentation
  file in the repository references this directory. Omitting it therefore
  removes unused data only; there is no loader and no runtime fallback path to
  degrade.

Neither directory is required for the MCP server, the GUI, node registration or
workflow execution. Source checkouts continue to use them when present.

## Included data (GUI wheel and sdist)

`vfx_workflows/`, `website_examples/`, `examples/*.md`,
`docs/validation.json`, `docs/portal/search.json`, `docs/LICENSE.txt`,
`LICENSES/` and `COMMERCIAL_LICENSE.md` are all present in both artifacts.
`plugins/houdini/**` ships in both artifacts with its own `LICENSE` and
`PROVENANCE.md`; local credential overrides (`*.local.json`) are excluded. The docs portal
(including `search.json`) is regenerated into the build stage with
`tools/build_docs_portal.py`; two independent runs produce byte-identical
`search.json` and `index.html`.

## Licensing metadata

Each of the three distributions asserts `License-Expression:
LicenseRef-Vibrante-Node-Hybrid`, a PEP 639 custom licence reference that points
at the hybrid notice instead of misrepresenting the aggregate as a single SPDX
licence. `LICENSE` is shipped in `*.dist-info/licenses/`, together with the verbatim
AGPL-3.0, GPL-3.0, LGPL-3.0 and CC BY 4.0 texts and the scope map
(`LICENSES/*`). The GPL and LGPL texts are carried so that a later
standalone bundle can meet PyQt5/Qt obligations without another gap; they
do not by themselves discharge those obligations.
`COMMERCIAL_LICENSE.md` and `CLA.md` ship with each artifact because
`nodes/*.json` is distributed under the Commercial License.

## Known gaps

* `icons/houdini.svg` is present and is bundled. It is a project-original
  generic UI glyph (byte-identical to `icons/code.svg`), not the SideFX
  Houdini logo. Five vendor-supplied images were replaced with neutral
  badges in 2.5.0; see `icons/README.md`.
* The standalone channels (Windows PyInstaller, Linux AppImage, Debian) are
  **not** released for 2.5.x. The owner decision is recorded in
  `packaging/LICENSING_DECISIONS.md`: move the GUI from PyQt5 (GPL) to
  PySide6 (LGPL) before any of them ships.
* No commit, tag, push, upload or publication is performed by the build or
  verification scripts. `dist/` is never read, written or deleted; its existing
  artifacts remain byte-identical.
