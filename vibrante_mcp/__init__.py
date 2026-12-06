"""Vibrante-Node MCP distribution.

This package is the entry-point owner for the standalone ``vibrante-mcp``
distribution (Option C1).  It contains no runtime logic of its own: the MCP
server implementation lives in the shared ``vibrante-node-runtime``
distribution (``src.runtime``), and the GUI distribution keeps its historical
``vibrante_node.mcp_cli`` console script as a compatibility shim.
"""

__version__ = "2.5.2"
