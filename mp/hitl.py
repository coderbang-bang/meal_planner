"""Human-in-the-loop interfaces (PRD 10.3).

HITL-1 confirm_constraints  - after parsing
HITL-2 approve_plan         - before the final answer
HITL-3 confirm_relax        - before relaxing time / repetition constraints
plus: clarify (one question at a time) and confirm_save_preference (memory writes need consent).
"""
from __future__ import annotations

from typing import Callable


class Human:
    def clarify(self, question: str, field: str) -> str | None: ...
    def confirm_constraints(self, card: dict) -> dict: ...                  # {"decision": approve|edit, "edits": {}}
    def approve_plan(self, summary: str) -> dict: ...                       # {"decision": approve|reject, "note": ""}
    def confirm_relax(self, question: str) -> bool: ...
    def confirm_save_preference(self, description: str) -> bool: ...


class AutoHuman(Human):
    """Non-interactive: answers questions from a script dict, approves everything unless configured otherwise."""

    def __init__(self, answers: dict | None = None, approve_plan: bool = True, approve_relax: bool = True,
                 save_preferences: bool = False, edits: dict | None = None):
        self.answers = dict(answers or {})
        self.plan_ok, self.relax_ok, self.save_ok = approve_plan, approve_relax, save_preferences
        self.edits = edits
        self.log: list[tuple[str, object]] = []

    def clarify(self, question, field):
        ans = self.answers.get(field)
        self.log.append(("clarify:" + field, ans))
        return ans

    def confirm_constraints(self, card):
        self.log.append(("hitl1", card))
        if self.edits:
            edits, self.edits = self.edits, None
            return {"decision": "edit", "edits": edits}
        return {"decision": "approve", "edits": {}}

    def approve_plan(self, summary):
        self.log.append(("hitl2", self.plan_ok))
        return {"decision": "approve" if self.plan_ok else "reject", "note": "" if self.plan_ok else "not satisfied"}

    def confirm_relax(self, question):
        self.log.append(("hitl3", self.relax_ok))
        return self.relax_ok

    def confirm_save_preference(self, description):
        self.log.append(("save_pref", self.save_ok))
        return self.save_ok


class CLIHuman(Human):                                              # pragma: no cover - interactive
    def __init__(self, ask: Callable[[str], str] = input, say: Callable[[str], None] = print):
        self.ask, self.say = ask, say

    def clarify(self, question, field):
        return self.ask(f"\n❓ {question}\n> ").strip() or None

    def confirm_constraints(self, card):
        self.say("\n### Please confirm the requirements (HITL-1)\n" + card["markdown"])
        ans = self.ask("Press Enter if this is right; to change something type e.g. "
                       "`people=3 budget=50 allergy=peanut,prawn time=20 days=5`:\n> ").strip()
        if not ans:
            return {"decision": "approve", "edits": {}}
        mapping = {"people": "household_size", "budget": "budget_amount", "allergy": "allergies",
                   "time": "max_cooking_minutes", "days": "planning_days", "meals": "meals_per_day",
                   "avoid": "excluded", "vegetarian": "vegetarian", "pantry": "assume_pantry",
                   "人数": "household_size", "预算": "budget_amount", "过敏": "allergies", "时间": "max_cooking_minutes",
                   "天数": "planning_days", "餐次": "meals_per_day", "忌口": "excluded", "素食": "vegetarian",
                   "常备": "assume_pantry"}
        edits = {}
        for tok in ans.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                if k in mapping:
                    edits[mapping[k]] = v
        return {"decision": "edit", "edits": edits}

    def approve_plan(self, summary):
        ans = self.ask("\nIs the plan OK? (Enter = approve / n = not satisfied)\n> ").strip().lower()
        return {"decision": "reject" if ans.startswith("n") else "approve", "note": ans}

    def confirm_relax(self, question):
        return self.ask(f"\n⚠️ {question} (y/N)\n> ").strip().lower().startswith("y")

    def confirm_save_preference(self, description):
        return self.ask(f"\nSave \"{description}\" as a long-term preference? (y/N)\n> ").strip().lower().startswith("y")
