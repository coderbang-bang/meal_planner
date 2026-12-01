"""Turn MCP mode on without editing a single line of ``mp/``.

``mp/orchestrator.py`` builds its tool layer with::

    tools = ToolRunner(self.store, self.cfg, trace, self.memory, self.index, prices)

We swap that class for :class:`interop.mcp_tools.McpToolRunner` at runtime, so
the orchestrator, the agents and the tests keep importing the same names.
The original class is returned so callers can restore it.
"""
from __future__ import annotations


def enable_mcp() -> type:
    """Monkeypatch ``mp.orchestrator.ToolRunner`` to the MCP-backed runner."""
    import mp.orchestrator as orch
    from interop.mcp_tools import McpToolRunner

    original = orch.ToolRunner
    if getattr(orch, "_mcp_enabled", False):
        return original

    def factory(store, cfg, trace, memory, index, prices):
        return McpToolRunner(store, cfg, trace, memory, index, prices)

    factory.__name__ = "McpToolRunner"
    factory.__doc__ = McpToolRunner.__doc__
    orch.ToolRunner = factory          # type: ignore[assignment]
    orch._mcp_enabled = True           # type: ignore[attr-defined]
    return original


def disable_mcp(original: type | None = None) -> None:
    import mp.orchestrator as orch

    if original is not None:
        orch.ToolRunner = original     # type: ignore[assignment]
    orch._mcp_enabled = False          # type: ignore[attr-defined]


def tools_backend() -> str:
    """Read the env switch the demo scripts use: local (default) | mcp."""
    import os

    return os.environ.get("MP_TOOLS", "local").strip().lower()
