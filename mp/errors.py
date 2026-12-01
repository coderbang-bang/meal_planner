"""Unified error structure (PRD 4.4): {code, message, retryable, fallback}."""
from __future__ import annotations

from dataclasses import dataclass, asdict

# code -> (retryable, fallback)
ERROR_TABLE: dict[str, tuple[bool, str]] = {
    "TIMEOUT": (True, "local cached prices"),
    "UNAVAILABLE": (True, "cache + mark stale"),
    "NOT_FOUND": (False, "category median estimate, estimated=true"),
    "SCHEMA_INVALID": (True, "drop item and log"),
    "EMPTY_RESULT": (False, "rewrite query once, then report no result"),
    "INDEX_UNAVAILABLE": (True, "metadata-filtered full scan"),
    "UNIT_INCOMPATIBLE": (False, "ask the user to confirm the pack"),
    "ALLERGEN_MAP_MISSING": (False, "ABORT planning, never degrade"),
    "NEEDS_CONFIRMATION": (False, "start a HITL confirmation"),
    "TOOL_LIMIT_EXCEEDED": (False, "degrade and alert"),
    "LLM_BUDGET_EXCEEDED": (False, "template wording / deterministic compose"),
    "GUARDRAIL_BLOCKED": (False, "uniform reply + log"),
}


@dataclass
class ErrorInfo:
    code: str
    message: str
    retryable: bool
    fallback: str

    def as_dict(self) -> dict:
        return asdict(self)


class AgentError(Exception):
    """Raised by tools / budgets / guardrails; carries the unified error structure."""

    def __init__(self, code: str, message: str = "", **extra):
        retryable, fallback = ERROR_TABLE.get(code, (False, ""))
        self.info = ErrorInfo(code, message or code, retryable, fallback)
        self.extra = extra
        super().__init__(f"{code}: {message}")

    @property
    def code(self) -> str:
        return self.info.code


class GuardrailBlocked(AgentError):
    def __init__(self, rule: str, user_message: str):
        super().__init__("GUARDRAIL_BLOCKED", rule)
        self.rule = rule
        self.user_message = user_message
