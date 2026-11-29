"""Markdown rendering of plans, shopping lists and validation (PRD 4.2 / 9)."""
from __future__ import annotations

from .data_store import CATEGORY_ZH, DataStore, ZONE_ORDER

SLOT_ZH = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}
DAY_ZH = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def day_label(d: int, days: int) -> str:
    return DAY_ZH[d] if days <= 7 else f"第{d}天"


def render_plan(store: DataStore, plan: dict, days: int) -> str:
    lines = ["| 日 | 餐次 | 菜品 | 时间 | 理由 |", "|---|---|---|---|---|"]
    for m in plan["meals"]:
        r = store.recipes[m["recipe_id"]]
        lines.append(f"| {day_label(m['day'], days)} | {SLOT_ZH.get(m['slot'], m['slot'])} | {r['name_zh']} "
                     f"| {r['minutes']}分钟 | {m['reason'][:40]} |")
    return "\n".join(lines)


def render_shopping(store: DataStore, shopping: dict) -> str:
    lines = ["| 区域 | 食材 | 需要量 | 购买 | 包装费用 | 备注 |", "|---|---|---|---|---|---|"]
    for it in shopping["items"]:
        ing = store.ingredients[it["ingredient_id"]]
        cost = f"S${it['pack_cost']:.2f}" if it["pack_cost"] is not None else "—"
        lines.append(f"| {CATEGORY_ZH.get(ing['category'], ing['category'])} | {ing['name_zh']} "
                     f"| {it['need_qty']:g}{it['unit']} | {it.get('pack_desc', '—')} | {cost} | {it['note']} |")
    return "\n".join(lines)


def render_validation(v: dict, req: dict) -> str:
    b = v["budget"]
    out = [f"- **采购总价（按整包，预算判定口径）**：S${b['total_pack_cost']:.2f}"
           f"　**实际消耗价值**：S${b['total_consumption_cost']:.2f}　**包装浪费**：S${b['waste']:.2f}"]
    if b["amount"]:
        out.append(f"- 预算 S${b['amount']:.0f}：" + ("✅ 在预算内（含 5% 容差）" if b["ok"] else f"❌ 超出 S${b['over_by']:.2f}"))
    else:
        out.append("- 未设预算：仅展示价格")
    out.append(f"- 烹饪时间上限 {req['max_cooking_minutes']} 分钟：{'✅' if v['time_ok'] else '❌'}　约束校验："
               f"{'✅' if v['constraints_ok'] else '❌ ' + ', '.join(v['constraint_violations'][:3])}")
    if req["allergies"]:
        if v["allergen_confirmed"]:
            out.append(f"- ❌ 过敏原：发现 {len(v['allergen_confirmed'])} 处确认含过敏原")
        else:
            out.append("- ✅ 过敏原：已逐一检查全部食材，未发现确认含过敏原的食材")
        if v["allergen_unconfirmed"]:
            out.append(f"- ⚠️ 另有 {len(v['allergen_unconfirmed'])} 处“可能含有”（如加工品），请核对包装标签")
    fr = v["data_freshness"]
    notes = [f"价格数据日期 {fr['prices_updated_at']}（样本价，仅供估算）"]
    if fr["estimated_count"]:
        notes.append(f"{fr['estimated_count']} 项为估算价")
    if fr["stale"]:
        notes.append("价格服务不可用，使用本地缓存")
    out.append("- ⚠️ " + "；".join(notes))
    return "\n".join(out)


def render_diff(store: DataStore, diff: dict, days: int) -> str:
    lines = []
    for c in diff["changed"]:
        lines.append(f"- {day_label(c['day'], days)} {SLOT_ZH.get(c['slot'], c['slot'])}："
                     f"{store.recipe_name(c['before'])} → **{store.recipe_name(c['after'])}**")
    lines.append(f"- 总价：S${diff['total_before']:.2f} → S${diff['total_after']:.2f}")
    return "\n".join(lines)
