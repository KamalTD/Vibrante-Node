# vibrante-node-runtime

Shared, Qt-free runtime layer for [Vibrante-Node](https://github.com/KamalTD/Vibrante-Node):
the MCP server core, the 14 semantic runtime tools and the DCC (Houdini) bridge client.

This package is normally installed automatically as a dependency of
`vibrante-node` (GUI) or `vibrante-mcp` (standalone MCP server).

```bash
pip install vibrante-mcp      # MCP server without the GUI
pip install vibrante-node     # full visual node editor
```

## Licence

Hybrid licence (`LicenseRef-Vibrante-Node-Hybrid`): the runtime is
AGPL-3.0-or-later; `src/utils/` is MIT. See `LICENSE` and `LICENSES/` in the
distribution's `dist-info/licenses/` directory.
