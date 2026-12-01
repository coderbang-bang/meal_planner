"""One-off importer: replace the sample prices in data/prices.json with real FairPrice prices via ReefAPI.

    export REEF_KEY=...                       # or Colab Secrets -> REEF_KEY
    python data/fetch_fairprice.py --dry-run  # query + show the matching table, write nothing
    python data/fetch_fairprice.py --apply    # also back up prices.json -> prices.sample.json and overwrite it

Notes
 * ReefAPI is a THIRD-PARTY service (not FairPrice's own API). Cite it as the data source in your report.
 * `search` costs 2 credits per call; ~80 ingredients ~ 160 credits (1,000 free credits on a new account).
 * Raw responses are cached in data/fairprice_cache.json, so re-running (e.g. after tweaking the matcher) is free.
 * Ingredients with no acceptable match keep their sample price and are marked is_estimate=true.
 * The matcher is heuristic: ALWAYS read the printed table / data/fairprice_report.md before trusting it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
API = "https://api.reefapi.com/fairprice/v1/search"
CACHE = HERE / "fairprice_cache.json"
MASS = {"g": 1.0, "kg": 1000.0}
VOLUME = {"ml": 1.0, "l": 1000.0}
BAD_WORDS = ("juice", "drink", "snack", "chips", "crisps", "biscuit", "cookie", "cake", "ice cream", "pet ", "dog",
             "cat ", "baby", "gift", "hamper", "bundle", "flavour", "flavor", "instant", "cup noodle", "candy",
             "jelly", "yogurt", "yoghurt", "perfume", "detergent", "soap", "tea bag", "capsule")
# Better search words than the English ingredient name (extend freely after reading the report).
HINTS = {
    "chicken_thigh": "chicken thigh boneless", "chicken_breast": "chicken breast", "pork_mince": "minced pork",
    "kailan": "kailan", "choy_sum": "choy sum", "bok_choy": "bok choy", "rice": "jasmine rice 5kg",
    "egg": "eggs 10", "tofu": "tofu", "noodle": "egg noodles", "milk": "fresh milk 1l",
}


# ---------------------------------------------------------------- parsing
def parse_pack_size(text: str | None) -> tuple[float, str] | None:
    """'500g' -> (500,'g'); '2L' -> (2000,'ml'); '6 x 200g' -> (1200,'g'); '10s' / '10 pcs' -> (10, 'pcs')."""
    if not text:
        return None
    t = text.lower().replace(",", "").strip()
    m = re.search(r"(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b", t)
    mult, qty, unit = (int(m.group(1)), float(m.group(2)), m.group(3)) if m else (1, None, None)
    if qty is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b", t)
        if m:
            qty, unit = float(m.group(1)), m.group(2)
    if qty is not None:
        if unit in MASS:
            return round(mult * qty * MASS[unit], 3), "g"
        return round(mult * qty * VOLUME[unit], 3), "ml"
    m = re.search(r"(\d+)\s*(?:'?s\b|pcs?\b|pieces?\b|nos?\b|pack\b|each)", t)
    if m:
        return float(m.group(1)), "pcs"
    if re.fullmatch(r"\s*(1\s*)?(each|ea|pc|piece)\s*", t):
        return 1.0, "pcs"
    return None


def pack_of(product: dict, want_unit: str) -> tuple[float, str, float] | None:
    """Return (pack_qty, pack_unit, price) in the unit kind the ingredient uses, or None."""
    price = product.get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        return None
    if product.get("sold_by_weight") and want_unit == "g":
        u, up = product.get("unit_price"), (product.get("unit_price_unit") or "").lower()
        if u and up == "kg":
            return 1000.0, "g", round(float(u), 2)          # per kg price; the 'pack' becomes 1 kg
        return None
    parsed = parse_pack_size(product.get("pack_size"))
    if not parsed:
        return None
    qty, unit = parsed
    if unit != want_unit:
        return None
    return qty, unit, float(price)


# ---------------------------------------------------------------- matching
def query_for(ing: dict) -> str:
    return HINTS.get(ing["id"], ing["name_en"])


def score(product: dict, ing: dict, query: str, sample: dict | None) -> float | None:
    name = (product.get("name") or "").lower()
    if any(w in name for w in BAD_WORDS) and ing["category"] != "seasoning":
        return None
    if product.get("stock_level") not in (None, "in_stock", "low_stock"):
        return None
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 2]
    hit = sum(w in name for w in words)
    if words and hit == 0:
        return None
    s = 3.0 * hit / max(1, len(words)) - 0.02 * len(name)         # exact-ish, shorter names win
    if sample:                                                   # similar pack size to the sample is more plausible
        pk = pack_of(product, sample["pack_unit"])
        if pk:
            ratio = pk[0] / sample["pack_qty"]
            s += 1.5 if 0.25 <= ratio <= 4 else -1.0
    return s


def choose(results: list[dict], ing: dict, query: str, sample: dict | None) -> dict | None:
    want = ing["default_unit"]
    scored = []
    for r in results:
        sc = score(r, ing, query, sample)
        pk = pack_of(r, want) if sc is not None else None
        if sc is not None and pk:
            scored.append((sc, pk[2] / pk[0], r, pk))
    if not scored:
        return None
    scored.sort(key=lambda t: -t[0])
    top = [t for t in scored if t[0] >= scored[0][0] - 0.5][:3]   # near-ties: take the cheapest per unit
    best = min(top, key=lambda t: t[1])
    qty, unit, price = best[3]
    return {"product": best[2], "pack_qty": qty, "pack_unit": unit, "price": round(price, 2)}


# ---------------------------------------------------------------- API
def find_key() -> str | None:
    if os.environ.get("REEF_KEY"):
        return os.environ["REEF_KEY"]
    try:                                                          # Colab Secrets
        from google.colab import userdata                         # type: ignore
        return userdata.get("REEF_KEY")
    except Exception:
        return None


def search(key: str, query: str, session=None) -> dict:
    import requests
    r = (session or requests).post(API, headers={"x-api-key": key, "content-type": "application/json"},
                                   json={"query": query}, timeout=20)
    r.raise_for_status()
    return r.json()


def run(apply: bool, limit: int | None, only: list[str] | None, sleep: float = 0.2) -> None:
    ings = json.loads((HERE / "ingredients.json").read_text(encoding="utf-8"))["items"]
    prices_doc = json.loads((HERE / "prices.json").read_text(encoding="utf-8"))
    sample_path = HERE / "prices.sample.json"
    base_doc = json.loads(sample_path.read_text(encoding="utf-8")) if sample_path.exists() else prices_doc
    samples = {p["ingredient_id"]: p for p in base_doc["items"]}
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    key = find_key()
    todo = [i for i in ings if (not only or i["id"] in only)][: limit or None]
    need_calls = sum(1 for i in todo if query_for(i) not in cache)
    print(f"{len(todo)} ingredients; {need_calls} API calls needed (~{need_calls * 2} credits); rest from cache")
    if need_calls and not key:
        sys.exit("No REEF_KEY found. Set the env var (or Colab Secret) REEF_KEY, or run with a filled cache.")

    today = dt.date.today().isoformat()
    new_items, rows, matched = [], [], 0
    for ing in todo:
        q = query_for(ing)
        if q not in cache:
            try:
                cache[q] = search(key, q)
            except Exception as exc:                              # network/quota: keep going, keep sample price
                cache[q] = {"ok": False, "error": str(exc)[:120]}
            CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
            time.sleep(sleep)
        resp = cache[q]
        results = (resp.get("data") or {}).get("results", []) if resp.get("ok") else []
        sample = samples.get(ing["id"])
        pick = choose(results, ing, q, sample)
        if pick:
            matched += 1
            new_items.append({"ingredient_id": ing["id"], "pack_qty": pick["pack_qty"], "pack_unit": pick["pack_unit"],
                              "price": pick["price"], "store": "NTUC FairPrice (via ReefAPI)", "updated_at": today,
                              "is_estimate": False, "matched_product": pick["product"].get("name")})
            rows.append((ing["id"], q, pick["product"].get("name"), f"{pick['pack_qty']:g}{pick['pack_unit']}",
                         pick["price"], f"{sample['price']}/{sample['pack_qty']:g}{sample['pack_unit']}" if sample else "-"))
        elif sample:
            new_items.append({**sample, "is_estimate": True, "store": "sample (no FairPrice match)"})
            rows.append((ing["id"], q, "— NO MATCH, kept sample —", "", sample["price"], f"{sample['price']}"))

    lines = ["| ingredient | query | matched product | pack | price S$ | sample (price/pack) |", "|---|---|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} | {e} | {f} |" for a, b, c, d, e, f in rows]
    report = "\n".join(lines) + f"\n\nmatched {matched}/{len(todo)}\n"
    (HERE / "fairprice_report.md").write_text(report, encoding="utf-8")
    print(report)
    if not apply:
        print("dry run: nothing written to prices.json (use --apply). Report saved to data/fairprice_report.md")
        return
    if not sample_path.exists():
        shutil.copy(HERE / "prices.json", sample_path)            # keep the original sample prices
    done = {i["ingredient_id"] for i in new_items}
    new_items += [p for iid, p in samples.items() if iid not in done]   # untouched when --only/--limit used
    out = {"version": base_doc.get("version", "?"), "updated_at": today, "source": "fairprice", "items": new_items}
    (HERE / "prices.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"prices.json updated ({matched} real prices). Original saved as data/prices.sample.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="overwrite data/prices.json (original is backed up)")
    ap.add_argument("--dry-run", action="store_true", help="default: only print the matching table")
    ap.add_argument("--limit", type=int, default=None, help="only the first N ingredients (cheap test)")
    ap.add_argument("--only", nargs="*", default=None, help="only these ingredient ids")
    a = ap.parse_args()
    run(apply=a.apply and not a.dry_run, limit=a.limit, only=a.only)
