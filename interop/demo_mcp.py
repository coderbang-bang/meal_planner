"""MCP demo / smoke test for the meal-planner tool layer.

    python -m interop.demo_mcp --list                       # tools/list
    python -m interop.demo_mcp --call search_recipes -q "quick noodle" -k 3
    python -m interop.demo_mcp --run-s1                     # full S1 through the MCP tools
    python -m interop.demo_mcp --parity                     # local vs mcp, side by side

Goal of the demo: nothing in ``mp/`` is edited; ``--run-s1`` turns MCP on by
swapping one class at runtime (see interop/patch_runtime.py).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from interop.mcp_client import McpClient                 # noqa: E402

S1 = "Two people, one week, budget S$60, no peanut, 30 minutes per meal at most."
S2 = "Two people, one week, budget S$35, no peanut, 30 minutes per meal at most."


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_list() -> int:
    with McpClient() as client:
        print(f"serverInfo: {client.server_info}")
        for t in client.tools:
            props = ", ".join((t.get("inputSchema") or {}).get("properties", {}).keys())
            print(f"  - {t['name']:<16} args: {props}")
        print(f"total tools: {len(client.tools)}")
    return 0


def cmd_call(name: str, query: str, k: int) -> int:
    with McpClient() as client:
        if name == "check_allergen":
            res = client.call_tool(name, {"recipes": [], "allergies": [{"category": "peanut", "severity": "severe"}]})
        elif name == "convert_units":
            res = client.call_tool(name, {"items": [{"amount": 500, "from_unit": "g", "to_unit": "kg"}]})
        elif name == "get_prices":
            res = client.call_tool(name, {"items": [{"ingredient_id": "egg", "need_qty": 6, "unit": "pcs"}]})
        else:
            res = client.call_tool(name, {"query": query, "k": k})
        _print(res if not isinstance(res, list) else res[:3])
    return 0


def _new_session(cfg) -> "object":
    from mp.hitl import AutoHuman
    from mp.orchestrator import Session

    human = AutoHuman(answers={"household_size": "2", "allergy": "none", "budget_amount": "60"})
    return Session(cfg, human)


def _run(text: str, use_mcp: bool) -> dict:
    from mp.config import Config

    cfg = Config()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="mp_mcp_"))
    cfg.memory_dir, cfg.trace_dir = tmp / "memory", tmp / "traces"
    cfg.ensure_dirs()

    original = None
    if use_mcp:
        from interop.patch_runtime import enable_mcp

        original = enable_mcp()
    try:
        sess = _new_session(cfg)
        res = sess.run(text)
        models = [e.get("model") for e in getattr(sess.last_trace, "events", []) if e.get("model")]
        mcp_events = [e for e in getattr(sess.last_trace, "events", []) if e.get("reason") == "mcp"]
        return {
            "status": res.status,
            "meals": len(res.plan["meals"]) if res.plan else 0,
            "total_pack": round((res.shopping or {}).get("total_pack_cost", 0), 2),
            "total_use": round((res.shopping or {}).get("total_consumption_cost", 0), 2),
            "items": len((res.shopping or {}).get("items", [])),
            "llm": res.llm_calls,
            "tools": res.tool_calls,
            "mcp_tool_events": len(mcp_events),
            "models": models[:1],
        }
    finally:
        if use_mcp and original is not None:
            from interop.patch_runtime import disable_mcp

            disable_mcp(original)


def cmd_run_s1() -> int:
    out = _run(S1, use_mcp=True)
    _print(out)
    ok = out["status"] == "done" and out["meals"] == 14 and out["mcp_tool_events"] > 0
    print("RESULT:", "ok - S1 completed with tools served over MCP" if ok else "FAILED")
    return 0 if ok else 1


def cmd_parity() -> int:
    local = _run(S1, use_mcp=False)
    mcp = _run(S1, use_mcp=True)
    print("local:", json.dumps(local, ensure_ascii=False))
    print("mcp  :", json.dumps(mcp, ensure_ascii=False))
    same = all(local[k] == mcp[k] for k in ("status", "meals", "total_pack", "total_use", "items", "llm", "tools"))
    print("RESULT:", "parity ok - identical outcome, only the transport changed" if same else "MISMATCH")
    return 0 if same else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="meal-planner MCP demo")
    ap.add_argument("--list", action="store_true", help="call tools/list on the MCP server")
    ap.add_argument("--call", metavar="TOOL", help="call one tool (search_recipes|get_prices|convert_units|check_allergen)")
    ap.add_argument("-q", "--query", default="quick noodle 20 minutes")
    ap.add_argument("-k", type=int, default=3)
    ap.add_argument("--run-s1", action="store_true", help="run scenario S1 with MCP-backed tools")
    ap.add_argument("--parity", action="store_true", help="compare local tools vs MCP tools on S1")
    args = ap.parse_args(argv)

    if args.list:
        return cmd_list()
    if args.call:
        return cmd_call(args.call, args.query, args.k)
    if args.run_s1:
        return cmd_run_s1()
    if args.parity:
        return cmd_parity()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
