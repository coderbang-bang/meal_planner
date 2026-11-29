"""Runtime configuration. Everything can be overridden through env vars or constructor args."""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Config:
    data_dir: pathlib.Path = ROOT / "data"
    memory_dir: pathlib.Path = ROOT / "memory"
    trace_dir: pathlib.Path = ROOT / "traces"

    # PRD 6.5 / 7.5 budgets (D4, D5)
    llm_call_limit: int = 10
    tool_limit_per_round: int = 15
    tool_limit_per_run: int = 60

    # PRD 7.x tools
    price_timeout: float = 3.0
    price_url: str | None = None          # None -> start the in-process price service
    price_fault_rate: float = field(default_factory=lambda: _env_float("PRICE_FAULT_RATE", 0.0))
    retrieval_backend: str = field(default_factory=lambda: os.environ.get("RETRIEVAL_BACKEND", "auto"))
    candidate_k: int = 10

    # PRD 6.3
    budget_tolerance: float = 0.05
    max_repeat: int = 2
    max_input_chars: int = 1000
    max_clarify_rounds: int = 3
    max_replans: int = 3

    # LLM
    llm_backend: str = field(default_factory=lambda: os.environ.get("LLM_BACKEND", "auto"))
    gemini_model: str = field(default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    temperature: float = 0.2

    # misc
    write_traces: bool = True
    kill_env: str = "AGENT_KILL"
    use_langgraph: bool = field(default_factory=lambda: os.environ.get("USE_LANGGRAPH", "auto") != "0")

    def ensure_dirs(self) -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.trace_dir.mkdir(parents=True, exist_ok=True)
