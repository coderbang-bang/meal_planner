"""Markdown rendering of plans, shopping lists and validation (PRD 4.2 / 9)."""
from __future__ import annotations

from .data_store import CATEGORY_LABEL, DataStore

SLOT_LABEL = {"breakfast": "Breakfast", "lunch": "Lunch", "dinner": "Dinner"}
DAY_LABEL = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


def day_label(d: int, days: int) -> str:
    return DAY_LABEL[d] if days <= 7 else f"Day {d}"


def render_plan(store: DataStore, plan: dict, days: int) -> str:
    lines = ["| Day | Meal | Dish | Time | Reason |", "|---|---|---|---|---|"]
    for m in plan["meals"]:
        r = store.recipes[m["recipe_id"]]
        lines.append(f"| {day_label(m['day'], days)} | {SLOT_LABEL.get(m['slot'], m['slot'])} | "
                     f"{store.recipe_name(m['recipe_id'])} | {r['minutes']} min | {m['reason'][:40]} |")
    return "\n".join(lines)


def render_shopping(store: DataStore, shopping: dict) -> str:
    lines = ["| Zone | Ingredient | Needed | Buy | Pack cost | Note |", "|---|---|---|---|---|---|"]
    for it in shopping["items"]:
        ing = store.ingredients[it["ingredient_id"]]
        cost = f"S${it['pack_cost']:.2f}" if it["pack_cost"] is not None else "-"
        lines.append(f"| {CATEGORY_LABEL.get(ing['category'], ing['category'])} | {store.ingredient_name(it['ingredient_id'])} "
                     f"| {it['need_qty']:g}{it['unit']} | {it.get('pack_desc', '-')} | {cost} | {it['note']} |")
    return "\n".join(lines)


def render_validation(v: dict, req: dict) -> str:
    b = v["budget"]
    out = [f"- **Basket total (whole packs, the figure the budget is tested on)**: S${b['total_pack_cost']:.2f}"
           f"  **Value actually consumed**: S${b['total_consumption_cost']:.2f}"
           f"  **Packaging waste**: S${b['waste']:.2f}"]
    if b["amount"]:
        out.append(f"- Budget S${b['amount']:.0f}: "
                   + ("PASS - within budget (5% tolerance)" if b["ok"] else f"OVER by S${b['over_by']:.2f}"))
    else:
        out.append("- No budget set: prices shown for reference only")
    out.append(f"- Cooking time limit {req['max_cooking_minutes']} min: {'PASS' if v['time_ok'] else 'FAIL'}  "
               f"Constraints: {'PASS' if v['constraints_ok'] else 'FAIL - ' + ', '.join(v['constraint_violations'][:3])}")
    if req["allergies"]:
        if v["allergen_confirmed"]:
            out.append(f"- Allergens: FAIL - {len(v['allergen_confirmed'])} confirmed allergen hits")
        else:
            out.append("- Allergens: PASS - every ingredient was checked, no confirmed allergen found")
        if v["allergen_unconfirmed"]:
            out.append(f"- Note: {len(v['allergen_unconfirmed'])} more are 'may contain' (processed foods) - "
                       "check the package label")
    fr = v["data_freshness"]
    notes = [f"price data dated {fr['prices_updated_at']} (sample prices, estimates only)"]
    if fr["estimated_count"]:
        notes.append(f"{fr['estimated_count']} item(s) are estimated")
    if fr["stale"]:
        notes.append("price service unavailable - local cache used")
    out.append("- Note: " + "; ".join(notes))
    return "\n".join(out)


def render_diff(store: DataStore, diff: dict, days: int) -> str:
    lines = []
    for c in diff["changed"]:
        lines.append(f"- {day_label(c['day'], days)} {SLOT_LABEL.get(c['slot'], c['slot'])}: "
                     f"{store.recipe_name(c['before'])} -> **{store.recipe_name(c['after'])}**")
    lines.append(f"- Total: S${diff['total_before']:.2f} -> S${diff['total_after']:.2f}")
    return "\n".join(lines)
