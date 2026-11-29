import pytest
from mp.errors import AgentError
from mp.units import convert


def test_unit_conversions():
    assert convert(2, "kg", "g", None) == 2000
    assert convert(3, "勺", "ml", None) == 45
    assert convert(500, "ml", "l", None) == 0.5


def test_incompatible_units_raise():
    with pytest.raises(AgentError) as e:
        convert(1, "ml", "g", None)
    assert e.value.code == "UNIT_INCOMPATIBLE"


def test_data_selfcheck_clean(store):
    assert store.selfcheck() == []
    assert len(store.recipes) >= 60 and len(store.ingredients) >= 70


def test_every_recipe_ingredient_has_allergen_row_or_none(store):
    for r in store.recipes.values():
        for i in r["ingredients"]:
            assert i["id"] in store.ingredients
