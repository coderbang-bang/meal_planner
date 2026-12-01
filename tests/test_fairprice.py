import importlib.util, pathlib, json
ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fetch_fairprice", ROOT / "data" / "fetch_fairprice.py")
ff = importlib.util.module_from_spec(spec); spec.loader.exec_module(ff)


def test_parse_pack_size():
    assert ff.parse_pack_size("500g") == (500, "g")
    assert ff.parse_pack_size("1.5kg") == (1500, "g")
    assert ff.parse_pack_size("2L") == (2000, "ml")
    assert ff.parse_pack_size("6 x 200g") == (1200, "g")
    assert ff.parse_pack_size("10s") == (10, "pcs")
    assert ff.parse_pack_size("12 pcs") == (12, "pcs")
    assert ff.parse_pack_size("per pack") is None and ff.parse_pack_size(None) is None


def _p(name, price, size, **kw):
    return {"name": name, "price": price, "pack_size": size, "stock_level": "in_stock", **kw}


def test_choose_picks_matching_pack_and_skips_junk():
    ing = {"id": "tomato", "name_en": "tomato", "category": "produce", "default_unit": "g"}
    sample = {"pack_qty": 500, "pack_unit": "g", "price": 2.2}
    results = [_p("Tomato Juice 1L", 3.0, "1L"), _p("Pasar Cherry Tomato", 3.5, "250g"),
               _p("Pasar Tomato", 2.5, "500g"), _p("Tomato Ketchup", 2.0, "300g")]
    got = ff.choose(results, ing, "tomato", sample)
    assert got and got["product"]["name"] == "Pasar Tomato" and got["pack_qty"] == 500 and got["price"] == 2.5


def test_wrong_unit_kind_is_rejected():
    ing = {"id": "milk", "name_en": "milk", "category": "dairy_egg", "default_unit": "ml"}
    assert ff.choose([_p("Fresh Milk", 3, "500g")], ing, "milk", None) is None


def test_sold_by_weight_uses_per_kg_price():
    ing = {"id": "pork", "name_en": "pork", "category": "meat", "default_unit": "g"}
    r = [_p("Pork Belly", 6.0, "approx 400g", sold_by_weight=True, unit_price=15.0, unit_price_unit="kg")]
    got = ff.choose(r, ing, "pork", None)
    assert got["pack_qty"] == 1000 and got["price"] == 15.0
