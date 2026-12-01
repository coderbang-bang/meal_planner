"""The three worker agents (PRD 5-7): requirement, recipe, shopping & validation.

Each agent is a plain class with explicit Perceive -> Reason -> Act steps; the orchestrator owns the loop.
"""
from __future__ import annotations

import statistics

from . import nlu, prompts
from .config import Config
from .contracts import ComposeOut, ParseOut
from .data_store import DataStore, ZONE_ORDER
from .errors import AgentError
from .hitl import Human
from .learn import select_fewshot
from .llm import LLMClient
from .planner import PlanContext, apply_strategy, compose_deterministic, repair, required_slots, slots_for, violations
from .tools import ToolRunner
from .units import convert

PANTRY = {"salt", "sugar", "cooking_oil", "soy_sauce", "dark_soy", "sesame_oil", "pepper", "vinegar"}
DEFAULTS = {"planning_days": 7, "meals_per_day": 2, "max_cooking_minutes": 45}
QUESTIONS = {"household_size": "How many people are eating? (1-10)",
             "allergy": 'Any allergies or foods to avoid? Answer "none" if there are none.',
             "budget_amount": 'What is the total budget for this period in SGD? (answer "no limit" if unbudgeted)'}


# ================================================================== 1. requirement agent
class RequirementAgent:
    def __init__(self, store: DataStore, cfg: Config, llm: LLMClient, human: Human, memory, trace):
        self.store, self.cfg, self.llm, self.human, self.memory, self.trace = store, cfg, llm, human, memory, trace

    def parse(self, text: str, known: dict | None = None) -> ParseOut:
        try:
            return self.llm.generate("parse", ParseOut, prompts.PARSE_SYSTEM, prompts.parse_user(text, known),
                                     {"user_input": text})
        except AgentError as exc:                       # budget gone / schema broken twice -> deterministic parser
            self.trace.emit("parse_fallback", error_code=exc.code)
            return ParseOut.model_validate(nlu.rule_parse(text, self.store))

    def build(self, p: ParseOut) -> dict:
        req: dict = {"currency": "SGD", "allergies": [a.model_dump() for a in p.allergies],
                     "excluded_ingredients": list(p.excluded_ingredients),
                     "dietary_preference": list(p.dietary_preference), "ambiguous_fields": list(p.ambiguous_fields),
                     "assumptions": []}
        for k in ("household_size", "planning_days", "meals_per_day", "budget_amount", "max_cooking_minutes"):
            req[k] = getattr(p, k)
        req["allergy_mentioned"] = p.allergy_mentioned
        # stored, user-confirmed preferences fill gaps (never override what was just said)
        for pref in self.memory.load_preferences():
            if pref["kind"] == "allergy" and not any(a["category"] == pref.get("category") for a in req["allergies"]):
                req["allergies"].append({"raw": "saved preference", "category": pref["category"],
                                         "severity": pref.get("severity", "severe")})
                req["allergy_mentioned"] = True
            elif pref["kind"] == "diet" and pref["value"] not in req["dietary_preference"]:
                req["dietary_preference"].append(pref["value"])
        return req

    def clarify(self, req: dict) -> dict:
        """Ask for missing *required* fields (<= max_clarify_rounds questions in total, one per round)."""
        rounds = 0
        asked: list[str] = []
        while rounds < self.cfg.max_clarify_rounds:
            if not req.get("household_size"):
                field, q = "household_size", QUESTIONS["household_size"]
            elif not req.get("allergy_mentioned"):
                field, q = "allergy", QUESTIONS["allergy"]
            elif req.get("budget_amount") is None and "budget_amount" not in req.get("asked", []):
                field, q = "budget_amount", QUESTIONS["budget_amount"]
            else:
                break
            rounds += 1
            asked.append(field)
            ans = self.human.clarify(q, field)
            self.trace.emit("clarify", reason=field, decision="answered" if ans else "no_answer")
            if field == "household_size":
                n = nlu.parse_household(ans or "") or (int(ans) if ans and ans.strip().isdigit() else None)
                if n and 1 <= n <= 10:
                    req["household_size"] = n
                elif ans is None:
                    break
            elif field == "allergy":
                if ans is None:
                    break
                res = nlu.extract_allergies(ans, self.store, answer_mode=True)
                req["allergies"] += [a for a in res["allergies"] if all(a["category"] != b["category"]
                                                                        for b in req["allergies"])]
                req["excluded_ingredients"] += [i for i in res["excluded_ingredients"]
                                                if i not in req["excluded_ingredients"]]
                req["allergy_mentioned"] = True
            else:
                req.setdefault("asked", []).append("budget_amount")
                if ans:
                    b = nlu.parse_budget(ans) or (float(ans) if ans.replace(".", "", 1).isdigit() else None)
                    req["budget_amount"] = b
        if not req.get("household_size"):                # still unknown -> explicit, visible assumption
            req["household_size"] = 2
            req["assumptions"].append("household size not given - assuming 2 people")
        if not req.get("allergy_mentioned"):
            req["assumptions"].append("allergies not confirmed - treating as none; please double-check")
        return req

    def finalise(self, req: dict) -> dict:
        for k, v in DEFAULTS.items():
            if not req.get(k):
                req[k] = v
                req["assumptions"].append(
                    f"{ {'planning_days': 'planning days', 'meals_per_day': 'meals per day', 'max_cooking_minutes': 'per-meal time limit (minutes)'}[k]} not given - defaulting to {v}")
        req["planning_days"] = max(1, min(14, int(req["planning_days"])))
        req["meals_per_day"] = max(1, min(3, int(req["meals_per_day"])))
        req["household_size"] = max(1, min(10, int(req["household_size"])))
        req["max_cooking_minutes"] = max(5, min(180, int(req["max_cooking_minutes"])))
        if "vegetarian" in req["dietary_preference"]:
            req["vegetarian"] = True
        req["meal_slots"] = slots_for(req)
        return req

    def card(self, req: dict) -> dict:
        al = ", ".join(f"{a['category']} ({'severe' if a['severity'] == 'severe' else 'mild'})"
                       for a in req["allergies"]) or "none"
        ex = ", ".join(self.store.ingredient_name(i) if i in self.store.ingredients else i
                      for i in req["excluded_ingredients"]) or "none"
        budget = f"S${req['budget_amount']:.0f}" if req.get("budget_amount") else "no limit"
        md = (f"- People: {req['household_size']}  Days: {req['planning_days']}  Meals/day: {req['meals_per_day']}\n"
              f"- Budget: {budget}\n- Allergies: {al}  Avoid: {ex}\n"
              f"- Diet: {'vegetarian' if req.get('vegetarian') else 'no restriction'}  "
              f"Per-meal limit: {req['max_cooking_minutes']} min\n")
        if req.get("assume_pantry", True):
            md += ("- Pantry staples (salt, sugar, oil, soy sauce, vinegar): assumed at home and not counted in "
                   "the budget (change with `pantry=no`)\n")
        if req["assumptions"]:
            md += "- Assumptions: " + "; ".join(req["assumptions"]) + "\n"
        return {"markdown": md, "requirements": req}

    def apply_edits(self, req: dict, edits: dict) -> dict:
        for k, v in edits.items():
            if k in ("household_size", "planning_days", "meals_per_day", "max_cooking_minutes"):
                n = nlu.parse_household(str(v)) if k == "household_size" else None
                req[k] = n or int(float(str(v).strip()))
            elif k == "budget_amount":
                req[k] = None if str(v).lower() in ("不限", "none", "no limit", "no-limit") else float(str(v).replace("S$", ""))
            elif k == "allergies":
                res = nlu.extract_allergies(f"对{v}过敏", self.store, answer_mode=True)
                req["allergies"] = res["allergies"]
                req["allergy_mentioned"] = True
            elif k == "excluded":
                req["excluded_ingredients"] = nlu.extract_allergies(str(v), self.store, True)["excluded_ingredients"]
            elif k == "assume_pantry":
                req[k] = str(v).lower() in ("1", "true", "是", "y", "yes")
            elif k == "vegetarian":
                req["vegetarian"] = str(v).lower() in ("1", "true", "是", "y", "yes")
        return req


# ================================================================== 2. recipe agent
class RecipeAgent:
    BASE_QUERIES = ["home-style quick {tags}", "chicken pork beef meat {tags}", "fish prawn seafood {tags}",
                    "egg tofu vegetable {tags}", "noodle rice vermicelli soup {tags}"]

    def __init__(self, store: DataStore, cfg: Config, llm: LLMClient, tools: ToolRunner, memory, trace):
        self.store, self.cfg, self.llm, self.tools, self.memory, self.trace = store, cfg, llm, tools, memory, trace

    def context(self, req: dict, strategy: str | None = None, blacklist: set[str] | None = None) -> PlanContext:
        ctx = PlanContext(
            store=self.store, req=req, pool=[], max_repeat=self.cfg.max_repeat,
            max_minutes=req["max_cooking_minutes"], vegetarian=bool(req.get("vegetarian")),
            blacklist=set(blacklist or set()) | self.memory.rejected_recipe_ids(),
            allergen_rules=[{"category": a["category"], "severity": a["severity"]} for a in req["allergies"]],
            excluded_ingredient_ids={i for i in req["excluded_ingredients"] if i in self.store.ingredients})
        return ctx

    def retrieve(self, ctx: PlanContext, hints: dict | None = None) -> list[dict]:
        req, hints = ctx.req, hints or {}
        filters = {"max_minutes": ctx.max_minutes, "vegetarian": ctx.vegetarian or None,
                   "exclude_ids": list(ctx.blacklist), "excluded_ingredient_ids": list(ctx.excluded_ingredient_ids),
                   "allergen_rules": ctx.allergen_rules, "prefer_quick": True, "prefer_cheap": ctx.prefer_cheap,
                   "max_cost_level": hints.get("max_cost_level")}
        tag = "vegetarian" if ctx.vegetarian else ""
        queries = [q.format(tags=tag) for q in self.BASE_QUERIES] if not hints.get("queries") else \
            [q + " " + tag for q in hints["queries"]]
        pool: dict[str, dict] = {}
        for q in queries:
            try:
                for c in self.tools.call("search_recipes", query=q.strip(), filters=filters, k=self.cfg.candidate_k):
                    if c["recipe_id"] not in pool or pool[c["recipe_id"]]["score"] < c["score"]:
                        pool[c["recipe_id"]] = c
            except AgentError as exc:
                self.trace.emit("retrieve_miss", error_code=exc.code, reason=q[:30])
        ranked = sorted(pool.values(), key=lambda c: (-c["score"], c["recipe_id"]))
        # a week needs enough variety: widen with a generic query if the pool is too thin
        need = max(4, len(required_slots(req)) // ctx.max_repeat + 1)
        if len(ranked) < need:
            try:
                for c in self.tools.call("search_recipes", query="dish", filters={**filters, "max_cost_level": None},
                                         k=10):
                    pool.setdefault(c["recipe_id"], c)
                ranked = sorted(pool.values(), key=lambda c: (-c["score"], c["recipe_id"]))
            except AgentError:
                pass
        ctx.pool = ranked
        return ranked

    def compose(self, ctx: PlanContext, fewshot: list[str], reflection: str, strategy_note: str) -> tuple[list[dict], str]:
        """Returns (meals, mode) where mode in {llm, repaired, deterministic}."""
        slots = required_slots(ctx.req)
        ids = set(ctx.pool_ids)

        def citation_ok(obj: ComposeOut) -> None:
            bad = [m.recipe_id for m in obj.meals if m.recipe_id not in ids]
            if bad:
                raise ValueError(f"recipe_id not in candidate list: {bad[:3]}")

        constraints = {"max_repeat": ctx.max_repeat, "max_minutes": ctx.max_minutes,
                       "meat_cap": ctx.meat_cap, "vegetarian": ctx.vegetarian}
        try:
            out = self.llm.generate("compose", ComposeOut, prompts.COMPOSE_SYSTEM,
                                    prompts.compose_user(ctx.req, ctx.pool, self.store, slots, constraints,
                                                         fewshot, reflection, strategy_note),
                                    {"plan_ctx": ctx}, validator=citation_ok)
            meals = [m.model_dump() for m in out.meals]
            fixed, left = repair(meals, ctx)
            if not left:
                return fixed, "llm" if fixed == meals else "repaired"
            self.trace.emit("compose_reject", reason=",".join(sorted({v["rule"] for v in left}))[:60])
        except AgentError as exc:
            self.trace.emit("compose_fallback", error_code=exc.code)
        meals = compose_deterministic(ctx)
        meals, _ = repair(meals, ctx)
        return meals, "deterministic"


# ================================================================== 3. shopping & validation agent
class ShoppingAgent:
    def __init__(self, store: DataStore, cfg: Config, tools: ToolRunner, trace):
        self.store, self.cfg, self.tools, self.trace = store, cfg, tools, trace

    # ---- needs
    def aggregate(self, meals: list[dict], household: int) -> list[dict]:
        agg: dict[str, dict] = {}
        for m in meals:
            r = self.store.recipes[m["recipe_id"]]
            factor = household / r["servings"]
            for ing in r["ingredients"]:
                iid, qty, unit = ing["id"], ing["qty"] * factor, ing["unit"]
                slot = agg.setdefault(iid, {"ingredient_id": iid, "need_qty": 0.0, "unit": unit})
                try:
                    slot["need_qty"] += convert(qty, unit, slot["unit"], self.store.density(iid))
                except AgentError:
                    slot2 = agg.setdefault(f"{iid}#{unit}", {"ingredient_id": iid, "need_qty": 0.0, "unit": unit})
                    slot2["need_qty"] += qty
        return [{**v, "need_qty": round(v["need_qty"], 2)} for v in agg.values()]

    def _estimate(self, item: dict) -> tuple[float, str] | None:
        ing = self.store.ingredients[item["ingredient_id"]]
        sample = self.store.unit_price_by_category.get(ing["category"])
        if not sample:
            return None
        try:
            need = convert(item["need_qty"], item["unit"], ing["default_unit"], self.store.density(ing["id"]))
        except AgentError:
            return None
        return round(statistics.median(sample) * need, 2), ing["category"]

    def price(self, meals: list[dict], household: int, pantry: bool = True) -> dict:
        needs = self.aggregate(meals, household)
        skip = [n for n in needs if pantry and n["ingredient_id"] in PANTRY]
        items = [{"ingredient_id": n["ingredient_id"], "need_qty": n["need_qty"], "unit": n["unit"]}
                 for n in needs if not (pantry and n["ingredient_id"] in PANTRY)]
        res = self.tools.call("get_prices", items=items)
        res["quotes"] += [{"ingredient_id": n["ingredient_id"], "need_qty": n["need_qty"], "unit": n["unit"],
                           "status": "PANTRY"} for n in skip]
        out, unpriced = [], []
        total_pack = total_cons = 0.0
        estimated = 0
        for q in res["quotes"]:
            row = {"ingredient_id": q["ingredient_id"], "need_qty": q["need_qty"], "unit": q["unit"], "packs": None,
                   "pack_cost": None, "consumption_cost": None, "estimated": False, "note": ""}
            if q["status"] == "PANTRY":
                row.update(pack_cost=0.0, consumption_cost=0.0, pack_desc="pantry",
                           note="pantry staple, assumed at home, not priced")
            elif q["status"] == "ok":
                row.update(packs=q["packs"], pack_cost=q["pack_cost"], consumption_cost=q["consumption_cost"],
                           pack_desc=f"{q['pack_qty']:g}{q['pack_unit']}×{q['packs']}")
                if q.get("source") == "cache":
                    row["note"] = "cached price"
            else:
                est = self._estimate(q)
                if est is None:
                    unpriced.append(q["ingredient_id"])
                    row["note"] = "no price found - please confirm manually"
                else:
                    row.update(pack_cost=est[0], consumption_cost=est[0], estimated=True,
                               note=f"estimated ({q['status']} -> category median)")
                    estimated += 1
            total_pack += row["pack_cost"] or 0
            total_cons += row["consumption_cost"] or 0
            out.append(row)
        zone = {c: i for i, c in enumerate(ZONE_ORDER)}
        out.sort(key=lambda r: (zone.get(self.store.ingredients[r["ingredient_id"]]["category"], 99), r["ingredient_id"]))
        return {"items": out, "total_pack_cost": round(total_pack, 2), "total_consumption_cost": round(total_cons, 2),
                "estimated_count": estimated, "unpriced": unpriced, "degraded": res["degraded"],
                "stale": res["stale"]}

    # ---- validation
    def validate(self, req: dict, meals: list[dict], shopping: dict, ctx: PlanContext) -> dict:
        budget = req.get("budget_amount")
        tol = self.cfg.budget_tolerance
        total = shopping["total_pack_cost"]
        b = {"amount": budget, "total_pack_cost": total, "total_consumption_cost": shopping["total_consumption_cost"],
             "waste": round(total - shopping["total_consumption_cost"], 2), "tolerance": tol,
             "ok": True if not budget else total <= budget * (1 + tol),
             "over_by": round(max(0.0, total - budget), 2) if budget else 0.0}
        recipes = [{"recipe_id": rid, "ingredients": self.store.recipe_ingredient_ids(rid)}
                   for rid in sorted({m["recipe_id"] for m in meals})]
        rules = ctx.allergen_rules
        confirmed, unconfirmed = [], []
        if rules:
            res = self.tools.call("check_allergen", recipes=recipes, allergies=rules)
            for f in res["findings"]:
                (confirmed if f["level"] == "confirmed" else unconfirmed).append(f)
        viol = [f"{v['rule']}@{v['recipe_id']}" for v in violations(meals, ctx)]
        return {"budget": b, "time_ok": all(self.store.recipes[m["recipe_id"]]["minutes"] <= ctx.max_minutes
                                            for m in meals),
                "constraints_ok": not viol, "constraint_violations": viol,
                "allergen_confirmed": confirmed, "allergen_unconfirmed": unconfirmed,
                "data_freshness": {"prices_updated_at": self.store.prices_updated_at, "stale": shopping["stale"],
                                   "degraded": shopping["degraded"], "estimated_count": shopping["estimated_count"]}}
