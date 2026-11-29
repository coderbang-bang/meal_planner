"""State and nested-type contracts (PRD 4.2). Fields are append-only: never rename."""
from __future__ import annotations

from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class AllergyItem(TypedDict):
    raw: str
    category: str
    severity: Literal["severe", "mild"]


class Requirements(TypedDict, total=False):
    household_size: int | None
    planning_days: int
    meals_per_day: int
    budget_amount: float | None
    currency: str
    dietary_preference: list[str]
    allergies: list[AllergyItem]
    excluded_ingredients: list[str]
    max_cooking_minutes: int
    meal_slots: list[str]
    ambiguous_fields: list[str]


class RecipeCandidate(TypedDict):
    recipe_id: str
    score: float
    reasons: list[str]
    minutes: int
    cost_level: int
    tags: list[str]


class Meal(TypedDict):
    day: int
    slot: str
    recipe_id: str
    reason: str


class WeeklyPlan(TypedDict):
    meals: list[Meal]
    version: int


class PlanDiff(TypedDict):
    changed: list[dict]
    total_before: float
    total_after: float


class ShoppingItem(TypedDict):
    ingredient_id: str
    need_qty: float
    unit: str
    packs: int | None
    pack_cost: float | None
    consumption_cost: float | None
    estimated: bool
    note: str


class ShoppingList(TypedDict):
    items: list[ShoppingItem]
    total_pack_cost: float
    total_consumption_cost: float
    estimated_count: int
    unpriced: list[str]


class ValidationReport(TypedDict):
    budget: dict
    time_ok: bool
    constraints_ok: bool
    constraint_violations: list[str]
    allergen_confirmed: list[dict]
    allergen_unconfirmed: list[dict]
    data_freshness: dict


class FailureReason(TypedDict):
    code: Literal["BUDGET_OVER", "PORTION_CUT", "CONSTRAINT_RELAX", "CONSTRAINT_VIOLATION", "ESCALATED"]
    detail: str
    attempt: int


class HumanDecision(TypedDict):
    checkpoint: Literal["HITL-1", "HITL-2", "HITL-3"]
    decision: str
    payload: dict


class TokenBudget(TypedDict):
    used_calls: int
    limit_calls: int
    used_tokens: int
    used_tool_calls: int
    limit_tool_calls: int


class AgentState(TypedDict):
    run_id: str
    user_input: str
    intent: Literal["new_plan", "modify_plan", "query_plan", "out_of_scope"]
    intent_confidence: float
    intent_evidence: str
    requirements: Requirements | None
    retrieved: list[RecipeCandidate]
    plan: WeeklyPlan | None
    diff: PlanDiff | None
    shopping: ShoppingList | None
    validation: ValidationReport | None
    attempts: int
    failure_history: list[FailureReason]
    human_decisions: list[HumanDecision]
    token_budget: TokenBudget
    trace: list[dict]
    status: Literal["running", "await_human", "done", "failed"]


# ---------------------------------------------------------------- LLM output schemas (pydantic)

class AllergyOut(BaseModel):
    raw: str = ""
    category: str
    severity: Literal["severe", "mild"] = "severe"


class ParseOut(BaseModel):
    intent: Literal["new_plan", "modify_plan", "query_plan", "out_of_scope"]
    intent_confidence: float = Field(ge=0, le=1)
    evidence: str = ""
    household_size: int | None = None
    planning_days: int | None = None
    meals_per_day: int | None = None
    budget_amount: float | None = None
    dietary_preference: list[str] = []
    allergies: list[AllergyOut] = []
    allergy_mentioned: bool = False
    excluded_ingredients: list[str] = []
    max_cooking_minutes: int | None = None
    ambiguous_fields: list[str] = []
    # modify / query only
    target_day: int | None = None
    target_slot: str | None = None
    replace_hint: str | None = None


class MealOut(BaseModel):
    day: int
    slot: str
    recipe_id: str
    reason: str = ""


class ComposeOut(BaseModel):
    meals: list[MealOut]


class ExplainOut(BaseModel):
    summary: str


class JudgeOut(BaseModel):
    suspicious: bool
    reason: str = ""
