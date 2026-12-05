"""
Vibrante-Node MCP stdio server - installed console entry point.

The `vibrante-mcp` console script exposes the same runtime MCP server that
`scripts/run_vibrante_mcp.py` provides from a source checkout. The server
implementation (transport, tool registry, all 14 semantic tools) lives
entirely in `src/runtime`; this module is only a thin boot wrapper so the
installed package has a reliable, importable entry point.

Run:  vibrante-mcp   (requires the 'mcp' optional extra of this distribution)
"""

from src.runtime.mcp_transport import MCPTransport
from src.runtime.mcp_tool_registry import register_all_tools
from src.runtime.runtime_bootstrap import initialize_runtime


def main() -> None:
    """Block and serve MCP over stdio until the client disconnects.

    Mirrors the boot sequence of scripts/run_vibrante_mcp.py.
    """
    transport = MCPTransport()

    # Warm up runtime singletons (fast - just touches the singleton instances)
    initialize_runtime()

    # Register all 14 semantic orchestration tools
    register_all_tools(transport)

    # Block and serve over stdio
    transport.run_stdio()


if __name__ == "__main__":
    main()
