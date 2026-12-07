# Vibrante-Node v2.5.3 — Release Notes

**Released:** 2026-12-07
**Type:** Patch — security hardening. Also the first PyPI release of the v2.5.2 changes (v2.5.2 was tagged on GitHub but not published to PyPI).

---

## Upgrading from 2.5.1 (PyPI)

```bash
pip install -U "vibrante-node==2.5.3"        # GUI + Houdini plugin
pip install -U "vibrante-mcp==2.5.3"         # standalone MCP server
```

This release contains everything below **and** the v2.5.2 changes
(`RELEASE_v2.5.2.md`): the Houdini integration plugin ships in the
`vibrante-node` package again, and the licensing decisions are recorded in
`packaging/LICENSING_DECISIONS.md`.

---

## Security

### Confirmation before running code from a workflow file

Workflow files can contain Python code (`python_script` nodes) or nodes that
run code and external programs (`*_headless`, `prism_eval`,
`prism_monkey_patch`, `deadline_*`). Opening such a file and pressing **Run**
used to execute it without warning.

Now, before running a workflow **opened from a file** that contains such
nodes, Vibrante-Node asks:

> **Run code from this workflow?** — lists each node and the first line of its code.
> Buttons: **Trust and Run** · **Cancel** (default)

- Trust is remembered for that file's exact **content**. If the code in the file
  changes, you are asked again.
- No prompt for workflows you build or save yourself, or for workflows that
  ship with Vibrante-Node.
- Tabs restored after a crash always ask.

### Other fixes
- Scripting console `git.commit(msg)` passed the message through a shell, so
  quotes in a message could run commands. It now calls git directly.
- Dependency pins updated: `starlette` 1.10.0, `anyio` 4.16.0,
  `opentelemetry-api` 1.46.1. `pip-audit` reports no known vulnerabilities.
- CI now blocks any change that pins a dependency with a known vulnerability.

## Quality
- Fixed a dead helper that would raise `UnboundLocalError`, a duplicate
  dictionary key, and a late-bound loop variable in a callback.
- Removed 133 unused imports.
- 26 new tests (10,232 in total).

No change to the node library, workflows, MCP tool surface (14 tools) or file
formats.
