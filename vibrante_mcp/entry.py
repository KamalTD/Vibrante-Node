"""Standalone ``vibrante-mcp`` console entry point.

Boot sequence is intentionally identical to the historical GUI shim
(``vibrante_node.mcp_cli``) and to ``scripts/run_vibrante_mcp.py`` so that the
MCP protocol surface, tool names, transport behaviour and error semantics are
unchanged regardless of which distribution supplied the console script.

Importing this module must not import PyQt5/PySide: all server code lives in
``src.runtime``, which is distributed by ``vibrante-node-runtime``.
"""

from src.runtime.mcp_transport import MCPTransport
from src.runtime.mcp_tool_registry import register_all_tools
from src.runtime.runtime_bootstrap import initialize_runtime


def main() -> None:
    """Block and serve MCP over stdio until the client disconnects."""
    transport = MCPTransport()

    # Warm up runtime singletons (fast - just touches the singleton instances)
    initialize_runtime()

    # Register all semantic orchestration tools
    register_all_tools(transport)

    # Block and serve over stdio
    transport.run_stdio()


if __name__ == "__main__":
    main()
