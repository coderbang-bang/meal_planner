"""Deterministic planning core (PRD 6.2-6.4).

The LLM only *proposes* a composition; everything here is the "adjudicator":
 * `violations` checks every assertable constraint of PRD 6.3,
 * `repair` fixes violating meals deterministically,
 * `compose_deterministic` is both the offline-LLM implementation and the fallback when the LLM budget
   is exhausted or its proposal is rejected (hallucinated ids etc.).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .data_store import DataStore

QUICK_MINUTES = 20
SLOT_SETS = {1: ["dinner"], 2: ["lunch", "dinner"], 3: ["breakfast", "lunch", "dinner"]}


def slots_for(req: dict) -> list[str]:
    if req.get("meal_slots"):
        return list(req["meal_slots"])
    return SLOT_SETS.get(int(req.get("meals_per_day") or 2), ["lunch", "dinner"])


def required_slots(req: dict) -> list[tuple[int, str]]:
    return [(d, s) for d in range(1, int(req.get("planning_days") or 7) + 1) for s in slots_for(req)]


@dataclass
class PlanContext:
    store: DataStore
    req: dict
    pool: list[dict]                       # RecipeCandidate dicts, ordered by retrieval score
    max_repeat: int = 2
    max_minutes: int = 45
    meat_cap: int | None = None            # strategy 2: upper bound of meat/seafood meals
    prefer_cheap: bool = False
    blacklist: set[str] = field(default_factory=set)
    allergen_rules: list[dict] = field(default_factory=list)
    excluded_ingredient_ids: set[str] = field(default_factory=set)
    vegetarian: bool = False

    @property
    def pool_ids(self) -> list[str]:
        return [c["recipe_id"] for c in self.pool]


def is_meat_meal(store: DataStore, rid: str) -> bool:
    return any(store.ingredients[i["id"]]["category"] in ("meat", "seafood")
               for i in store.recipes[rid]["ingredients"])


def recipe_problems(ctx: PlanContext, rid: str) -> list[str]:
    """Static (per-recipe) rule violations."""
    s = ctx.store
    if rid not in s.recipes:
        return ["unknown_recipe"]
    r, out = s.recipes[rid], []
    if r["minutes"] > ctx.max_minutes:
        out.append("time")
    if ctx.vegetarian and "vegetarian" not in r["tags"]:
        out.append("vegetarian")
    if rid in ctx.blacklist:
        out.append("blacklisted")
    if {i["id"] for i in r["ingredients"]} & ctx.excluded_ingredient_ids:
        out.append("excluded_ingredient")
    for rule in ctx.allergen_rules:
        lvl = r["allergen_levels"].get(rule["category"])
        if lvl == "confirmed" or (lvl == "unconfirmed" and rule["severity"] == "severe"):
            out.append(f"allergen:{rule['category']}")
    return out


def violations(meals: list[dict], ctx: PlanContext) -> list[dict]:
    """Return [{idx, rule, recipe_id}] ; idx=None for plan-level problems."""
    out: list[dict] = []
    req_slots = required_slots(ctx.req)
    have = [(m["day"], m["slot"]) for m in meals]
    if sorted(have) != sorted(req_slots):
        out.append({"idx": None, "rule": "slot_coverage", "recipe_id": None})
    counts: dict[str, int] = {}
    for idx, m in enumerate(meals):
        rid = m["recipe_id"]
        for rule in recipe_problems(ctx, rid):
            out.append({"idx": idx, "rule": rule, "recipe_id": rid})
        counts[rid] = counts.get(rid, 0) + 1
        if counts[rid] > ctx.max_repeat:
            out.append({"idx": idx, "rule": "repeat", "recipe_id": rid})
    ordered = sorted(range(len(meals)), key=lambda i: (meals[i]["day"], slots_for(ctx.req).index(meals[i]["slot"])
                                                       if meals[i]["slot"] in slots_for(ctx.req) else 9))
    for a, b in zip(ordered, ordered[1:]):
        if meals[a]["recipe_id"] == meals[b]["recipe_id"]:
            out.append({"idx": b, "rule": "consecutive", "recipe_id": meals[b]["recipe_id"]})
    if ctx.max_minutes > QUICK_MINUTES:
        by_day: dict[int, list[int]] = {}
        for idx, m in enumerate(meals):
            by_day.setdefault(m["day"], []).append(idx)
        for day, idxs in by_day.items():
            if not any(ctx.store.recipes.get(meals[i]["recipe_id"], {"minutes": 999})["minutes"] <= QUICK_MINUTES
                       for i in idxs):
                out.append({"idx": idxs[-1], "rule": "no_quick_meal", "recipe_id": meals[idxs[-1]]["recipe_id"]})
    if ctx.meat_cap is not None:
        meat_idx = [i for i, m in enumerate(meals) if m["recipe_id"] in ctx.store.recipes
                    and is_meat_meal(ctx.store, m["recipe_id"])]
        for i in meat_idx[ctx.meat_cap:]:
            out.append({"idx": i, "rule": "meat_cap", "recipe_id": meals[i]["recipe_id"]})
    return out


# ---------------------------------------------------------------- deterministic composition
def _rank(ctx: PlanContext) -> list[dict]:
    pool = [c for c in ctx.pool if not recipe_problems(ctx, c["recipe_id"])]
    if ctx.prefer_cheap:
        return sorted(pool, key=lambda c: (c["cost_level"], -c["score"], c["recipe_id"]))
    return sorted(pool, key=lambda c: (-c["score"], c["recipe_id"]))


def compose_deterministic(ctx: PlanContext) -> list[dict]:
    """Greedy, variety-first composition honouring every PRD 6.3 rule where the pool allows it."""
    ranked = _rank(ctx)
    slots = required_slots(ctx.req)
    meals: list[dict] = []
    used: dict[str, int] = {}
    meat_used = 0
    day_has_quick: dict[int, bool] = {}
    bought: set[str] = set()                    # ingredients whose pack is already paid for
    per_day = len(slots_for(ctx.req))
    last = None
    for day, slot in slots:
        pos = sum(1 for m in meals if m["day"] == day)
        need_quick = (ctx.max_minutes > QUICK_MINUTES and not day_has_quick.get(day, False)
                      and pos == per_day - 1)
        best = None
        for rank_idx, c in enumerate(ranked):
            rid = c["recipe_id"]
            if used.get(rid, 0) >= ctx.max_repeat or rid == last:
                continue
            if need_quick and c["minutes"] > QUICK_MINUTES:
                continue
            if ctx.meat_cap is not None and is_meat_meal(ctx.store, rid) and meat_used >= ctx.meat_cap:
                continue
            if ctx.prefer_cheap:                # pack-aware: only the *new* packs cost money
                marginal = sum(ctx.store.prices.get(i["id"], {"price": 2.0})["price"]
                               for i in ctx.store.recipes[rid]["ingredients"] if i["id"] not in bought)
                key = (used.get(rid, 0), round(marginal, 2), rank_idx)
            else:
                key = (used.get(rid, 0), rank_idx)
            if best is None or key < best[0]:
                best = (key, c)
        if best is None:                       # relax step by step: first drop the quick requirement, then repeats
            for c in ranked:
                if c["recipe_id"] != last and used.get(c["recipe_id"], 0) < ctx.max_repeat:
                    best = ((0, 0), c)
                    break
        if best is None and ranked:
            best = ((0, 0), min(ranked, key=lambda c: used.get(c["recipe_id"], 0)))
        if best is None:
            break
        c = best[1]
        rid = c["recipe_id"]
        used[rid] = used.get(rid, 0) + 1
        bought |= {i["id"] for i in ctx.store.recipes[rid]["ingredients"]}
        meat_used += 1 if is_meat_meal(ctx.store, rid) else 0
        if c["minutes"] <= QUICK_MINUTES:
            day_has_quick[day] = True
        reason = "; ".join(c["reasons"][:3]) or "highest combined score in the candidate pool"
        meals.append({"day": day, "slot": slot, "recipe_id": rid, "reason": f"pick: {reason}"})
        last = rid
    return meals


def repair(meals: list[dict], ctx: PlanContext, rounds: int = 2) -> tuple[list[dict], list[dict]]:
    """Replace violating meals with the best satisfying candidate. Returns (meals, remaining_violations)."""
    meals = [dict(m) for m in meals]
    for _ in range(rounds):
        vs = [v for v in violations(meals, ctx) if v["idx"] is not None]
        if not vs:
            break
        for v in sorted(vs, key=lambda x: x["idx"]):
            idx = v["idx"]
            counts: dict[str, int] = {}
            for j, m in enumerate(meals):
                if j != idx:
                    counts[m["recipe_id"]] = counts.get(m["recipe_id"], 0) + 1
            prev_r = meals[idx - 1]["recipe_id"] if idx > 0 else None
            next_r = meals[idx + 1]["recipe_id"] if idx + 1 < len(meals) else None
            need_quick = v["rule"] == "no_quick_meal"
            for c in _rank(ctx):
                rid = c["recipe_id"]
                if counts.get(rid, 0) >= ctx.max_repeat or rid in (prev_r, next_r):
                    continue
                if need_quick and c["minutes"] > QUICK_MINUTES:
                    continue
                if v["rule"] == "meat_cap" and is_meat_meal(ctx.store, rid):
                    continue
                meals[idx] = {**meals[idx], "recipe_id": rid,
                              "reason": f"auto-repair ({v['rule']}): switched to {c['reasons'][-1]}"}
                break
    return meals, violations(meals, ctx)


# ---------------------------------------------------------------- strategies (PRD 6.4)
STRATEGIES = {
    1: "low_price_swap",     # BUDGET_OVER
    2: "portion_cut",        # PORTION_CUT
    3: "constraint_relax",   # CONSTRAINT_RELAX (needs HITL-3)
}
FAILURE_CODE = {1: "BUDGET_OVER", 2: "PORTION_CUT", 3: "CONSTRAINT_RELAX"}


def apply_strategy(ctx: PlanContext, strategy: str, n_meals: int) -> dict:
    """Mutate the planning context for the given strategy; returns retrieval hints for the recipe agent."""
    hints = {"max_cost_level": None, "queries": []}
    if strategy in ("low_price_swap", "portion_cut", "constraint_relax"):
        ctx.prefer_cheap = True
        hints["max_cost_level"] = 2
        hints["queries"] = ["egg tofu vegetable", "noodle rice"]
    if strategy in ("portion_cut", "constraint_relax"):
        ctx.meat_cap = max(1, round(n_meals * 0.25))
        hints["max_cost_level"] = 1
    if strategy == "constraint_relax":
        ctx.max_minutes += 5
        ctx.max_repeat += 1
    return hints
