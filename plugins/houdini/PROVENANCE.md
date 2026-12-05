# Houdini Integration Plugin — Provenance Record

This record closes audit item **PI-C05 / P8-24** ("ownership and redistribution
evidence for `plugins/houdini/**`"). It is the evidence the audit asked for: an
owner declaration plus a reproducible chain of title from the repository.

## 1. Owner declaration

The project owner, **Mahmoud Kamal (KamalTD)**, declared on 2026-12-05 that he
personally authored the contents of `plugins/houdini/**`, holds the copyright,
and has authority to license it under the terms in `plugins/houdini/LICENSE`
and `COMMERCIAL_LICENSE.md`.

## 2. Chain of title (verifiable from git)

Reproduce with `git log --format='%an <%ae>' -- plugins/houdini | sort | uniq -c`.

| Evidence | Finding |
|---|---|
| Files | 213 tracked files: 201 JSON node definitions, 7 Python, 1 XML menu, 1 shelf, 1 Python panel, 1 PNG icon, `LICENSE` |
| Commit authors | Only the owner (`Mahmoud Kamal` / `KAMAL`, `m.kamalvfx@gmail.com`; GitHub `KamalTD`) |
| Pull requests | All merged PRs in the repository were opened by `KamalTD` |
| AI assistance | Some commits carry a `Co-Authored-By: Claude …` trailer. Anthropic's terms assign output rights to the user, so this does not introduce a third-party copyright holder |
| First / last commit | `5f80158` (2026-03-21) … current |
| Third-party code | None found: no foreign copyright or licence headers, no "adapted from / copied from" markers, no vendored packages, DLLs or binaries |
| Icon | `houdini/icons/vibrante-node-icon.png` is the project's own logo, not SideFX artwork |

## 3. What the plugin does and does not contain

* It **does not bundle** Houdini, PySide2 or any SideFX code. It runs inside
  the user's own licensed Houdini and uses Houdini's own Qt binding
  (`hutil.Qt`) only through Houdini's Python environment.
* It **does not bundle** PyQt5; it locates a separately installed Python with
  PyQt5 on the user's machine.
* "Houdini" is a trademark of SideFX Software Inc. and is used only
  nominatively to describe compatibility (see `plugins/houdini/LICENSE`).

## 4. Distribution decision

Because the owner holds all rights, the plugin is redistributed with the GUI
wheel, the GUI sdist and the Windows bundle under `plugins/houdini/LICENSE`.
`*.local.json` (local credential overrides with real tokens) are excluded from
every artifact by `setup.py`, `MANIFEST.in` and `tools/release/build_rc.py`.
