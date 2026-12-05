# vibrante-mcp

Standalone [Model Context Protocol](https://modelcontextprotocol.io) server for
[Vibrante-Node](https://github.com/KamalTD/Vibrante-Node). It exposes 14
validated, semantic tools (scene context, planning, preview, transactional
execution, review) to MCP clients such as Claude, Codex or Cursor, without the
Qt GUI.

```bash
pip install vibrante-mcp
vibrante-mcp            # starts the MCP stdio server
```

Houdini operations require a running Houdini session with the Vibrante bridge
(available from the source repository's `plugins/houdini/`).

## Licence

Hybrid licence (`LicenseRef-Vibrante-Node-Hybrid`); see `LICENSE` and
`LICENSES/` in the distribution's `dist-info/licenses/` directory.
