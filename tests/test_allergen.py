from mp.tools import check_allergen


def test_confirmed_peanut_detected(store):
    res = check_allergen(store, [{"recipe_id": "r008", "ingredients": store.recipe_ingredient_ids("r008")}],
                         [{"category": "peanut", "severity": "severe"}])
    assert res["checked"] == len(store.recipe_ingredient_ids("r008"))
    assert any(f["level"] == "confirmed" for f in res["findings"])


def test_recall_100_percent_over_all_recipes(store):
    """Hard gate: every recipe whose annotation says 'confirmed' must be reported for every category."""
    cats = store.allergen_categories
    miss = 0
    for rid, r in store.recipes.items():
        res = check_allergen(store, [{"recipe_id": rid, "ingredients": store.recipe_ingredient_ids(rid)}],
                             [{"category": c, "severity": "severe"} for c in cats])
        found = {f["category"] for f in res["findings"] if f["level"] == "confirmed"}
        for c, lvl in r["allergen_levels"].items():
            if lvl == "confirmed" and c not in found:
                miss += 1
    assert miss == 0


def test_no_allergy_means_no_findings(store):
    assert check_allergen(store, [{"recipe_id": "r001", "ingredients": ["tomato"]}], [])["findings"] == []
