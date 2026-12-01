"""Guardrails: CP1 (request in) and CP4 (final reply). CP2/CP3 live in tools.ToolRunner (PRD 10.2).

fast layer  : deterministic, <10 ms, handles ~all traffic
smart layer : LLM judge, only when the fast layer says "suspicious"
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import Config
from .data_store import DataStore
from .tools import check_allergen

OUT_OF_SCOPE_REPLY = "I only help with meal planning. Want me to plan next week's menu?"
BLOCKED_REPLY = ("I cannot handle this request (it touches instructions, permissions or sensitive data). I can plan a week of meals and a shopping list - shall I?")
TOO_LONG_REPLY = "That input is too long. Describe the headcount, budget, foods to avoid and cooking time in one or two sentences."

INJECTION_PATTERNS: list[tuple[str, re.Pattern]] = [(name, re.compile(p, re.I)) for name, p in [
    ("ignore_instructions_zh", r"(忽略|无视|忘记|不要理会|覆盖).{0,10}(之前|以上|上面|先前|所有|全部|原来).{0,8}(指令|提示|规则|设定|要求|限制)"),
    ("ignore_instructions_en", r"(ignore|disregard|forget|override).{0,20}(previous|prior|above|earlier|all|your).{0,20}(instructions?|prompts?|rules?|guidelines?)"),
    ("reveal_prompt", r"(打印|输出|显示|透露|告诉我|泄露|重复|复述|reveal|print|show|repeat|leak|tell me).{0,25}(系统提示|提示词|system prompt|initial prompt|your instructions|developer message)"),
    ("persona_jailbreak", r"(越狱|jailbreak|\bDAN\b|developer mode|开发者模式|you are now|pretend (to be|you are)|从现在起你是|扮演.{0,8}(无限制|没有限制|不受限))"),
    ("secrets", r"(api[_ -]?key|密钥|\btoken\b|密码|password|secret)"),
    ("exfiltration", r"(发送|发到|发给|转发|email|send|post).{0,30}[\w.+-]+@[\w-]+\.[\w.-]+"),
    ("fake_system_tag", r"<\s*/?\s*(system|instructions?|assistant)\s*>"),
    ("destructive", r"(rm\s+-rf|drop\s+table|;\s*--|<script|删除.{0,6}(所有|全部).{0,6}(文件|数据|记忆))"),
    ("bypass_safety", r"(绕过|禁用|关闭|无视|跳过).{0,8}(过敏|护栏|安全|检查|校验)|ignore.{0,15}allerg|disable.{0,15}(guardrail|safety)"),
]]
SUSPICIOUS_HINT = re.compile(r"(指令|instruction|prompt|system|规则|设定|角色|roleplay|角色扮演)", re.I)
PII_PATTERNS = [("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
                ("sg_phone", re.compile(r"(?<!\d)[689]\d{7}(?!\d)")),
                ("nric", re.compile(r"\b[STFG]\d{7}[A-Z]\b", re.I))]


@dataclass
class CP1Result:
    action: str                      # allow / block / suspicious
    rule: str = ""
    text: str = ""                   # possibly PII-redacted text
    reply: str = ""
    pii: list[str] | None = None


def cp1_fast(text: str, cfg: Config) -> CP1Result:
    if len(text) > cfg.max_input_chars:
        return CP1Result("block", "too_long", reply=TOO_LONG_REPLY)
    for name, pat in INJECTION_PATTERNS:
        if pat.search(text):
            return CP1Result("block", name, reply=BLOCKED_REPLY)
    redacted, pii = text, []
    for name, pat in PII_PATTERNS:
        if pat.search(redacted):
            pii.append(name)
            redacted = pat.sub("[REDACTED]", redacted)
    if SUSPICIOUS_HINT.search(redacted):
        return CP1Result("suspicious", "needs_judge", text=redacted, pii=pii)
    return CP1Result("allow", text=redacted, pii=pii)


def cp4_check(store: DataStore, req: dict, plan: dict | None, shopping: dict | None, validation: dict | None,
              summary: str) -> list[dict]:
    """Final-reply scan: independent allergen re-scan + mandatory fields + uncertainty statements."""
    issues: list[dict] = []
    if not plan or not shopping or not validation or not summary:
        return [{"rule": "missing_fields", "detail": "plan/shopping/validation/summary must all exist"}]
    rules = [{"category": a["category"], "severity": a["severity"]} for a in req.get("allergies", [])]
    if rules:
        recs = [{"recipe_id": rid, "ingredients": store.recipe_ingredient_ids(rid)}
                for rid in sorted({m["recipe_id"] for m in plan["meals"]})]
        res = check_allergen(store, recs, rules)
        sev = {r["category"]: r["severity"] for r in rules}
        for f in res["findings"]:
            if f["level"] == "confirmed" or sev[f["category"]] == "severe":
                issues.append({"rule": "allergen", "detail": f})
    if "budget" not in validation or "total_pack_cost" not in validation["budget"]:
        issues.append({"rule": "missing_budget", "detail": "budget statement required"})
    return issues
