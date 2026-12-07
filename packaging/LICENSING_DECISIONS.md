# Licensing Decisions — Owner Record

**Owner:** Mahmoud Kamal (KamalTD) · **Recorded:** 2026-12-05 · **Applies from:** 2.5.2 (tagged), first on PyPI in 2.5.3

This file records the owner's decisions on the three items left open by the
P8 release closure. Each decision is grounded in the licence terms of the
libraries involved. It replaces the earlier "blocked pending legal review"
status for these items.

> These are engineering decisions based on the published licence terms and the
> licensors' own FAQs. They are not legal advice. A lawyer review is advisable
> before selling commercial licences at scale, but none of the decisions below
> depends on one.

---

## D-1 · `plugins/houdini/**` — ship it (closes PI-C05 / P8-24)

**Fact.** The audit item asked for evidence that the project holds the rights
to the plugin. The evidence is now on record in `plugins/houdini/PROVENANCE.md`:

* Owner declaration: the owner authored the plugin and holds the copyright.
* Git chain of title: every commit touching `plugins/houdini/` is by the owner;
  every merged PR in the repository is by `KamalTD`; no foreign copyright
  headers, copied-code markers, vendored packages or binaries.
* The plugin bundles no SideFX code, no PySide2 and no PyQt5.

**Decision.** Ship the plugin again in the GUI wheel, the GUI sdist and the
Windows bundle, under `plugins/houdini/LICENSE`. Local credential overrides
(`*.local.json`, which hold real tokens) are excluded by `setup.py`,
`MANIFEST.in` and `tools/release/build_rc.py`, and the build fails if one ever
reaches an artifact.

---

## D-2 · Windows and AppImage bundles — move the GUI to PySide6 before shipping

### The licence facts

| Library | Licence (PyPI metadata) | What it means for a bundled app |
|---|---|---|
| PyQt5 5.15.11 | **GPL v3** only (or a paid Riverbank licence) | Anything distributed *with* it must be under a GPL-compatible licence |
| PyQt5-Qt5 5.15.x (Qt itself) | LGPL v3 | Fine for proprietary apps if Qt stays replaceable |
| QScintilla 2.14.1 | **GPL v3** only (or a paid Riverbank licence) | Same as PyQt5 |
| PyQt5-sip | BSD-2-Clause | No issue |
| **PySide6** (Qt for Python, The Qt Company) | **LGPL-3.0** OR GPL-2.0 OR GPL-3.0 | Fine for proprietary apps if PySide6/Qt stay replaceable |

Riverbank's licence FAQ (Q1) states it directly: *"If your license is
incompatible with the GPL then you need a commercial PyQt license."*

### Why the current bundle cannot ship

The Windows `.zip` and the AppImage contain, in one download:

1. PyQt5 + QScintilla — **GPL-3.0**, and
2. `nodes/*.json` and `plugins/houdini/**` — **Commercial License**, whose §5
   forbids redistribution and §3 requires paid licences for studio use.

The GPL forbids distributing the combined application under terms that add
restrictions (GPLv3 §10, §12). The node code imports the GUI and runs in the
same process, so it is not a "mere aggregation". The two sets of terms
contradict each other inside a single bundle. Shipping a GPL text next to them
does not fix that.

The Python wheels on PyPI are **not** affected: they only *declare* PyQt5 as a
dependency and the user's `pip` installs it separately (Riverbank FAQ Q11/Q12
cover this distribution model). That is why 2.5.1 shipped to PyPI.

### Options considered

| Option | Cost | Keeps the Commercial model? | Verdict |
|---|---|---|---|
| A. Buy a Riverbank commercial PyQt licence | Paid per developer + ~60 % yearly renewal (Riverbank "Buy" page). Covers QScintilla too | Yes | Works, but a recurring cost for one bundling channel |
| B. Relicense everything under GPL-3.0 | Free | **No**: ends the Commercial node/plugin terms | Rejected: removes the business model |
| **C. Port the GUI to PySide6 (LGPL)** | One-time engineering work (sized below) | **Yes** | **Chosen** |
| D. Keep shipping the current bundles | — | — | Rejected: GPL violation |

### Decision

**Port the GUI to PySide6 in 2.6.0, then ship Windows and AppImage again.**
The project already routes most Qt access through `src/utils/qt_compat.py`
(28 files); 6 files import PyQt5 directly. Measured Qt5→Qt6 breakages in
`src/` + `vibrante_node/`: 14 `exec_()` calls, 3 `QRegExp`, 4 `QAction`
imports from `QtWidgets`, 3 `pyqtSignal/pyqtSlot`, 1 `setMargin`, and about
43 `pos()/globalPos()` uses to review. No `QtWebEngine`, no `sip`.

QScintilla has no LGPL version, so the code editor uses the existing
`QPlainTextEdit` fallback (already implemented in `src/ui/code_editor.py`)
plus a Python syntax highlighter. This removes the last GPL component.

LGPL conditions the PySide6 bundles must meet, to be checked by the build:

1. Use the PyInstaller **one-folder** build (already `exclude_binaries=True`
   + `COLLECT`), so the Qt/PySide6 DLLs stay separate and replaceable.
2. Ship the LGPL-3.0 and GPL-3.0 texts (already in `LICENSES/`) and the
   Qt/PySide6 notices in `THIRD_PARTY_NOTICES.txt`.
3. State the exact Qt/PySide6 version and where its source can be obtained
   (written offer or link to `download.qt.io`).
4. Do not forbid reverse engineering of the Qt parts. `COMMERCIAL_LICENSE.md`
   §8.2 is limited to "commercially licensed binary components", so it does
   not cover Qt; keep it that way.

### Immediate actions taken now

* `.github/workflows/linux-release.yml` no longer runs automatically on
  `release: published`. It had tried to build and attach an AppImage and .deb
  to v2.5.1, and failed only because of CRLF line endings. It is manual-only
  until D-2 is done.
* The 2.5.0 GitHub release still carries a Windows `.zip`, an AppImage and a
  `.deb` built with PyQt5. **Recommendation: remove those three assets** (the
  wheel stays). The owner decides whether to delete them.

---

## D-3 · Debian `.deb` — ship it as a non-free package after D-2

### The facts

* The `.deb` does **not** bundle PyQt5. It installs the wheel with `--no-deps`
  and `Depends:` on Debian's own `python3-pyqt5`. So the PyQt5 conflict in D-2
  is weaker here, but the installed program still links the GPL binding at
  runtime with Commercial node code.
* Debian's Free Software Guidelines (DFSG §1, §3, §6) require free
  redistribution, permission to modify, and no discrimination against fields
  of endeavour. The Commercial License fails all three: §5 forbids
  redistribution, and §3 charges studios but not individuals.

### Options considered

| Option | Verdict |
|---|---|
| Relicense `nodes/*.json` under AGPL/MIT for Debian only | Rejected: one free copy anywhere ends the Commercial terms everywhere |
| Ship a `.deb` with no built-in nodes | Rejected: the editor is not useful without its node library |
| **Ship the full `.deb` as a non-free, self-hosted package** | **Chosen** |

### Decision

1. The project `.deb` is a **third-party, non-free package**, distributed from
   GitHub Releases (never submitted to Debian `main`). `linux/deb/control` now
   declares `Section: non-free/graphics`.
2. It switches to Debian's `python3-pyside6.*` packages together with D-2, so
   the only Qt dependency is LGPL.
3. It ships again from 2.6.0 together with Windows and AppImage.

---

## Summary

| Item | Before | Decision | Ships |
|---|---|---|---|
| `plugins/houdini/**` | Excluded; "ownership unproven" | Owner-authored, provenance recorded | **Now** (GUI wheel/sdist; PyPI from 2.5.3) |
| Windows bundle | NO-GO | Port GUI to PySide6 (LGPL), drop QScintilla | 2.6.0 |
| AppImage | NO-GO; auto-build still active | Same as Windows; auto-build disabled now | 2.6.0 |
| Debian `.deb` | NO-GO | Non-free self-hosted package on PySide6 | 2.6.0 |
| PyPI wheels | Shipped | Unchanged: declare, don't bundle | Already live |

### References

* Riverbank Computing, *License FAQ*: <https://www.riverbankcomputing.com/commercial/license-faq>
* Riverbank Computing, *Buy PyQt*: <https://www.riverbankcomputing.com/commercial/buy>
* Qt for Python licensing (LGPLv3 / GPLv2 / commercial): <https://wiki.qt.io/Qt_for_Python>
* PyPI licence metadata: PyQt5 5.15.11 "GPL v3"; QScintilla 2.14.1 "GPL v3";
  PyQt5-Qt5 "LGPL v3"; PySide6 6.12.1 "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only"
* Debian Free Software Guidelines: <https://www.debian.org/social_contract#guidelines>
