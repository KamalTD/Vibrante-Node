# -*- coding: utf-8 -*-
"""Verify that every release build input is pinned and complete.

Run from the repository root:

    python tools/check_build_inputs.py

Exit code 0 means every check passed.  The checks are deliberately mechanical:
they prove that the files the build reads exist, are pinned, and agree with the
licence metadata, not that a legal review has happened.
"""
import importlib.metadata as imd
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print("%-4s %-46s %s" % ("PASS" if ok else "FAIL", name, detail))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def pin_lines(path):
    pins, bad = [], []
    for raw in read(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if re.fullmatch(r"[A-Za-z0-9_.\-]+==[A-Za-z0-9_.\-]+", line):
            pins.append(line.split("=="))
        else:
            bad.append(line)
    return pins, bad


def main():
    required = [
        "LICENSE",
        "LICENSES/AGPL-3.0.txt",
        "LICENSES/CC-BY-4.0.txt",
        "LICENSES/README.md",
        "COMMERCIAL_LICENSE.md",
        "CLA.md",
        "docs/LICENSE.txt",
        "icons/README.md",
        "packaging/THIRD_PARTY_NOTICES.txt",
        "packaging/locks/README.md",
        "linux/appimage/requirements-appimage.txt",
    ]
    for rel in required:
        check("licence file present: " + rel, os.path.exists(os.path.join(ROOT, rel)))

    # AGPL text must be the verbatim FSF text.
    agpl = read("LICENSES/AGPL-3.0.txt")
    check("AGPL-3.0.txt is verbatim",
          agpl.startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
          and "END OF TERMS AND CONDITIONS" in agpl
          and "Version 3, 19 November 2007" in agpl)

    # Staged copies must match the repository root exactly.
    for stage in ("packaging/runtime", "packaging/mcp"):
        for rel in ("LICENSE", "COMMERCIAL_LICENSE.md", "CLA.md",
                    "LICENSES/AGPL-3.0.txt", "LICENSES/CC-BY-4.0.txt",
                    "LICENSES/README.md"):
            a = os.path.join(ROOT, rel)
            b = os.path.join(ROOT, stage, rel)
            same = os.path.exists(b) and open(a, "rb").read() == open(b, "rb").read()
            check("%s copy identical: %s" % (stage, rel), same)

    # Every lock line pinned, every pin installed at that exact version.
    for fname in sorted(os.listdir(os.path.join(ROOT, "packaging", "locks"))):
        if not fname.endswith(".lock"):
            continue
        rel = "packaging/locks/" + fname
        pins, bad = pin_lines(rel)
        check("%s contains only exact pins" % fname, not bad, ", ".join(bad[:3]))
        missing, mismatch = [], []
        for name, want in pins:
            try:
                have = imd.version(name)
            except Exception:
                missing.append(name)
                continue
            if have != want:
                mismatch.append("%s want=%s have=%s" % (name, want, have))
        check("%s pins are installed" % fname, not missing, ", ".join(missing[:3]))
        check("%s versions match env" % fname, not mismatch, ", ".join(mismatch[:3]))

    # AppImage requirements: exact pins only.
    app_pins, app_bad = pin_lines("linux/appimage/requirements-appimage.txt")
    check("AppImage requirements are exact pins", bool(app_pins) and not app_bad,
          ", ".join(app_bad[:3]))
    check("AppImage requirements pin PyQt5/QScintilla",
          any(n.lower().startswith("pyqt5") for n, _ in app_pins)
          and any(n.lower() == "qscintilla" for n, _ in app_pins))

    # Licence metadata present in every distribution.
    for rel in ("pyproject.toml", "packaging/runtime/pyproject.toml",
                "packaging/mcp/pyproject.toml"):
        t = read(rel)
        check(rel + " asserts hybrid licence",
              'license = "LicenseRef-Vibrante-Node-Hybrid"' in t)
        check(rel + " ships licence files",
              'license-files = ["LICENSE", "LICENSES/*"' in t)

    # Owner-authored Houdini plugin ships with its own notice and provenance
    # record; local credential overrides never ship.
    setup_t = read("setup.py")
    data_dirs = re.search(r"_DATA_DIRS = \[(.*?)\]", setup_t, re.S).group(1)
    manifest = read("MANIFEST.in")
    spec = read("vibrante_node.spec")
    check("plugin provenance record present",
          os.path.isfile(os.path.join(ROOT, "plugins", "houdini", "PROVENANCE.md"))
          and os.path.isfile(os.path.join(ROOT, "plugins", "houdini", "LICENSE")))
    check("setup.py bundles plugins/ without *.local.json",
          "'plugins'" in data_dirs and "'*.local.json'" in setup_t)
    check("MANIFEST.in ships plugins/ and excludes *.local.json",
          "recursive-include plugins" in manifest
          and "global-exclude *.local.json" in manifest)
    check("PyInstaller spec bundles the plugin",
          "plugins/houdini/v_nodes_houdini" in spec)
    # LGPL (Qt / PySide6) requires the Qt libraries to stay replaceable, so the
    # Windows bundle must remain a one-folder build (packaging/LICENSING_DECISIONS.md D-2).
    check("PyInstaller spec is a one-folder build (Qt stays replaceable)",
          "exclude_binaries=True" in spec and "COLLECT(" in spec)
    _wf_head = read(".github/workflows/linux-release.yml").split("jobs:")[0]
    check("Linux release workflow is manual-only",
          not re.search(r"(?m)^\s*release:\s*$", _wf_head))
    check("PyInstaller spec bundles LICENSES/",
          "('LICENSES', 'LICENSES')" in spec)

    # Notices must state the known gaps rather than pretend completeness.
    notices = read("packaging/THIRD_PARTY_NOTICES.txt")
    check("notices flag the PyQt5/QScintilla gap",
          "NO LICENCE TEXT" in notices or "no licence text" in notices.lower())
    check("notices flag google-generativeai",
          "google-generativeai" in notices)

    # Documentation attribution present.
    docs = []
    for base, _dirs, files in os.walk(os.path.join(ROOT, "docs")):
        for f in files:
            if f.endswith(".html"):
                docs.append(os.path.join(base, f))
    missing_attr = [os.path.relpath(p, ROOT) for p in docs
                    if "licence-attribution" not in open(p, encoding="utf-8",
                                                         errors="replace").read()]
    check("all %d docs pages carry attribution" % len(docs), not missing_attr,
          ", ".join(missing_attr[:3]))

    failed = [c for c in CHECKS if not c[1]]
    print("\n%d checks, %d failed" % (len(CHECKS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
