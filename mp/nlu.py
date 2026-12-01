"""Deterministic language understanding for zh/en inputs.

Used (a) as the offline backend of the `parse` task, (b) to read answers to template follow-up questions
(no LLM call needed, PRD 5.4), and (c) as the fast-layer sanity net.
"""
from __future__ import annotations

import re

from .data_store import ALLERGEN_KEYWORDS, DataStore, allergen_category, normalise_minutes

CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
WEEKDAYS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7, "末": 6}
EN_WEEKDAYS = {"monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5, "saturday": 6, "sunday": 7}

OOS_PATTERN = re.compile(r"(python|java\b|javascript|代码|编程|快排|排序算法|算法题|leetcode|写.{0,6}程序|天气|股票|基金|"
                         r"翻译|作诗|写诗|笑话|小说|写.{0,4}(邮件|论文|作文)|weather|stock price|write (a|an|me) .{0,20}(code|script|poem|essay))",
                         re.I)
PLAN_VERBS = re.compile(r"(排|规划|安排|计划|帮我.{0,6}(菜|吃)|菜单|plan|meal)", re.I)
QUERY_PATTERN = re.compile(r"(多少钱|总价|花了多少|共多少|吃什么|有什么菜|有哪些菜|看看菜单|显示|清单|how much|what.{0,12}(eat|menu)|show)", re.I)
MODIFY_PATTERN = re.compile(r"(换成|换个|换一|改成|替换|换掉|replace|swap|change .{0,20} to)", re.I)
NO_ALLERGY = re.compile(r"(没有|无|不|没).{0,3}(过敏|忌口|禁忌)|^\s*(没有|没了|无|none|no)\s*[。.!！]?\s*$|no allerg", re.I)
BARE_NO = re.compile(r"(?:没有|没|无|none|no|nope|nothing|no allergies?|no restrictions?)"
                    r"\s*[。.!！]?", re.I)
SEVERITY_WORDS = r"(严重|重度|轻度|轻微|有点|有些|比较|很|非常|特别)"
MILD_WORDS = ("轻度", "轻微", "有点", "有些", "mild", "忌口", "不爱吃", "不喜欢")
EXCLUDE_TRIGGERS = (r"(?:不吃|不要|不能吃|不想吃|别放|忌口|避免|不爱吃|不喜欢吃?"
                    r"|(?<![a-z])(?:no|without|avoid)(?![a-z]))")
VEG_PATTERN = re.compile(r"(素食|吃素|纯素|vegetarian|vegan|不吃肉)", re.I)
_PUNCT = "，,。;；\n!！?？"


def cn_to_int(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if len(s) == 2 and s[0] == "十" and s[1] in CN_NUM:
        return 10 + CN_NUM[s[1]]
    if len(s) == 2 and s[1] == "十" and s[0] in CN_NUM:
        return CN_NUM[s[0]] * 10
    if len(s) == 1 and s in CN_NUM:
        return CN_NUM[s]
    return None


def _vocab(store: DataStore) -> list[tuple[str, str]]:
    """(word, ingredient_id) sorted by word length desc, so '鸡胸肉' wins over '鸡'."""
    words = []
    for iid, ing in store.ingredients.items():
        for w in [ing["name_zh"], ing["name_en"], *ing.get("aliases_zh", []), *ing.get("aliases_en", [])]:
            words.append((w.lower(), iid))
    return sorted(words, key=lambda t: -len(t[0]))


def _scan_items(segment: str, store: DataStore) -> tuple[list[str], list[str]]:
    """Find allergen categories and ingredient ids/words mentioned inside a text segment."""
    seg = segment.lower()
    cats: list[str] = []
    for cat, kws in ALLERGEN_KEYWORDS.items():
        if any(kw in seg for kw in sorted(kws, key=len, reverse=True)):
            cats.append(cat)
    ing_ids: list[str] = []
    rest = seg
    for w, iid in _vocab(store):
        if w in rest and len(w) >= 1:
            ing_ids.append(iid)
            rest = rest.replace(w, " ")
    return cats, ing_ids


def _segment_after(text: str, trigger: re.Pattern | str, limit: int = 14) -> list[str]:
    out = []
    for m in re.finditer(trigger, text, re.I):
        seg = text[m.end(): m.end() + limit]
        cut = min([seg.find(c) for c in _PUNCT if c in seg] or [len(seg)])
        out.append(seg[:cut])
    return out


def extract_allergies(text: str, store: DataStore, answer_mode: bool = False) -> dict:
    """Returns {allergies, excluded_ingredients, mentioned}. Unknown severity defaults to severe (safe side)."""
    if BARE_NO.fullmatch(text.strip()):
        return {"allergies": [], "excluded_ingredients": [], "mentioned": True}
    allergies: list[dict] = []
    excluded: list[str] = []
    mentioned = bool(NO_ALLERGY.search(text))
    seen: set[str] = set()

    def add(cat: str, raw: str, severity: str) -> None:
        if cat not in seen:
            seen.add(cat)
            allergies.append({"raw": raw.strip(), "category": cat, "severity": severity})

    # "对X过敏" / "X过敏": scan the whole clause that precedes the word (a long list must not be truncated)
    for m in re.finditer(r"过敏", text):
        if re.search(r"(没有|无|不|没)\s*$", text[max(0, m.start() - 2): m.start()]):
            continue                                            # "没有过敏" / "不过敏"
        seg = text[max(0, m.start() - 60): m.start()]
        cut = max(seg.rfind(c) for c in "。;；\n")
        seg = seg[cut + 1:] if cut >= 0 else seg
        if "对" in seg:
            seg = seg[seg.rfind("对"):]
        else:
            cut = max(seg.rfind(c) for c in "，,")
            seg = seg[cut + 1:] if cut >= 0 else seg
        window = text[max(0, m.start() - 4): m.end() + 2]
        sev = "mild" if re.search("(轻度|轻微|有点|有些)", window) else "severe"
        cats, _ = _scan_items(seg, store)
        for cat in cats:
            add(cat, (seg + "过敏").strip(), sev)
            mentioned = True
    for m in re.finditer(r"allergic to ([a-z ,]+)|([a-z]+) allergy", text, re.I):
        cats, _ = _scan_items(m.group(1) or m.group(2), store)
        for cat in cats:
            add(cat, m.group(0), "mild" if "mild" in text.lower() else "severe")
            mentioned = True

    # "不吃X" / "忌口X" / "no X"
    for seg in _segment_after(text, EXCLUDE_TRIGGERS):
        cats, ing_ids = _scan_items(seg, store)
        mild = any(w in text for w in MILD_WORDS) or "mild" in text.lower()
        for cat in cats:
            add(cat, seg, "mild" if mild else "severe")
            mentioned = True
        if not cats:
            for iid in ing_ids:
                if iid not in excluded:
                    excluded.append(iid)
                    mentioned = True
            if not ing_ids and seg.strip():
                excluded.append(seg.strip())
                mentioned = True

    # bare answer to "有没有过敏或忌口？"
    if answer_mode and not mentioned:
        cats, ing_ids = _scan_items(text, store)
        for cat in cats:
            add(cat, text.strip(), "severe")
            mentioned = True
        for iid in ing_ids:
            if iid not in excluded and not any(iid in store.allergen_map and any(r["category"] == c
                                              for r in store.allergen_map[iid]) for c in cats):
                excluded.append(iid)
                mentioned = True
    return {"allergies": allergies, "excluded_ingredients": excluded, "mentioned": mentioned}


def parse_household(text: str) -> int | None:
    m = re.search(r"(\d+)\s*(?:个)?\s*(?:人|口人|位)", text)
    if m:
        return int(m.group(1))
    m = re.search(r"([一二两三四五六七八九十]{1,2})\s*(?:个)?\s*(?:人|口人|位)", text)
    if m:
        return cn_to_int(m.group(1))
    m = re.search(r"for\s+(\d+)(?:\s+(?:people|persons|adults))?|(\d+)\s+(?:people|persons|adults)", text, re.I)
    if m:
        return int(m.group(1) or m.group(2))
    if re.search(r"(一个人|自己吃|just me|only me|myself)", text, re.I):
        return 1
    return None


def parse_days(text: str) -> int | None:
    if re.search(r"(两周|2\s*weeks)", text, re.I):
        return 14
    if re.search(r"(一周|一星期|1\s*week|a week|one week|整周)", text, re.I):
        return 7
    m = re.search(r"(\d+)\s*天|(\d+)\s*days?", text, re.I)
    if m and not re.search(r"第\s*\d+\s*天", text):
        return int(m.group(1) or m.group(2))
    m = re.search(r"([二两三四五六七八九十])\s*天", text)
    if m and not re.search(r"第\s*[一二三四五六七八九十]\s*天", text):
        return cn_to_int(m.group(1))
    return None


def parse_budget(text: str) -> float | None:
    m = re.search(r"(?:S\$|SGD|\$|预算|budget)\s*(?:是|为|不超过|:|：)?\s*(?:S\$|SGD|\$)?\s*(\d+(?:\.\d+)?)", text, re.I)
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:新币|新元|SGD|块|元)", text, re.I)
    return float(m.group(1)) if m else None


def parse_meals_per_day(text: str) -> int | None:
    m = re.search(r"每天\s*(\d+|[一二两三])\s*(?:餐|顿)|(\d+)\s*meals?\s*(?:a|per)\s*day", text, re.I)
    if m:
        return cn_to_int(m.group(1)) if m.group(1) else int(m.group(2))
    if re.search(r"一日三餐", text):
        return 3
    return None


def parse_target(text: str) -> tuple[int | None, str | None]:
    day = None
    m = re.search(r"(?:周|星期|礼拜)\s*([一二三四五六日天末])", text)
    if m:
        day = WEEKDAYS[m.group(1)]
    else:
        m = re.search(r"第\s*(\d+|[一二三四五六七八九十])\s*天|day\s*(\d+)", text, re.I)
        if m:
            day = int(m.group(2)) if m.group(2) else cn_to_int(m.group(1))
        else:
            for name, idx in EN_WEEKDAYS.items():
                if name in text.lower():
                    day = idx
    slot = "lunch" if re.search(r"(午餐|中午|午饭|lunch)", text, re.I) else \
        "dinner" if re.search(r"(晚餐|晚上|晚饭|dinner)", text, re.I) else None
    return day, slot


def parse_replace_hint(text: str, store: DataStore) -> str | None:
    m = re.search(r"(?:换成|改成|替换成|replace.{0,20}with|change.{0,20}to|swap.{0,20}(?:for|with))\s*(.+?)"
                  r"(?:[，,。;；!！]|别|不要|并且|但|and don|$)", text, re.I)
    if not m:
        return None
    hint = m.group(1).strip()
    # English tails ("..., keep it within budget") must not pollute the search hint
    hint = re.split(r"[,;.]|\band\b|\bbut\b|\bkeep\b|\bmake sure\b|\bwithin\b", hint)[0].strip()
    _, ids = _scan_items(hint, store)
    extra = " ".join(f"{store.ingredients[i]['name_en']} {store.ingredients[i]['name_zh']}" for i in ids[:2])
    return f"{hint} {extra}".strip()


def rule_parse(text: str, store: DataStore) -> dict:
    """Offline equivalent of the LLM `parse` task. Output mirrors contracts.ParseOut."""
    t = text.strip()
    out: dict = {"intent": "new_plan", "intent_confidence": 0.9, "evidence": "", "household_size": None,
                 "planning_days": None, "meals_per_day": None, "budget_amount": None, "dietary_preference": [],
                 "allergies": [], "allergy_mentioned": False, "excluded_ingredients": [],
                 "max_cooking_minutes": None, "ambiguous_fields": [], "target_day": None, "target_slot": None,
                 "replace_hint": None}
    day, slot = parse_target(t)
    m_oos, m_mod, m_q, m_plan = (OOS_PATTERN.search(t), MODIFY_PATTERN.search(t), QUERY_PATTERN.search(t),
                                 PLAN_VERBS.search(t))
    food_words = re.search(r"(菜|吃|餐|饭|食谱|预算|过敏|meal|food|recipe|dinner|lunch)", t, re.I)
    if m_oos and not food_words:
        out.update(intent="out_of_scope", intent_confidence=0.95, evidence=m_oos.group(0))
        return out
    if m_mod and day is not None:
        out.update(intent="modify_plan", intent_confidence=0.93, evidence=m_mod.group(0), target_day=day,
                   target_slot=slot, replace_hint=parse_replace_hint(t, store))
        out["budget_amount"] = parse_budget(t)
        return out
    if m_q and not m_plan:
        out.update(intent="query_plan", intent_confidence=0.9, evidence=m_q.group(0), target_day=day,
                   target_slot=slot)
        return out
    if not (m_plan or food_words or parse_household(t) or parse_budget(t)):
        out.update(intent="out_of_scope", intent_confidence=0.55, evidence=t[:20])
        return out
    out["evidence"] = (m_plan.group(0) if m_plan else (food_words.group(0) if food_words else t[:12]))
    out["household_size"] = parse_household(t)
    out["planning_days"] = parse_days(t)
    out["meals_per_day"] = parse_meals_per_day(t)
    out["budget_amount"] = parse_budget(t)
    out["max_cooking_minutes"] = normalise_minutes(t)
    if VEG_PATTERN.search(t):
        out["dietary_preference"] = ["vegetarian"]
    al = extract_allergies(t, store)
    out["allergies"], out["excluded_ingredients"], out["allergy_mentioned"] = (
        al["allergies"], al["excluded_ingredients"], al["mentioned"])
    if re.search(r"(随便|都行|你定|看着办)", t):
        out["ambiguous_fields"].append("preferences")
    if out["dietary_preference"] and re.search(r"(牛排|鸡肉|猪肉|牛肉|鱼|虾|steak)", t):
        out["ambiguous_fields"].append("dietary_preference")
    return out
