"""McpToolRunner: the orchestrator's tool layer, but the four read-only tools
are executed by an external MCP server process.

This is a drop-in replacement for ``mp.tools.ToolRunner``: same constructor
signature, same ``call(name, **kwargs)`` contract, same trace events.

The deliberate design point (say it in the video):

    CP2 (before the call) and CP3 (after the call) stay in this process.
    Only the capability itself is remote. A compromised / swapped tool server
    can therefore never bypass the whitelist, the call budget, the price
    anomaly check or the allergen coverage check.

``save_preference`` is never delegated - it is a write behind HITL, and PRD
10.4 keeps write paths inside the orchestrator.
"""
from __future__ import annotations

import time

from mp.errors import AgentError
from mp.tools import ToolRunner
from mp.trace import short_hash

from interop.mcp_client import McpClient, McpError, McpToolError

REMOTE_TOOLS = ("search_recipes", "get_prices", "convert_units", "check_allergen")


class McpToolRunner(ToolRunner):
    def __init__(self, store, cfg, trace, memory, index, prices, client: McpClient | None = None):
        super().__init__(store, cfg, trace, memory, index, prices)
        self.client = client or McpClient()
        self.mcp_calls = 0
        self.client.start()

    # ------------------------------------------------------------------ API
    def close(self) -> None:
        try:
            self.client.close()
        finally:
            try:
                self.prices.close()
            except Exception:                          # pragma: no cover
                pass

    def call(self, name: str, **kw):
        t0 = time.perf_counter()
        status, code = "ok", None
        try:
            self._cp2(name, kw)                        # CP2: local, never delegated
            self.round_calls += 1
            self.run_calls += 1

            if name in REMOTE_TOOLS:
                out = self._remote(name, kw)
                if name == "get_prices":
                    out = self._cp3_prices(out)        # CP3: local
                    if out["degraded"]:
                        status, code = "degraded", out["error_code"]
            else:                                      # save_preference: write path stays local
                out = self.memory.save_preference(kw["pref"], kw.get("source", "user"),
                                                  confirmed=bool(kw.get("confirmed")))
            return out
        except AgentError as exc:
            status, code = "error", exc.code
            raise
        finally:
            self.trace.emit("tool_call", tool=name,
                            args_hash=short_hash({k: v for k, v in kw.items() if k != "pref"}),
                            result_status=status, error_code=code,
                            reason="mcp" if name in REMOTE_TOOLS else "local",
                            latency_ms=int((time.perf_counter() - t0) * 1000))

    # ------------------------------------------------------------------ internals
    def _remote(self, name: str, kw: dict):
        try:
            out = self.client.call_tool(name, kw)
        except McpToolError as exc:
            raise AgentError(exc.code, exc.message) from exc
        except McpError as exc:
            raise AgentError("UNAVAILABLE", f"mcp transport: {exc}") from exc
        self.mcp_calls += 1

        if name == "search_recipes" and not out:
            raise AgentError("EMPTY_RESULT", "no recipe matched")
        if name == "check_allergen":                   # CP3: coverage, not emptiness
            expected = sum(len(r["ingredients"]) for r in kw["recipes"])
            if out.get("checked") != expected:
                raise AgentError("SCHEMA_INVALID", f"allergen check covered {out.get('checked')}/{expected}")
        return out
