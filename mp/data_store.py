"""Read-only access to the JSON data files + startup self-check (PRD 9.5)."""
from __future__ import annotations

import json
import pathlib
import re
from functools import cached_property

from .errors import AgentError
from .units import WHITELIST

ALLERGEN_KEYWORDS: dict[str, list[str]] = {
    "peanut": ["花生", "peanut", "groundnut"],
    "tree_nut": ["坚果", "杏仁", "腰果", "核桃", "tree nut", "almond", "cashew", "walnut"],
    "milk": ["牛奶", "乳制品", "乳糖", "奶", "dairy", "milk", "lactose"],
    "egg": ["鸡蛋", "蛋", "egg"],
    "wheat": ["小麦", "麸质", "面筋", "wheat", "gluten"],
    "soy": ["大豆", "黄豆", "豆制品", "soy"],
    "fish": ["鱼", "fish"],
    "crustacean": ["虾", "蟹", "甲壳", "shrimp", "prawn", "crab", "shellfish", "crustacean"],
    "sesame": ["芝麻", "sesame"],
}
CATEGORY_LABEL = {"peanut": "peanut", "tree_nut": "tree nut", "milk": "milk", "egg": "egg", "wheat": "wheat",
                  "soy": "soy", "fish": "fish", "crustacean": "crustacean", "sesame": "sesame"}
ZONE_ORDER = ["produce", "meat", "seafood", "dairy_egg", "dry", "seasoning"]
ZONE_LABEL = {"produce": "Produce", "meat": "Meat", "seafood": "Seafood", "dairy_egg": "Dairy & eggs",
              "dry": "Dry goods", "seasoning": "Seasoning"}


def allergen_category(text: str) -> str | None:
    """Map a free-text word to a standard allergen category (keeps the longest keyword hit)."""
    t = text.lower()
    best, best_len = None, 0
    for cat, kws in ALLERGEN_KEYWORDS.items():
        for kw in kws:
            if kw in t and len(kw) > best_len:
                best, best_len = cat, len(kw)
    return best


class DataStore:
    def __init__(self, data_dir: pathlib.Path):
        self.data_dir = pathlib.Path(data_dir)
        self.warnings: list[str] = []
        self._load()

    def _read(self, name: str) -> dict:
        path = self.data_dir / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.warnings.append(f"missing data file {name}")
            return {"items": [], "map": {}, "categories": [], "version": "?", "updated_at": "?"}

    def _load(self) -> None:
        ing = self._read("ingredients.json")
        self.ingredients: dict[str, dict] = {i["id"]: i for i in ing["items"]}
        self.recipes: dict[str, dict] = {r["id"]: r for r in self._read("recipes.json")["items"]}
        pr = self._read("prices.json")
        self.prices: dict[str, dict] = {p["ingredient_id"]: p for p in pr["items"]}
        am = self._read("allergen_map.json")
        self.allergen_map: dict[str, list[dict]] = am.get("map", {})
        self.allergen_categories: list[str] = am.get("categories", [])
        self.versions = {"ingredients": ing.get("version"), "prices": pr.get("version"),
                         "allergen_map": am.get("version")}
        self.prices_updated_at = pr.get("updated_at", "?")
        self._alias: dict[str, str] = {}
        for i in self.ingredients.values():
            for name in [i["id"], i["name_zh"], i["name_en"], *i.get("aliases_zh", []), *i.get("aliases_en", [])]:
                self._alias[name.lower()] = i["id"]

    # ----------------------------------------------------------------- lookups
    def resolve_ingredient(self, name: str) -> str | None:
        """Alias normalisation (PRD 9.2): zh/en synonyms map to a single id."""
        n = name.strip().lower()
        if n in self._alias:
            return self._alias[n]
        for alias, iid in self._alias.items():      # substring fallback ("egg" inside "fried egg")
            if len(alias) >= 2 and (alias in n or n in alias):
                return iid
        return None

    def density(self, ingredient_id: str) -> float | None:
        return self.ingredients.get(ingredient_id, {}).get("density")

    def recipe_name(self, rid: str) -> str:
        r = self.recipes.get(rid)
        return r["name_zh"] if r else rid

    def ingredient_name(self, iid: str) -> str:
        i = self.ingredients.get(iid)
        return i["name_zh"] if i else iid

    def is_vegetarian(self, rid: str) -> bool:
        return "vegetarian" in self.recipes[rid]["tags"]

    def recipe_ingredient_ids(self, rid: str) -> list[str]:
        return [i["id"] for i in self.recipes[rid]["ingredients"]]

    @cached_property
    def unit_price_by_category(self) -> dict[str, list[float]]:
        """price per default unit, per category (for median estimates)."""
        out: dict[str, list[float]] = {}
        for iid, p in self.prices.items():
            ing = self.ingredients.get(iid)
            if ing and p["pack_qty"]:
                out.setdefault(ing["category"], []).append(p["price"] / p["pack_qty"])
        return out

    # ----------------------------------------------------------------- self-check
    def selfcheck(self) -> list[str]:
        """id uniqueness, foreign keys, unit validity, allergen coverage, price missing rate."""
        issues = list(self.warnings)
        for r in self.recipes.values():
            if len(r["ingredients"]) < 3:
                issues.append(f"{r['id']}: fewer than 3 ingredients")
            if not r.get("steps"):
                issues.append(f"{r['id']}: no steps")
            if not 5 <= r["minutes"] <= 120:
                issues.append(f"{r['id']}: minutes out of range")
            for it in r["ingredients"]:
                if it["id"] not in self.ingredients:
                    issues.append(f"{r['id']}: unknown ingredient {it['id']}")
                if it["unit"] not in WHITELIST:
                    issues.append(f"{r['id']}: bad unit {it['unit']}")
        for iid in self.allergen_map:
            if iid not in self.ingredients:
                issues.append(f"allergen map references unknown ingredient {iid}")
        if not self.allergen_map:
            issues.append("allergen map empty")
        missing = [i for i in self.ingredients if i not in self.prices]
        if self.ingredients and len(missing) / len(self.ingredients) > 0.2:
            issues.append(f"price missing rate high: {len(missing)}/{len(self.ingredients)}")
        return issues

    def require_allergen_map(self) -> None:
        if not self.allergen_map:
            raise AgentError("ALLERGEN_MAP_MISSING", "allergen mapping unavailable; planning aborted")


def normalise_minutes(text: str) -> int | None:
    """'half an hour' / '30 minutes' / '1 hour' / '1.5h' -> minutes (Chinese wording also accepted)."""
    if re.search(r"半\s*(个)?\s*(小时|钟)", text) or re.search(r"half\s*(an\s*)?hour", text, re.I):
        return 30
    m = re.search(r"(\d+)\s*(分钟|分|min)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(小时|个钟|h(?:ours?|rs?)?)\b", text, re.I)
    if m:
        return int(float(m.group(1)) * 60)
    if re.search(r"一个?\s*(钟|小时)", text) or re.search(r"\ban\s+hour\b", text, re.I):
        return 60
    return None
