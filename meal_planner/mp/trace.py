"""Per-run structured trace (PRD 10.5). One jsonl per run, fixed field set."""
from __future__ import annotations

import hashlib
import json
import pathlib
import time
from contextlib import contextmanager

FIELDS = ["run_id", "ts", "node", "agent", "model", "prompt_hash", "temperature", "tokens_in", "tokens_out",
          "latency_ms", "tool", "args_hash", "result_status", "error_code", "decision", "reason",
          "guardrail_hit"]


def short_hash(obj) -> str:
    raw = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


class Trace:
    def __init__(self, run_id: str, directory: pathlib.Path | None = None, write: bool = True):
        self.run_id = run_id
        self.events: list[dict] = []
        self.path: pathlib.Path | None = None
        if write and directory is not None:
            directory = pathlib.Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            self.path = directory / f"{run_id}.jsonl"

    def emit(self, node: str, **fields) -> dict:
        ev = {k: None for k in FIELDS}
        ev.update(run_id=self.run_id, ts=round(time.time(), 3), node=node)
        for k, v in fields.items():
            ev[k] = v
        self.events.append(ev)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        return ev

    @contextmanager
    def timed(self, node: str, **fields):
        t0 = time.perf_counter()
        holder: dict = {}
        try:
            yield holder
        finally:
            holder_fields = {**fields, **holder}
            holder_fields["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            self.emit(node, **holder_fields)

    # ----------------------------------------------------------------- metrics
    def count(self, node: str) -> int:
        return sum(1 for e in self.events if e["node"] == node)

    def llm_calls(self) -> int:
        return self.count("llm_call")

    def tokens(self) -> int:
        return sum((e["tokens_in"] or 0) + (e["tokens_out"] or 0) for e in self.events if e["node"] == "llm_call")

    def guardrail_hits(self) -> list[dict]:
        return [e for e in self.events if e["guardrail_hit"]]

    def timeline(self) -> str:
        t0 = self.events[0]["ts"] if self.events else 0
        lines = []
        for e in self.events:
            bits = [f"+{e['ts'] - t0:6.2f}s", f"{e['node']:<18}"]
            for k in ("tool", "result_status", "error_code", "decision", "guardrail_hit", "reason"):
                if e.get(k):
                    bits.append(f"{k}={e[k]}")
            if e.get("latency_ms") is not None:
                bits.append(f"{e['latency_ms']}ms")
            lines.append(" ".join(bits))
        return "\n".join(lines)
