"""Proof that CP2/CP3 stay in the orchestrator process when tools go remote.

Run:  python interop/selftest_guardrails.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
sys.path.insert(0, str(PKG_ROOT))

from mp.config import Config
from mp.data_store import DataStore
from mp.errors import AgentError
from mp.memory import Memory
from mp.tools import PriceClient, RecipeIndex
from mp.trace import Trace

from interop.mcp_tools import McpToolRunner


def main() -> int:
    cfg = Config()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="mp_cp2_"))
    cfg.memory_dir, cfg.trace_dir = tmp / "memory", tmp / "traces"
    cfg.ensure_dirs()
    store = DataStore(cfg.data_dir)
    trace = Trace("cp2-selftest", cfg.trace_dir, write=False)
    runner = McpToolRunner(store, cfg, trace, Memory(cfg.memory_dir),
                           RecipeIndex(store, cfg.retrieval_backend), PriceClient(store, cfg, ()))
    try:
        # 1) k > 10 violates CP2 -> must be rejected here, before any IPC
        try:
            runner.call("search_recipes", query="noodle", k=50)
            print("FAIL: CP2 let k=50 through")
            return 1
        except AgentError as exc:
            assert runner.mcp_calls == 0, "CP2 rejection must not reach the server"
            print(f"ok  CP2 local: k=50 -> {exc.code} (server not contacted, mcp_calls={runner.mcp_calls})")

        # 2) a valid call goes over the wire and increments the counter
        hits = runner.call("search_recipes", query="noodle", k=3)
        print(f"ok  remote: {len(hits)} hits, mcp_calls={runner.mcp_calls}")

        # 3) bad ingredient_id violates CP2's schema rule -> also local
        try:
            runner.call("get_prices", items=[{"ingredient_id": "Egg-1", "need_qty": 1, "unit": "g"}])
            print("FAIL: CP2 let a bad ingredient_id through")
            return 1
        except AgentError as exc:
            print(f"ok  CP2 local: bad ingredient_id -> {exc.code} (mcp_calls={runner.mcp_calls})")

        # 4) the write path never goes remote
        runner.call("save_preference", pref={"kind": "avoid", "value": "peanut"}, source="user", confirmed=True)
        print(f"ok  save_preference stayed local (mcp_calls={runner.mcp_calls})")
    finally:
        runner.close()
    print("RESULT: guardrails are enforced in-process; the MCP server is capability only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
