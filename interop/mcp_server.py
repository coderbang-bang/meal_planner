"""MCP (Model Context Protocol) stdio server for the meal-planner tool layer.

Only the three methods a host actually needs are implemented:
    initialize -> handshake
    tools/list -> tool schemas
    tools/call -> invoke one read-only tool

Transport is newline-delimited JSON-RPC 2.0 over stdin/stdout (MCP stdio framing).
It is deliberately NOT the LSP Content-Length framing; clients that speak LSP will hang.

Design boundary (PRD 10.4 / 10.2):
    * the four *read-only* tools live here;
    * ``save_preference`` stays inside the orchestrator process, because a write
      path must stay behind HITL confirmation and least privilege;
    * CP2/CP3 guardrails stay in the orchestrator as well - this server is a
      capability provider, not a policy point.

Run standalone for a smoke test:
    python -m interop.mcp_server --selftest
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
if str(PKG_ROOT) not in sys.path:                      # allow `python interop/mcp_server.py`
    sys.path.insert(0, str(PKG_ROOT))

from mp.config import Config                            # noqa: E402
from mp.data_store import DataStore                     # noqa: E402
from mp.errors import AgentError                        # noqa: E402
from mp.tools import PriceClient, RecipeIndex, check_allergen, convert_units   # noqa: E402
from mp.trace import Trace                              # noqa: E402

SERVER_INFO = {"name": "meal-planner-tools", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "search_recipes",
        "description": "Vector/metadata search over the recipe library. Returns candidates with id and score.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 200, "description": "natural-language query"},
                "filters": {
                    "type": "object",
                    "description": "max_minutes / vegetarian / exclude_ids / excluded_ingredient_ids / allergen_rules / prefer_quick / prefer_cheap / max_cost_level",
                },
                "k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_prices",
        "description": "Price quotes for ingredients (pack size + pack price + consumption cost).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "ingredient_id": {"type": "string", "pattern": "^[a-z_]+$"},
                            "need_qty": {"type": "number", "exclusiveMinimum": 0},
                            "unit": {"type": "string"},
                        },
                        "required": ["ingredient_id", "need_qty", "unit"],
                    },
                }
            },
            "required": ["items"],
        },
    },
    {
        "name": "convert_units",
        "description": "Convert quantities between compatible units (mass, volume, count).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "amount": {"type": "number"},
                            "from_unit": {"type": "string"},
                            "to_unit": {"type": "string"},
                            "ingredient_id": {"type": "string"},
                        },
                        "required": ["amount", "from_unit", "to_unit"],
                    },
                }
            },
            "required": ["items"],
        },
    },
    {
        "name": "check_allergen",
        "description": "Scan recipes against user allergens. Returns confirmed/unconfirmed findings with evidence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipes": {"type": "array", "items": {"type": "object"}},
                "allergies": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string"},
                            "severity": {"type": "string", "enum": ["severe", "mild"]},
                            "raw": {"type": "string"},
                        },
                        "required": ["category"],
                    },
                },
            },
            "required": ["recipes"],
        },
    },
]


class Toolbox:
    """The actual tool implementations, sharing one DataStore inside this process."""

    def __init__(self, data_dir: pathlib.Path | None = None):
        self.cfg = Config()
        if data_dir is not None:
            self.cfg.data_dir = pathlib.Path(data_dir)
        self.store = DataStore(self.cfg.data_dir)
        self.store.require_allergen_map()
        self.index = RecipeIndex(self.store, self.cfg.retrieval_backend)
        self.trace = Trace("mcp-server", None, write=False)
        self.prices = PriceClient(self.store, self.cfg, ())
        self.handlers = {
            "search_recipes": self._search,
            "get_prices": self._prices,
            "convert_units": self._convert,
            "check_allergen": self._allergen,
        }

    # ------------------------------------------------------------------ tools
    def _search(self, args: dict) -> list:
        out = self.index.search(args["query"], args.get("filters") or {}, int(args.get("k", 10)))
        if not out:
            raise AgentError("EMPTY_RESULT", "no recipe matched")
        return out

    def _prices(self, args: dict) -> dict:
        return self.prices.get_prices(args["items"])

    def _convert(self, args: dict) -> list:
        return convert_units(self.store, args["items"])

    def _allergen(self, args: dict) -> dict:
        return check_allergen(self.store, args["recipes"], args.get("allergies") or [])

    def call(self, name: str, args: dict):
        handler = self.handlers.get(name)
        if handler is None:
            raise KeyError(f"unknown tool {name!r}")
        return handler(args)

    def close(self) -> None:
        try:
            self.prices.close()
        except Exception:                              # pragma: no cover - shutdown path
            pass


def _ok(req_id, result) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id, code: int, message: str, data=None) -> dict:
    payload = {"code": code, "message": message}
    if data is not None:
        payload["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": payload}


def handle(box: Toolbox, req: dict) -> dict | None:
    """Return a response dict, or None for notifications (no id)."""
    method = req.get("method")
    req_id = req.get("id")

    if "id" not in req:                                # notifications/initialized, cancelled, ...
        return None

    if method == "initialize":
        return _ok(req_id, {"protocolVersion": PROTOCOL_VERSION,
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": SERVER_INFO})
    if method == "ping":
        return _ok(req_id, {})
    if method == "tools/list":
        return _ok(req_id, {"tools": TOOLS})
    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name", "")
        args = params.get("arguments") or {}
        if name == "save_preference":
            return _ok(req_id, {"content": [{"type": "text", "text": json.dumps(
                {"error": {"code": "FORBIDDEN", "message": "save_preference stays in-process (HITL + least privilege)"}},
                ensure_ascii=False)}], "isError": True})
        try:
            result = box.call(name, args)
        except AgentError as exc:
            payload = {"error": {"code": exc.code, "message": str(exc)}}
            return _ok(req_id, {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                                "isError": True})
        except KeyError as exc:
            return _err(req_id, -32602, str(exc))
        except Exception as exc:                       # pragma: no cover - defensive
            payload = {"error": {"code": "SERVER_ERROR", "message": f"{type(exc).__name__}: {exc}"}}
            return _ok(req_id, {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                                "isError": True})
        return _ok(req_id, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False,
                                                                          default=str)}],
                            "isError": False})
    return _err(req_id, -32601, f"method not found: {method}")


def serve(stdin=None, stdout=None) -> None:
    # Windows consoles default to GBK; MCP frames are UTF-8 JSON. Pin both ends.
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    box = Toolbox()
    try:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            resp = handle(box, req)
            if resp is not None:
                stdout.write(json.dumps(resp, ensure_ascii=False, default=str) + "\n")
                stdout.flush()
    finally:
        box.close()


def _selftest() -> int:
    box = Toolbox()
    try:
        hits = box.call("search_recipes", {"query": "quick noodle 20 minutes", "k": 3})
        print(json.dumps({"tools": len(TOOLS), "search_hits": len(hits),
                          "first": hits[0]["recipe_id"] if hits else None,
                          "recipes": len(box.store.recipes)}, ensure_ascii=False))
        return 0
    finally:
        box.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="meal-planner MCP stdio server")
    ap.add_argument("--selftest", action="store_true", help="run one tool call and exit")
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
