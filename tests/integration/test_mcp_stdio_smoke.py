"""End-to-end MCP stdio smoke test — regression guard for audit finding F-01.

The unit tests in ``tests/unit/test_mcp_transport.py`` mock the transport
internals, so they never touched the real ``mcp`` SDK. That is exactly why the
obsolete ``Server.list_tools()`` decorator API shipped broken against ``mcp``
2.x without any test catching it.

This test launches the real ``scripts/run_vibrante_mcp.py`` server in a
subprocess and performs a full MCP handshake over stdio::

    initialize  ->  tools/list  ->  tools/call(check_vibrante_config)

It requires the ``mcp`` client SDK (skipped if not installed) and does not
require Houdini (the chosen tool reports bridge status without mutating a scene).
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

pytest.importorskip("mcp")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SERVER = os.path.join(_ROOT, "scripts", "run_vibrante_mcp.py")

_TIMEOUT_SECONDS = 120


@pytest.mark.asyncio
async def test_mcp_stdio_initialize_list_and_call():
    params = StdioServerParameters(
        command=sys.executable,
        args=[_SERVER],
        cwd=_ROOT,
    )

    async def _exercise() -> None:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                # 1. Handshake — this used to raise
                #    AttributeError: 'Server' object has no attribute 'list_tools'.
                init = await session.initialize()
                assert init.server_info.name == "vibrante-node"

                # 2. tools/list — the semantic tool surface must be exposed.
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                assert len(names) >= 12
                assert "initialize_runtime_context" in names
                assert "plan_scene" in names
                # Raw mutation APIs must never be exposed (AGENTS.md §6.5).
                assert "run_code" not in names
                assert "set_parm" not in names

                # 3. tools/call — dispatch a safe, Houdini-independent tool.
                result = await session.call_tool("check_vibrante_config", {})
                assert result.is_error is False
                assert result.content

    await asyncio.wait_for(_exercise(), timeout=_TIMEOUT_SECONDS)
