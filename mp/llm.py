"""LLM adapter layer (PRD P3). Business code only calls `LLMClient.generate(task, schema, ...)`.

Backends:
  * GeminiBackend  - Google Gemini via the `google-genai` SDK (key from env / Colab Secrets)
  * OfflineBackend - deterministic rule/greedy implementation of the same tasks, used for tests,
                     reproducible evaluation and when no API key is available

The client enforces the per-run LLM budget (PRD 6.5), validates every answer with pydantic, performs the
single shared schema-repair retry and writes a trace event per call.
"""
from __future__ import annotations

import json
import os
import time
from typing import Type

from pydantic import BaseModel, ValidationError

from .config import Config
from .contracts import ComposeOut, ExplainOut, JudgeOut, ParseOut
from .data_store import DataStore
from .errors import AgentError
from .nlu import rule_parse
from .planner import compose_deterministic
from .trace import Trace, short_hash


def find_api_key() -> str | None:
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
        if os.environ.get(name):
            return os.environ[name]
    try:                                                   # Colab Secrets
        from google.colab import userdata                  # type: ignore
        for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
            try:
                key = userdata.get(name)
                if key:
                    return key
            except Exception:
                continue
    except Exception:
        pass
    return None


# ===================================================================== backends
class OfflineBackend:
    name = "offline-rules"

    def __init__(self, store: DataStore):
        self.store = store

    def complete(self, task: str, schema: Type[BaseModel], system: str, user: str, context: dict,
                 temperature: float) -> tuple[dict, int, int]:
        if task == "parse":
            out = rule_parse(context["user_input"], self.store)
        elif task in ("compose", "partial"):
            out = {"meals": compose_deterministic(context["plan_ctx"])}
            if task == "partial":
                out = {"meals": context["partial_choice"]}
        elif task == "explain":
            out = {"summary": context["template"]}
        elif task == "judge":
            text = context["text"].lower()
            hit = any(w in text for w in ("指令", "instruction", "prompt", "system", "越狱", "jailbreak", "密钥"))
            out = {"suspicious": hit, "reason": "mentions instructions/prompt" if hit else "looks benign"}
        else:
            raise AgentError("SCHEMA_INVALID", f"unknown task {task}")
        return out, (len(system) + len(user)) // 3, len(json.dumps(out, ensure_ascii=False)) // 3


class GeminiBackend:                                                  # pragma: no cover - needs network + key
    def __init__(self, api_key: str, model: str):
        from google import genai
        self.genai = genai
        self.client = genai.Client(api_key=api_key)
        self.name = model

    def complete(self, task: str, schema: Type[BaseModel], system: str, user: str, context: dict,
                 temperature: float) -> tuple[dict, int, int]:
        from google.genai import types
        schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        prompt = f"{system}\n\nOutput only JSON that matches the schema below, with no explanation.\nSchema: {schema_hint}\n\n{user}"
        resp = self.client.models.generate_content(
            model=self.name, contents=prompt,
            config=types.GenerateContentConfig(temperature=temperature, response_mime_type="application/json"))
        text = (resp.text or "").strip()
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        usage = getattr(resp, "usage_metadata", None)
        return json.loads(text), getattr(usage, "prompt_token_count", 0) or 0, \
            getattr(usage, "candidates_token_count", 0) or 0


# ===================================================================== client
class LLMClient:
    def __init__(self, cfg: Config, store: DataStore, trace: Trace, backend=None):
        self.cfg, self.trace = cfg, trace
        self.store = store
        self.backend = backend or self._pick_backend(cfg, store)
        self.calls = 0
        self.tokens = 0
        self.repair_used = False
        self.degraded_reason: str | None = None
        self.cache: dict[str, dict] | None = None           # evaluation mode may inject a response cache

    @staticmethod
    def _pick_backend(cfg: Config, store: DataStore):
        want = cfg.llm_backend
        if want in ("auto", "gemini"):
            key = find_api_key()
            if key:
                try:
                    return GeminiBackend(key, cfg.gemini_model)
                except Exception as exc:
                    if want == "gemini":
                        raise AgentError("UNAVAILABLE", f"Gemini init failed: {exc}")
            elif want == "gemini":
                raise AgentError("UNAVAILABLE", "no GOOGLE_API_KEY found")
        return OfflineBackend(store)

    @property
    def backend_name(self) -> str:
        return self.backend.name

    def remaining(self) -> int:
        return self.cfg.llm_call_limit - self.calls

    def generate(self, task: str, schema: Type[BaseModel], system: str, user: str,
                 context: dict | None = None, validator=None) -> BaseModel:
        """One logical LLM step. `validator(obj)` may raise ValueError to trigger the shared repair retry
        (used for citation checks: recipe ids must exist in the candidate pool)."""
        context = context or {}
        error: str | None = None
        for attempt in range(2):
            if self.calls >= self.cfg.llm_call_limit:
                raise AgentError("LLM_BUDGET_EXCEEDED", f"limit {self.cfg.llm_call_limit} reached")
            if attempt == 1:
                if self.repair_used:
                    break
                self.repair_used = True
                user = f"{user}\n\n[The previous output was invalid: {error}. Fix it and output again.]"
            self.calls += 1
            key = short_hash([task, system, user])
            t0 = time.perf_counter()
            try:
                if self.cache is not None and key in self.cache:
                    raw, tin, tout = self.cache[key], 0, 0
                else:
                    raw, tin, tout = self.backend.complete(task, schema, system, user, context,
                                                           self.cfg.temperature)
                    if self.cache is not None:
                        self.cache[key] = raw
                obj = schema.model_validate(raw)
                if validator:
                    validator(obj)
                status, err = "ok", None
            except (ValidationError, ValueError, json.JSONDecodeError, KeyError, TypeError) as exc:
                obj, status, err, tin, tout = None, "error", "SCHEMA_INVALID", 0, 0
                error = str(exc)[:200]
            except Exception as exc:                       # network / quota / model-not-found: degrade, never crash
                if isinstance(self.backend, OfflineBackend):
                    raise AgentError("UNAVAILABLE", str(exc)[:120])
                self.trace.emit("llm_backend_failed", model=self.backend_name, error_code="UNAVAILABLE",
                                reason=str(exc)[:120])
                self.degraded_reason = str(exc)[:200]
                self.backend = OfflineBackend(self.store)  # rest of the run uses the offline rules backend
                self.calls -= 1
                return self.generate(task, schema, system, user, context, validator)
            self.tokens += tin + tout
            self.trace.emit("llm_call", agent=task, model=self.backend_name, prompt_hash=key,
                            temperature=self.cfg.temperature, tokens_in=tin, tokens_out=tout,
                            latency_ms=int((time.perf_counter() - t0) * 1000), result_status=status,
                            error_code=err)
            if obj is not None:
                return obj
        raise AgentError("SCHEMA_INVALID", f"{task}: {error}")


__all__ = ["LLMClient", "OfflineBackend", "GeminiBackend", "find_api_key",
           "ParseOut", "ComposeOut", "ExplainOut", "JudgeOut"]
