# Licence texts and scope map

This directory holds the verbatim licence texts referenced by the project's
hybrid `LICENSE`, plus a scope map so that each path in a distribution can be
matched to exactly one set of terms.

| File | Status | Applies to |
|---|---|---|
| `AGPL-3.0.txt` | Verbatim GNU AGPL v3 (34,503 B) | Core Runtime |
| `GPL-3.0.txt` | Verbatim GNU GPL v3 (35,149 B) | Any GPL-licensed component or bundle (for example PyQt5); required reference for a standalone bundle that embeds it |
| `LGPL-3.0.txt` | Verbatim GNU LGPL v3 (7,652 B) | Qt 5 libraries when redistributed, and any LGPL-3.0 component |
| `CC-BY-4.0.txt` | Verbatim CC BY 4.0 legal code (18,657 B) | Documentation and examples |
| `CC-BY-4.0-SCOPE.md` | Scope + attribution notice | Which paths the CC BY grant covers |

The AGPL, GPL and LGPL texts were copied from the Free Software Foundation's
canonical files at
`https://www.gnu.org/licenses/{agpl,gpl,lgpl}-3.0.txt`; the CC BY text from
`https://creativecommons.org/licenses/by/4.0/legalcode.txt`. Nothing is
paraphrased or retyped.

## Per-path scope

| Path | Terms | Evidence |
|---|---|---|
| `src/**` except `src/utils/**` and `src/nodes/base.py` | AGPL-3.0-or-later | `LICENSE`, "Core Runtime" section and its scope statement |
| `src/utils/**` | MIT | `LICENSE`, "SDK / Public API" grant, "Scope of this grant" |
| `src/nodes/base.py` | MIT | same |
| `nodes/*.json` | Commercial License | `LICENSE`, "Official Plugins, Nodes & Enterprise Integrations"; `COMMERCIAL_LICENSE.md` |
| `plugins/houdini/**` | Commercial License | `LICENSE`; `plugins/houdini/LICENSE`; `COMMERCIAL_LICENSE.md` |
| `docs/**`, `docs_src/**`, `examples/**`, `node_examples/**` | CC BY 4.0 | `LICENSE`; `LICENSES/CC-BY-4.0.txt`; `LICENSES/CC-BY-4.0-SCOPE.md` |
| Third-party dependencies | Their own terms | `packaging/THIRD_PARTY_NOTICES.txt` |

Where two grant statements could overlap, the more specific statement wins: the
MIT grant explicitly names `src/utils/` and `src/nodes/base.py`, so those paths
are MIT-licensed and the AGPLv3 does not additionally apply to them. Every other
file in `src/` remains AGPL-3.0-or-later.

## Component separation

The published Python distributions (`vibrante-node`, `vibrante-node-runtime`,
`vibrante-mcp`) are aggregates of independently-licensed components. The three
distributions share one `LICENSE` because they are built from one repository,
but each distribution's metadata asserts the `LicenseRef-Vibrante-Node-Hybrid`
identifier, which points at that notice rather than at a single SPDX licence.

`plugins/houdini/**` is owner-authored (chain of title in
`plugins/houdini/PROVENANCE.md`) and ships with the GUI distribution under
`plugins/houdini/LICENSE` and the Commercial License. It is not part of the
runtime or MCP distributions.

## Why GPLv3 and LGPLv3 texts ship here

PyQt5 is a declared dependency of the GUI wheel (not bundled), and PyQt5/Qt are
embedded in the Windows and AppImage bundles, which are **not** released for
2.5.x. The texts are shipped so that any later bundle can satisfy GPLv3 §4/§6
and LGPLv3 §4 without another licence-text gap. Shipping a licence text is not
a claim that the corresponding obligation has been discharged: the bundle
also needs complete corresponding source, a single consistent licence position
and (for LGPL) a relinkable form or written offer.

## Icons

`icons/` contains project-original generic UI glyphs plus neutral letter badges
that replaced five vendor-supplied images in 2.5.0. No vendor logo artwork is
shipped. See `icons/README.md`. Vendors' product names remain trademarks of
their respective owners; their use in node names is nominative only.
