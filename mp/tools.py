"""Tool layer (PRD 4.3 / 7): batch tools + ToolRunner that enforces checkpoints CP2 (before) and CP3 (after)."""
from __future__ import annotations

import math
import re
import statistics
import time

from .config import Config
from .data_store import DataStore
from .errors import AgentError
from .memory import Memory
from .price_service import PriceServer, compute_quotes
from .trace import Trace, short_hash
from .units import WHITELIST, convert

TOOL_NAMES = {"search_recipes", "get_prices", "convert_units", "check_allergen", "save_preference"}


# =================================================================== search_recipes
class RecipeIndex:
    """Vector-style retrieval over the recipe library.

    backend 'chroma' uses ChromaDB when installed (Colab); otherwise a character n-gram TF-IDF index, which
    handles mixed Chinese/English text without any model download.
    """

    def __init__(self, store: DataStore, backend: str = "auto"):
        self.store = store
        self.ids = list(store.recipes)
        self.docs = [self._doc(store.recipes[i]) for i in self.ids]
        self.backend, self.index_note = "overlap", ""
        self._init_backend(backend)

    def _doc(self, r: dict) -> str:
        names = []
        for it in r["ingredients"]:
            ing = self.store.ingredients[it["id"]]
            names += [ing["name_zh"], ing["name_en"]]
        return " ".join([r["name_zh"], r["name_en"], r["cuisine"], " ".join(r["tags"]), " ".join(names)])

    def _init_backend(self, backend: str) -> None:
        if backend in ("auto", "chroma"):
            try:                                                   # pragma: no cover - needs chromadb
                import chromadb
                client = chromadb.EphemeralClient()
                try:
                    client.delete_collection("recipes")
                except Exception:
                    pass
                col = client.create_collection("recipes")
                col.add(ids=self.ids, documents=self.docs,
                        metadatas=[{"minutes": self.store.recipes[i]["minutes"],
                                    "cost_level": self.store.recipes[i]["cost_level"]} for i in self.ids])
                self._chroma, self.backend = col, "chroma"
                return
            except Exception as exc:
                self.index_note = f"chroma unavailable ({type(exc).__name__}); using tfidf"
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            self._vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 3), lowercase=True)
            self._mat = self._vec.fit_transform(self.docs)
            self.backend = "tfidf"
        except Exception:                                          # pragma: no cover
            self.backend = "overlap"

    # ---------------------------------------------------------------- scoring
    def _similarities(self, query: str) -> dict[str, float]:
        if self.backend == "chroma":                               # pragma: no cover
            try:
                res = self._chroma.query(query_texts=[query or "home-style dish"], n_results=len(self.ids))
                return {i: 1.0 - d for i, d in zip(res["ids"][0], res["distances"][0])}
            except Exception as exc:
                self.index_note = f"INDEX_UNAVAILABLE fallback: {exc}"
        if self.backend == "tfidf" and query.strip():
            sims = (self._mat @ self._vec.transform([query]).T).toarray().ravel()
            return dict(zip(self.ids, (float(s) for s in sims)))
        toks = [t for t in re.split(r"[\s,，]+", query.lower()) if t]
        return {i: sum(1 for t in toks if t in d.lower()) / (len(toks) or 1) for i, d in zip(self.ids, self.docs)}

    def _allowed(self, r: dict, f: dict) -> bool:
        if f.get("max_minutes") and r["minutes"] > f["max_minutes"]:
            return False
        if f.get("vegetarian") and "vegetarian" not in r["tags"]:
            return False
        if f.get("max_cost_level") and r["cost_level"] > f["max_cost_level"]:
            return False
        if r["id"] in f.get("exclude_ids", ()):
            return False
        if f.get("tag_any") and not set(f["tag_any"]) & set(r["tags"]):
            return False
        ids = {i["id"] for i in r["ingredients"]}
        if ids & set(f.get("excluded_ingredient_ids", ())):
            return False
        for rule in f.get("allergen_rules", []):
            lvl = r["allergen_levels"].get(rule["category"])
            if lvl == "confirmed" or (lvl == "unconfirmed" and rule["severity"] == "severe"):
                return False
        return True

    def search(self, query: str, filters: dict, k: int = 10) -> list[dict]:
        sims = self._similarities(query)
        quick_pref = bool(filters.get("prefer_quick"))
        scored = []
        for rid, r in self.store.recipes.items():
            if not self._allowed(r, filters):
                continue
            score = sims.get(rid, 0.0) + (0.03 * (1 - r["minutes"] / 120) if quick_pref else 0.0)
            if filters.get("prefer_cheap"):
                score += 0.06 * (3 - r["cost_level"])
            scored.append((score, rid))
        scored.sort(key=lambda t: (-t[0], t[1]))
        out = []
        q = query.lower()
        for score, rid in scored[:k]:
            r = self.store.recipes[rid]
            reasons = [t for t in r["tags"] if t in q]
            reasons += [self.store.ingredient_name(i["id"]) for i in r["ingredients"]
                        if self.store.ingredients[i["id"]]["name_zh"] in query][:2]
            reasons.append(f"{r['minutes']} min")
            out.append({"recipe_id": rid, "score": round(score, 4), "reasons": reasons[:5],
                        "minutes": r["minutes"], "cost_level": r["cost_level"], "tags": r["tags"]})
        return out


# =================================================================== check_allergen
def check_allergen(store: DataStore, recipes: list[dict], allergies: list[dict]) -> dict:
    """recipes: [{recipe_id, ingredients:[ingredient_id]}]; allergies: [{category, severity}].

    Returns {checked, findings}. `checked` counts every (recipe, ingredient) pair inspected so the caller
    can verify the tool really covered its input; an empty `findings` is a legitimate "no conflict".
    """
    store.require_allergen_map()
    wanted = {a["category"] for a in allergies}
    findings, checked = [], 0
    for rec in recipes:
        for iid in rec["ingredients"]:
            checked += 1
            for row in store.allergen_map.get(iid, []):
                if row["category"] in wanted:
                    findings.append({"recipe_id": rec["recipe_id"], "ingredient": iid,
                                     "category": row["category"], "level": row["level"],
                                     "evidence": row["evidence"]})
    return {"checked": checked, "findings": findings}


def convert_units(store: DataStore, items: list[dict]) -> list[float]:
    return [convert(it["amount"], it["from_unit"], it["to_unit"], store.density(it.get("ingredient_id", "")))
            for it in items]


# =================================================================== get_prices client
class PriceClient:
    """HTTP client with 3 s timeout, one retry and a local-cache fallback (PRD 7.3 / 7.4)."""

    def __init__(self, store: DataStore, cfg: Config, drop_ids=()):
        self.store, self.cfg, self.drop_ids = store, cfg, tuple(drop_ids)
        self.server: PriceServer | None = None
        self.url = cfg.price_url
        if not self.url:
            self.server = PriceServer(store, fault_rate=cfg.price_fault_rate,
                                      fault_delay=cfg.price_timeout + 1.0, drop_ids=self.drop_ids).start()
            self.url = self.server.url

    def close(self) -> None:
        if self.server:
            self.server.stop()

    def get_prices(self, items: list[dict]) -> dict:
        import requests

        last_code = None
        for attempt in range(2):                                    # first try + 1 retry
            try:
                resp = requests.post(f"{self.url}/v1/prices", json={"items": items}, timeout=self.cfg.price_timeout)
                if resp.status_code >= 500:
                    last_code = "UNAVAILABLE"
                    continue
                quotes = resp.json().get("quotes")
                if not isinstance(quotes, list):
                    last_code = "SCHEMA_INVALID"
                    continue
                good = [q for q in quotes if isinstance(q, dict) and "ingredient_id" in q and "status" in q]
                if len(good) != len(quotes):
                    last_code = "SCHEMA_INVALID"
                return {"quotes": good, "degraded": False, "error_code": last_code, "stale": False}
            except requests.Timeout:
                last_code = "TIMEOUT"
            except requests.RequestException:
                last_code = "UNAVAILABLE"
        quotes = compute_quotes(self.store, items, self.drop_ids)     # local cache fallback
        for q in quotes:
            if q["status"] == "ok":
                q["source"] = "cache"
        return {"quotes": quotes, "degraded": True, "error_code": last_code, "stale": True}


# =================================================================== ToolRunner (CP2 + CP3)
class ToolRunner:
    def __init__(self, store: DataStore, cfg: Config, trace: Trace, memory: Memory,
                 index: RecipeIndex, prices: PriceClient):
        self.store, self.cfg, self.trace, self.memory = store, cfg, trace, memory
        self.index, self.prices = index, prices
        self.round_calls = 0
        self.run_calls = 0

    def new_round(self) -> None:
        self.round_calls = 0

    # ---------------------------------------------------------------- CP2
    def _cp2(self, name: str, kw: dict) -> None:
        if name not in TOOL_NAMES:
            raise AgentError("GUARDRAIL_BLOCKED", f"tool {name!r} is not whitelisted")
        if self.round_calls >= self.cfg.tool_limit_per_round or self.run_calls >= self.cfg.tool_limit_per_run:
            raise AgentError("TOOL_LIMIT_EXCEEDED", f"round={self.round_calls} run={self.run_calls}")
        if name == "search_recipes":
            if not isinstance(kw.get("query"), str) or len(kw["query"]) > 200:
                raise AgentError("SCHEMA_INVALID", "query must be a string <= 200 chars")
            if not 1 <= int(kw.get("k", 10)) <= 10:
                raise AgentError("SCHEMA_INVALID", "k must be in 1..10")
        elif name == "get_prices":
            items = kw.get("items")
            if not items:
                raise AgentError("SCHEMA_INVALID", "items required")
            for it in items:
                if not re.fullmatch(r"[a-z_]+", str(it.get("ingredient_id", ""))):
                    raise AgentError("SCHEMA_INVALID", "bad ingredient_id")   # ids only, never raw user text
                if not (isinstance(it.get("need_qty"), (int, float)) and it["need_qty"] > 0):
                    raise AgentError("SCHEMA_INVALID", "need_qty must be > 0")
                if it.get("unit") not in WHITELIST:
                    raise AgentError("SCHEMA_INVALID", f"unit {it.get('unit')!r} not allowed")
        elif name == "convert_units":
            for it in kw.get("items", []):
                if it["from_unit"] not in WHITELIST or it["to_unit"] not in WHITELIST or it["amount"] < 0:
                    raise AgentError("SCHEMA_INVALID", "bad conversion request")
        elif name == "check_allergen":
            cats = set(self.store.allergen_categories)
            for a in kw.get("allergies", []):
                if a.get("category") not in cats:
                    raise AgentError("SCHEMA_INVALID", f"unknown allergen category {a.get('category')!r}")

    # ---------------------------------------------------------------- CP3
    def _cp3_prices(self, result: dict) -> dict:
        cat_prices = self.store.unit_price_by_category
        for q in result["quotes"]:
            if q["status"] != "ok":
                continue
            unit_price = q["price"] / q["pack_qty"] if q["pack_qty"] else 0
            if q["price"] <= 0 or q["pack_qty"] <= 0:
                q["status"] = "ANOMALY"
                continue
            cat = self.store.ingredients.get(q["ingredient_id"], {}).get("category")
            sample = cat_prices.get(cat, [])
            if len(sample) >= 5:
                mu, sd = statistics.mean(sample), statistics.pstdev(sample)
                # unit prices are compared on a log scale: raw prices are heavy-tailed (beef vs onion)
                lm, ls = statistics.mean(map(math.log, sample)), statistics.pstdev(map(math.log, sample))
                if sd and ls and abs(math.log(unit_price) - lm) > 3 * ls:
                    q["status"] = "ANOMALY"
        return result

    def call(self, name: str, **kw):
        t0 = time.perf_counter()
        status, code = "ok", None
        try:
            self._cp2(name, kw)
            self.round_calls += 1
            self.run_calls += 1
            if name == "search_recipes":
                out = self.index.search(kw["query"], kw.get("filters", {}), int(kw.get("k", 10)))
                if not out:
                    raise AgentError("EMPTY_RESULT", "no recipe matched")
            elif name == "get_prices":
                out = self._cp3_prices(self.prices.get_prices(kw["items"]))
                if out["degraded"]:
                    status, code = "degraded", out["error_code"]
            elif name == "convert_units":
                out = convert_units(self.store, kw["items"])
            elif name == "check_allergen":
                out = check_allergen(self.store, kw["recipes"], kw.get("allergies", []))
                expected = sum(len(r["ingredients"]) for r in kw["recipes"])
                if out["checked"] != expected:                       # CP3: coverage, NOT emptiness
                    raise AgentError("SCHEMA_INVALID", f"allergen check covered {out['checked']}/{expected}")
            else:                                                     # save_preference
                out = self.memory.save_preference(kw["pref"], kw.get("source", "user"),
                                                  confirmed=bool(kw.get("confirmed")))
            return out
        except AgentError as exc:
            status, code = "error", exc.code
            raise
        finally:
            self.trace.emit("tool_call", tool=name, args_hash=short_hash({k: v for k, v in kw.items()
                                                                          if k != "pref"}),
                            result_status=status, error_code=code,
                            latency_ms=int((time.perf_counter() - t0) * 1000))
