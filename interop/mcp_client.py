"""MCP stdio client: spawn the server, speak newline-delimited JSON-RPC 2.0.

Only what the orchestrator needs: initialize / tools/list / tools/call.
A reader thread keeps `call_tool` from blocking forever when the server dies.
"""
from __future__ import annotations

import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
PKG_ROOT = HERE.parent
SERVER = HERE / "mcp_server.py"


class McpError(RuntimeError):
    """Transport-level failure (server died, timeout, bad frame)."""


class McpToolError(RuntimeError):
    """A tool returned isError=true; carries the orchestrator's error code."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class McpClient:
    def __init__(self, python: str | None = None, server: pathlib.Path | None = None,
                 cwd: pathlib.Path | None = None, timeout: float = 60.0, stderr_limit: int = 8000):
        self.python = python or sys.executable
        self.server = pathlib.Path(server or SERVER)
        self.cwd = cwd or PKG_ROOT
        self.timeout = timeout
        self.stderr_limit = stderr_limit
        self.proc: subprocess.Popen | None = None
        self._inbox: queue.Queue = queue.Queue()
        self._next_id = 0
        self._lock = threading.Lock()
        self.stderr_text = ""
        self.server_info: dict = {}
        self.tools: list[dict] = []
        self._reader: threading.Thread | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "McpClient":
        if self.proc and self.proc.poll() is None:
            return self
        env = dict(os.environ)
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")   # Windows console defaults to GBK
        self.proc = subprocess.Popen(
            [self.python, str(self.server)],
            cwd=str(self.cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            bufsize=1, env=env,
        )
        self._reader = threading.Thread(target=self._pump, name="mcp-reader", daemon=True)
        self._reader.start()
        self.server_info = self.initialize()
        self.tools = self.list_tools()
        return self

    def close(self) -> None:
        proc = self.proc
        if not proc:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:      # pragma: no cover
                    proc.kill()
        finally:
            self.proc = None

    def __enter__(self) -> "McpClient":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ plumbing
    def _pump(self) -> None:
        """Read stdout lines into a queue; buffering stderr separately."""
        proc = self.proc
        assert proc is not None
        for line in proc.stdout:                        # type: ignore[union-attr]
            line = line.strip()
            if line:
                self._inbox.put(line)
        if proc.stderr:                                 # keep the tail for error messages
            try:
                self.stderr_text = (proc.stderr.read() or "")[-self.stderr_limit:]
            except Exception:                           # pragma: no cover
                pass

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        if not self.proc or self.proc.poll() is not None:
            raise McpError(f"server not running (stderr tail: {self.stderr_text[-300:] or 'n/a'})")
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                payload["params"] = params
            try:
                self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")  # type: ignore[union-attr]
                self.proc.stdin.flush()                                                     # type: ignore[union-attr]
            except (BrokenPipeError, ValueError) as exc:
                raise McpError(f"write failed: {exc}") from exc
            deadline = time.time() + self.timeout
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise McpError(f"timeout waiting for {method}")
                try:
                    raw = self._inbox.get(timeout=remaining)
                except queue.Empty:
                    raise McpError(f"timeout waiting for {method}") from None
                msg = json.loads(raw)
                if msg.get("id") != req_id:             # out-of-order / stray notification
                    continue
                if "error" in msg:
                    err = msg["error"]
                    raise McpError(f"{method} failed: {err.get('code')} {err.get('message')}")
                return msg.get("result") or {}

    # ------------------------------------------------------------------ protocol
    def initialize(self) -> dict:
        res = self._rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "meal-planner-orchestrator", "version": "0.1.0"},
        })
        self._notify("notifications/initialized")
        return res.get("serverInfo", {})

    def _notify(self, method: str) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()                                                          # type: ignore[union-attr]

    def list_tools(self) -> list[dict]:
        return self._rpc("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict):
        res = self._rpc("tools/call", {"name": name, "arguments": arguments})
        text = ""
        for part in res.get("content") or []:
            if part.get("type") == "text":
                text += part.get("text", "")
        if res.get("isError"):
            try:
                payload = json.loads(text).get("error", {})
            except json.JSONDecodeError:
                payload = {"code": "MCP_ERROR", "message": text[:200]}
            raise McpToolError(payload.get("code", "MCP_ERROR"), payload.get("message", text[:200]))
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise McpError(f"tool {name} returned non-JSON payload") from exc
