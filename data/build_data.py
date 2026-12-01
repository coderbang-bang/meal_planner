"""Build the JSON data files (ingredients / recipes / prices / allergen map) from compact tables.

Run:  python data/build_data.py
All files carry `version` and `updated_at` (PRD 9.5).
"""
from __future__ import annotations

import json
import pathlib
import re

HERE = pathlib.Path(__file__).parent
VERSION = "2.1.0"
UPDATED_AT = "2026-11-28"

# id|zh|en|aliases|category|unit|pack_qty|price|density(g/ml, optional)
# zh mirrors en (English display name); the aliases column keeps the Chinese lexicon the zh input parser needs
# price empty -> no price record (tests the estimate / unpriced path)
INGREDIENTS = """
tomato|Tomato|tomato|西红柿,蕃茄|produce|g|500|2.2|
potato|Potato|potato|马铃薯|produce|g|1000|2.5|
onion|Onion|onion||produce|g|1000|2.2|
garlic|Garlic|garlic|蒜|produce|g|200|1.8|
ginger|Ginger|ginger|生姜|produce|g|200|1.5|
spring_onion|Spring onion|spring onion|青葱,scallion|produce|g|150|1.2|
chilli|Chilli|chilli|红辣椒|produce|g|100|1.5|
cabbage|Cabbage|cabbage|卷心菜|produce|g|800|2.5|
chinese_cabbage|Napa cabbage|napa cabbage|大白菜|produce|g|600|2.2|
bok_choy|Bok choy|bok choy|上海青,青江菜|produce|g|400|2.0|
kailan|Kai lan|kai lan|芥蓝|produce|g|400|2.4|
choy_sum|Choy sum|choy sum||produce|g|400|2.0|
kangkong|Kangkong|kangkong|water spinach|produce|g|300|1.6|
spinach|Spinach|spinach||produce|g|250|2.5|
broccoli|Broccoli|broccoli||produce|g|350|3.0|
carrot|Carrot|carrot||produce|g|500|1.6|
cucumber|Cucumber|cucumber||produce|g|400|1.5|
eggplant|Eggplant|eggplant|brinjal|produce|g|400|2.2|
long_bean|Long bean|long bean|四季豆|produce|g|300|1.8|
bean_sprout|Bean sprouts|bean sprouts||produce|g|250|1.1|
mushroom|Mushroom|mushroom|香菇|produce|g|200|2.5|
corn|Corn|corn||produce|pcs|3|2.0|
lemon|Lemon|lemon||produce|pcs|4|2.0|
pumpkin|Pumpkin|pumpkin||produce|g|600|2.4|
okra|Okra|okra|lady finger|produce|g|250|2.0|
tofu|Tofu|tofu|白豆腐|produce|g|400|1.5|
tau_kwa|Firm tofu|firm tofu|tau kwa|produce|g|250|1.8|
lemongrass|Lemongrass|lemongrass||produce|g|50||
coriander|Coriander|coriander|cilantro|produce|g|50|1.0|
chicken_breast|Chicken breast|chicken breast||meat|g|500|4.5|
chicken_thigh|Chicken thigh|chicken thigh|鸡腿|meat|g|500|4.2|
chicken_wings|Chicken wings|chicken wings||meat|g|600|5.0|
pork_loin|Pork loin|pork loin|猪肉|meat|g|500|6.0|
minced_pork|Minced pork|minced pork|猪绞肉|meat|g|400|4.0|
pork_belly|Pork belly|pork belly||meat|g|500|7.0|
beef_slices|Beef slices|beef slices|牛肉|meat|g|300|8.0|
minced_beef|Minced beef|minced beef||meat|g|400|7.5|
prawn|Prawn|prawn|大虾,虾仁,shrimp|seafood|g|250|8.5|
fish_fillet|Fish fillet|fish fillet|鱼|seafood|g|300|6.5|
salmon|Salmon|salmon||seafood|g|200|8.0|
squid|Squid|squid||seafood|g|300|6.0|
dried_shrimp|Dried shrimp|dried shrimp|hae bi|seafood|g|50|3.5|
anchovy|Ikan bilis|ikan bilis|anchovies,小鱼干|seafood|g|100|2.8|
fish_cake|Fish cake|fish cake|鱼丸|seafood|g|250|3.2|
egg|Egg|egg|蛋|dairy_egg|pcs|10|3.0|
milk|Milk|milk||dairy_egg|ml|1000|3.2|1.03
butter|Butter|butter||dairy_egg|g|200|4.5|
cheese|Cheese|cheese|奶酪|dairy_egg|g|200|4.5|
rice|Rice|rice|大米|dry|g|2000|5.5|
noodles_egg|Egg noodles|egg noodles|黄面,mee|dry|g|500|2.2|
bee_hoon|Rice vermicelli|rice vermicelli|bee hoon,vermicelli|dry|g|400|1.8|
kway_teow|Flat rice noodles|flat rice noodles|kway teow|dry|g|500|2.4|
spaghetti|Spaghetti|spaghetti||dry|g|500|2.5|
bread|Bread|bread|吐司|dry|g|400|2.4|
flour|Flour|flour||dry|g|1000|2.0|
peanut|Peanut|peanut|groundnut|dry|g|200|2.5|
sesame_seed|Sesame seeds|sesame seeds|芝麻|dry|g|100|2.0|
lentil|Lentils|lentils|dal,红扁豆|dry|g|500|3.0|
chickpea|Chickpeas|chickpeas||dry|g|400|2.5|
soy_sauce|Soy sauce|soy sauce|生抽|seasoning|ml|500|2.8|1.2
dark_soy|Dark soy sauce|dark soy sauce||seasoning|ml|500|2.8|1.2
oyster_sauce|Oyster sauce|oyster sauce||seasoning|ml|510|3.2|1.2
fish_sauce|Fish sauce|fish sauce||seasoning|ml|300|2.5|1.2
shrimp_paste|Shrimp paste|shrimp paste|belacan,峇拉煎|seasoning|g|250|3.0|
sesame_oil|Sesame oil|sesame oil|香油|seasoning|ml|250|3.5|0.92
cooking_oil|Cooking oil|cooking oil|油|seasoning|ml|1000|4.5|0.92
salt|Salt|salt||seasoning|g|500|1.0|
sugar|Sugar|sugar||seasoning|g|1000|2.0|
pepper|Pepper|pepper|黑胡椒|seasoning|g|50|2.0|
chilli_sauce|Chilli sauce|chilli sauce||seasoning|ml|340|2.4|1.1
satay_sauce|Satay sauce|satay sauce|satay|seasoning|ml|250|3.5|1.1
curry_paste|Curry paste|curry paste||seasoning|g|230|2.8|
laksa_paste|Laksa paste|laksa paste||seasoning|g|185|3.2|
coconut_milk|Coconut milk|coconut milk|santan|seasoning|ml|400|2.0|1.0
chicken_stock|Chicken stock cube|chicken stock cube|高汤|seasoning|pcs|12|2.5|
tomato_paste|Tomato ketchup|tomato ketchup|ketchup|seasoning|ml|500|2.5|1.1
vinegar|Vinegar|vinegar|黑醋|seasoning|ml|500|2.0|1.0
curry_powder|Curry powder|curry powder||seasoning|g|100|2.0|
fried_shallot|Fried shallot|fried shallot||seasoning|g|100|2.2|
""".strip()

# id|zh|en|cuisine|minutes|tags|ingredient:qty,...   (quantities for 2 servings, default units)
# zh mirrors en (English dish name)
RECIPES = """
r001|Tomato Scrambled Eggs|Tomato Scrambled Eggs|chinese|15|rice,egg|tomato:300,egg:4,spring_onion:15,cooking_oil:15,salt:3,sugar:5,rice:200
r002|Garlic Choy Sum|Garlic Choy Sum|chinese|12|rice,veg|choy_sum:300,garlic:15,cooking_oil:15,soy_sauce:15,rice:200
r003|Mapo Tofu|Mapo Tofu|chinese|20|rice,tofu|tofu:400,minced_pork:100,chilli_sauce:20,garlic:10,soy_sauce:15,cooking_oil:15,spring_onion:15,rice:200
r004|Hainanese Chicken Rice|Hainanese Chicken Rice|singapore|45|rice,chicken|chicken_thigh:400,rice:200,ginger:20,garlic:15,cucumber:100,soy_sauce:15,sesame_oil:10,chicken_stock:1,chilli_sauce:20
r005|Egg Fried Rice|Egg Fried Rice|chinese|15|rice,egg|rice:200,egg:3,spring_onion:15,cooking_oil:15,soy_sauce:10,carrot:50
r006|Laksa|Laksa|singapore|30|noodle,soup|bee_hoon:200,laksa_paste:60,coconut_milk:200,prawn:100,bean_sprout:100,tau_kwa:100
r007|Chicken Curry|Chicken Curry|singapore|40|rice,curry,chicken|chicken_thigh:400,potato:200,onion:100,curry_paste:60,coconut_milk:200,rice:200
r008|Chicken Satay Rice|Chicken Satay Rice|singapore|35|rice,chicken|chicken_thigh:350,satay_sauce:80,cucumber:100,onion:50,rice:200,cooking_oil:10
r009|Hokkien Mee|Hokkien Mee|singapore|25|noodle,seafood|noodles_egg:300,prawn:100,squid:100,egg:2,cabbage:100,cooking_oil:15,soy_sauce:15,garlic:10
r010|Fried Bee Hoon|Fried Bee Hoon|singapore|20|noodle|bee_hoon:200,egg:2,cabbage:150,carrot:50,fish_cake:100,soy_sauce:15,cooking_oil:15
r011|Char Kway Teow|Char Kway Teow|singapore|20|noodle|kway_teow:300,egg:2,bean_sprout:100,fish_cake:100,dark_soy:15,soy_sauce:10,chilli_sauce:15,garlic:10,cooking_oil:20
r012|Bak Kut Teh|Bak Kut Teh|singapore|45|soup,pork,rice|pork_belly:350,garlic:30,pepper:5,soy_sauce:15,dark_soy:10,rice:200
r013|Vegetable Curry|Vegetable Curry|indian|30|rice,curry,veg|potato:200,carrot:100,pumpkin:200,curry_paste:50,coconut_milk:150,onion:80,rice:200
r014|Dal Soup|Dal Soup|indian|35|soup,veg|lentil:200,tomato:150,onion:80,garlic:10,curry_powder:10,cooking_oil:15,rice:150
r015|Chickpea Curry|Chickpea Curry|indian|30|curry,veg,rice|chickpea:250,tomato:200,onion:80,curry_powder:10,coconut_milk:100,rice:200
r016|Garlic Kangkong|Garlic Kangkong|chinese|10|veg,rice|kangkong:300,garlic:15,chilli:10,cooking_oil:15,soy_sauce:10,rice:200
r017|Sambal Eggplant|Sambal Eggplant|malay|25|veg,rice|eggplant:400,shrimp_paste:15,chilli:30,onion:50,garlic:10,cooking_oil:20,sugar:5,rice:200
r018|Nasi Lemak with Egg|Nasi Lemak with Egg|malay|30|rice,egg|rice:200,coconut_milk:150,egg:2,anchovy:30,peanut:30,cucumber:100,chilli_sauce:30
r019|Egg Noodle Soup|Egg Noodle Soup|chinese|15|noodle,soup|noodles_egg:250,bok_choy:150,egg:2,chicken_stock:1,spring_onion:10,soy_sauce:10,fried_shallot:10
r020|Fish Slice Porridge|Fish Slice Porridge|chinese|25|soup,fish|rice:100,fish_fillet:200,ginger:15,spring_onion:15,sesame_oil:5,pepper:2,salt:3
r021|Steamed Fish with Rice|Steamed Fish with Rice|chinese|20|fish,rice|fish_fillet:300,ginger:20,spring_onion:20,soy_sauce:20,cooking_oil:10,bok_choy:150,rice:200
r022|Ginger Scallion Chicken|Ginger Scallion Chicken|chinese|25|chicken,rice|chicken_thigh:350,ginger:30,spring_onion:30,soy_sauce:15,oyster_sauce:15,cooking_oil:15,rice:200
r023|Kung Pao Chicken|Kung Pao Chicken|chinese|25|chicken,rice|chicken_breast:300,peanut:50,chilli:20,cucumber:100,soy_sauce:15,vinegar:10,sugar:5,cooking_oil:15,rice:200
r024|Broccoli Chicken Stir-fry|Broccoli Chicken Stir-fry|chinese|18|chicken,rice|chicken_breast:300,broccoli:250,garlic:10,oyster_sauce:15,cooking_oil:15,rice:200
r025|Black Pepper Beef|Black Pepper Beef|chinese|20|beef,rice|beef_slices:250,onion:100,pepper:5,soy_sauce:15,oyster_sauce:10,cooking_oil:15,rice:200
r026|Minced Pork Eggplant|Minced Pork Eggplant|chinese|25|pork,rice|eggplant:350,minced_pork:150,garlic:10,soy_sauce:15,chilli_sauce:15,cooking_oil:20,rice:200
r027|Scallion Oil Noodles|Scallion Oil Noodles|chinese|15|noodle|noodles_egg:250,spring_onion:60,soy_sauce:20,dark_soy:10,cooking_oil:30,sugar:5
r028|Tomato Egg Noodles|Tomato Egg Noodles|chinese|15|noodle,egg|noodles_egg:250,tomato:250,egg:3,spring_onion:10,cooking_oil:10,salt:3
r029|Pan-seared Salmon|Pan-seared Salmon|western|20|fish,rice|salmon:300,broccoli:200,lemon:1,butter:15,salt:3,pepper:2,rice:200
r030|Spaghetti Bolognese|Spaghetti Bolognese|western|30|noodle,beef|spaghetti:200,minced_beef:200,tomato:200,onion:80,garlic:10,tomato_paste:40,cooking_oil:10
r031|Creamy Mushroom Pasta|Creamy Mushroom Pasta|western|20|noodle,veg|spaghetti:200,mushroom:200,milk:200,butter:20,cheese:40,garlic:10
r032|Egg Cheese Sandwich|Egg Cheese Sandwich|western|10|egg|bread:200,egg:3,cheese:40,butter:10,tomato:100,cucumber:80
r033|Veggie Omelette|Veggie Omelette|western|12|egg,veg|egg:5,onion:50,tomato:100,spinach:80,cooking_oil:10,salt:3,bread:150
r034|Fried Egg Rice Bowl|Fried Egg Rice Bowl|chinese|10|egg,rice|rice:200,egg:4,soy_sauce:15,spring_onion:10,cooking_oil:10,cucumber:100
r035|Tofu Vegetable Soup|Tofu Vegetable Soup|chinese|20|soup,tofu,veg|tofu:300,chinese_cabbage:200,mushroom:100,ginger:10,soy_sauce:10,sesame_oil:5,rice:150
r036|Braised Tofu|Braised Tofu|chinese|20|tofu,veg,rice|tofu:400,soy_sauce:20,dark_soy:10,garlic:10,spring_onion:15,cooking_oil:15,sugar:5,rice:200
r037|Kailan with Firm Tofu|Kailan with Firm Tofu|chinese|15|veg,rice|kailan:300,tau_kwa:150,garlic:10,soy_sauce:10,cooking_oil:15,rice:200
r038|Pumpkin Soup|Pumpkin Soup|western|30|soup,veg|pumpkin:400,onion:80,milk:200,butter:15,salt:3,bread:100
r039|Braised Chicken Potato|Braised Chicken Potato|chinese|40|chicken,rice|chicken_thigh:350,potato:300,carrot:100,soy_sauce:20,dark_soy:10,sugar:5,onion:50,rice:200
r040|Braised Pork Belly|Braised Pork Belly|chinese|60|pork,rice|pork_belly:400,soy_sauce:30,dark_soy:15,sugar:15,ginger:15,rice:200
r041|Poached Prawns|Poached Prawns|chinese|15|seafood,rice|prawn:250,ginger:15,soy_sauce:15,choy_sum:200,rice:200
r042|Garlic Prawns|Garlic Prawns|chinese|15|seafood,rice|prawn:250,garlic:30,butter:15,chilli:10,bok_choy:150,rice:200
r043|Fish Curry|Fish Curry|singapore|30|fish,curry,rice|fish_fillet:300,curry_paste:50,coconut_milk:200,okra:150,tomato:100,rice:200
r044|Spicy Squid|Spicy Squid|chinese|20|seafood,rice|squid:300,chilli:20,garlic:10,onion:60,vinegar:10,soy_sauce:10,cooking_oil:15,rice:200
r045|Ikan Bilis Fried Rice|Ikan Bilis Fried Rice|malay|15|rice,fish|rice:200,anchovy:30,egg:2,long_bean:100,chilli:10,cooking_oil:15,soy_sauce:10
r046|Dried Shrimp Cabbage|Dried Shrimp Cabbage|chinese|15|veg,rice|cabbage:350,dried_shrimp:20,garlic:10,cooking_oil:15,soy_sauce:10,rice:200
r047|Fish Sauce Chicken Wings|Fish Sauce Chicken Wings|thai|40|chicken,rice|chicken_wings:450,fish_sauce:20,sugar:10,garlic:15,rice:200
r048|Pad Thai Style Noodles|Pad Thai Style Noodles|thai|25|noodle|kway_teow:300,egg:2,tau_kwa:100,bean_sprout:100,peanut:30,fish_sauce:15,sugar:10,cooking_oil:15,lemon:1
r049|Lemon Chicken Salad|Lemon Chicken Salad|western|15|chicken|chicken_breast:250,cucumber:150,tomato:150,lemon:1,cooking_oil:10,salt:3,bread:100
r050|Vegetable Mee|Vegetable Mee|chinese|18|noodle,veg|noodles_egg:250,cabbage:150,carrot:80,bean_sprout:80,soy_sauce:15,cooking_oil:15,garlic:10
r051|Fishcake Bee Hoon Soup|Fishcake Bee Hoon Soup|singapore|20|noodle,soup|bee_hoon:200,fish_cake:150,choy_sum:100,chicken_stock:1,ginger:10,pepper:2
r052|Steamed Egg with Pork|Steamed Egg with Pork|chinese|20|egg,pork,rice|egg:4,minced_pork:100,soy_sauce:10,spring_onion:10,sesame_oil:5,rice:200
r053|Spinach Egg Stir-fry|Spinach Egg Stir-fry|chinese|10|egg,veg,rice|spinach:250,egg:3,garlic:10,cooking_oil:15,salt:3,rice:200
r054|Corn Egg Soup|Corn Egg Soup|chinese|15|soup,egg|corn:2,egg:2,spring_onion:10,sesame_oil:5,salt:3,rice:150
r055|Chicken Mushroom Porridge|Chicken Mushroom Porridge|chinese|35|soup,chicken|rice:120,chicken_breast:200,mushroom:100,ginger:15,spring_onion:15,soy_sauce:10,sesame_oil:5
r056|Potato Onion Omelette|Potato Onion Omelette|western|25|egg,veg|potato:300,onion:100,egg:4,cooking_oil:20,salt:3,bread:100
r057|Beef Scallion Rice|Beef Scallion Rice|chinese|18|beef,rice|beef_slices:250,spring_onion:60,onion:80,soy_sauce:15,cooking_oil:15,sugar:3,rice:200
r058|Teriyaki Chicken Rice|Teriyaki Chicken Rice|japanese|25|chicken,rice|chicken_thigh:350,soy_sauce:30,sugar:15,ginger:10,broccoli:150,rice:200,cooking_oil:10
r059|Oyakodon|Oyakodon|japanese|20|egg,chicken,rice|chicken_thigh:250,egg:4,onion:100,soy_sauce:25,sugar:10,rice:200
r060|Bean Sprout Omelette|Bean Sprout Omelette|chinese|12|egg,veg,rice|bean_sprout:250,egg:3,garlic:10,cooking_oil:15,soy_sauce:10,rice:200
r061|Cucumber Cold Noodles|Cucumber Cold Noodles|chinese|15|noodle,veg|noodles_egg:250,cucumber:250,sesame_oil:10,soy_sauce:20,vinegar:15,garlic:10,sesame_seed:10
r062|Onion Eggs|Onion Eggs|chinese|10|egg,veg,rice|onion:250,egg:4,soy_sauce:10,cooking_oil:15,rice:200
r063|Lemongrass Chicken|Lemongrass Chicken|thai|30|chicken,rice|chicken_thigh:350,lemongrass:30,fish_sauce:15,chilli:10,garlic:10,rice:200
r064|Tofu Scramble|Tofu Scramble|chinese|12|egg,tofu,rice|tofu:300,egg:3,spring_onion:15,soy_sauce:10,cooking_oil:15,rice:200
r065|Garlic Long Beans|Garlic Long Beans|chinese|12|veg,rice|long_bean:300,garlic:15,soy_sauce:10,cooking_oil:15,chilli:10,rice:200
""".strip()

# ingredient -> [(category, level, evidence)]
ALLERGEN_SRC = {
    "peanut": [("peanut", "confirmed", "peanut is the allergen itself")],
    "satay_sauce": [("peanut", "confirmed", "satay sauce contains peanut")],
    "fried_shallot": [("peanut", "unconfirmed", "shared production line, unverified")],
    "curry_paste": [("tree_nut", "unconfirmed", "some curry pastes contain cashew/almond, check label")],
    "laksa_paste": [("crustacean", "confirmed", "laksa paste contains shrimp paste (belacan)")],
    "shrimp_paste": [("crustacean", "confirmed", "shrimp paste is made from shrimp")],
    "prawn": [("crustacean", "confirmed", "prawn is a crustacean")],
    "dried_shrimp": [("crustacean", "confirmed", "dried shrimp is a crustacean")],
    "fish_sauce": [("fish", "confirmed", "fish sauce is made from fish"),
                   ("crustacean", "unconfirmed", "may share production line with shrimp products")],
    "oyster_sauce": [("wheat", "unconfirmed", "some brands use wheat as thickener")],
    "soy_sauce": [("soy", "confirmed", "soy sauce is made from soybean"),
                  ("wheat", "confirmed", "soy sauce is brewed with wheat")],
    "dark_soy": [("soy", "confirmed", "dark soy sauce is made from soybean"),
                 ("wheat", "confirmed", "dark soy sauce is brewed with wheat")],
    "tofu": [("soy", "confirmed", "tofu is made from soybean")],
    "tau_kwa": [("soy", "confirmed", "firm tofu is made from soybean")],
    "noodles_egg": [("wheat", "confirmed", "egg noodles are wheat based"),
                    ("egg", "confirmed", "egg noodles contain egg")],
    "spaghetti": [("wheat", "confirmed", "pasta is wheat based")],
    "bread": [("wheat", "confirmed", "bread is wheat based"),
              ("milk", "unconfirmed", "many breads contain milk powder")],
    "flour": [("wheat", "confirmed", "wheat flour")],
    "egg": [("egg", "confirmed", "egg is the allergen itself")],
    "milk": [("milk", "confirmed", "milk is the allergen itself")],
    "butter": [("milk", "confirmed", "butter is a dairy product")],
    "cheese": [("milk", "confirmed", "cheese is a dairy product")],
    "fish_fillet": [("fish", "confirmed", "fish")],
    "salmon": [("fish", "confirmed", "fish")],
    "anchovy": [("fish", "confirmed", "anchovy is a fish")],
    "fish_cake": [("fish", "confirmed", "fish cake is made from fish"),
                  ("wheat", "unconfirmed", "fish cakes often contain wheat starch")],
    "sesame_oil": [("sesame", "confirmed", "sesame oil")],
    "sesame_seed": [("sesame", "confirmed", "sesame seeds")],
}

# non-vegetarian even though the category looks harmless
ANIMAL_INGREDIENTS = {"oyster_sauce", "fish_sauce", "shrimp_paste", "chicken_stock"}
NONVEG_CATEGORIES = {"meat", "seafood"}


def _price_level(cost_per_serving: float) -> int:
    return 1 if cost_per_serving < 1.6 else 2 if cost_per_serving < 3.0 else 3


def _join_names(names: list[str]) -> str:
    """Readable list for a step: 'a, b, c and d'."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def build() -> None:
    ingredients, prices = [], []
    ing_by_id = {}
    for line in INGREDIENTS.splitlines():
        iid, zh, en, aliases, cat, unit, pack_qty, price, density = line.split("|")
        ing = {
            "id": iid, "name_zh": zh, "name_en": en,
            "aliases_zh": [a for a in aliases.split(",") if a and re.search(r"[一-鿿]", a)],
            "aliases_en": [a for a in aliases.split(",") if a and not re.search(r"[一-鿿]", a)],
            "category": cat, "default_unit": unit,
        }
        if density:
            ing["density"] = float(density)
        ingredients.append(ing)
        ing_by_id[iid] = ing
        if price:
            prices.append({
                "ingredient_id": iid, "pack_qty": float(pack_qty), "pack_unit": unit,
                "price": float(price), "store": "NTUC FairPrice (sample)",
                "updated_at": UPDATED_AT, "is_estimate": False,
            })

    allergen_map, n = {}, 0
    for iid, entries in ALLERGEN_SRC.items():
        assert iid in ing_by_id, iid
        rows = []
        for cat, level, evidence in entries:
            n += 1
            rows.append({"category": cat, "level": level, "evidence": f"{evidence} (mapping#A{n:02d})",
                         "source": "common product labelling; verify package"})
        allergen_map[iid] = rows

    price_by_id = {p["ingredient_id"]: p for p in prices}
    recipes = []
    for line in RECIPES.splitlines():
        rid, zh, en, cuisine, minutes, tags, ings = line.split("|")
        items = []
        for part in ings.split(","):
            iid, qty = part.split(":")
            assert iid in ing_by_id, (rid, iid)
            items.append({"id": iid, "qty": float(qty), "unit": ing_by_id[iid]["default_unit"]})
        # allergen levels per category (strongest wins)
        levels: dict[str, str] = {}
        for it in items:
            for row in allergen_map.get(it["id"], []):
                if levels.get(row["category"]) != "confirmed":
                    levels[row["category"]] = row["level"]
        nonveg = any(ing_by_id[i["id"]]["category"] in NONVEG_CATEGORIES or i["id"] in ANIMAL_INGREDIENTS
                     for i in items)
        tag_list = [t for t in tags.split(",") if t]
        if int(minutes) <= 20:
            tag_list.append("quick")
        if not nonveg:
            tag_list.append("vegetarian")
        # cost per serving on consumption basis
        cost = 0.0
        for it in items:
            p = price_by_id.get(it["id"])
            if p:
                cost += it["qty"] / p["pack_qty"] * p["price"]
        cost_level = _price_level(cost / 2)
        recipes.append({
            "id": rid, "name_zh": zh, "name_en": en, "cuisine": cuisine, "servings": 2,
            "minutes": int(minutes), "difficulty": "easy" if int(minutes) <= 25 else "medium",
            "tags": sorted(set(tag_list)), "ingredients": items,
            "steps": [f"Prep the ingredients: {_join_names([ing_by_id[i['id']]['name_en'] for i in items[:4]])}",
                      f"Cook {en} the usual way for ~{minutes} minutes",
                      "Plate and serve hot"],
            "allergens": sorted(levels), "allergen_levels": levels, "cost_level": cost_level,
            "source": "self-compiled home-style recipe (no copyrighted text)",
        })

    meta = {"version": VERSION, "updated_at": UPDATED_AT}
    out = {
        "ingredients.json": {**meta, "items": ingredients},
        "prices.json": {**meta, "items": prices},
        "allergen_map.json": {**meta, "categories": ["peanut", "tree_nut", "milk", "egg", "wheat", "soy",
                                                      "fish", "crustacean", "sesame"], "map": allergen_map},
        "recipes.json": {**meta, "items": recipes},
    }
    existing = HERE / "prices.json"
    if existing.exists() and json.loads(existing.read_text(encoding="utf-8")).get("source") == "fairprice" \
            and "--force-prices" not in __import__("sys").argv:
        out.pop("prices.json")                       # keep real FairPrice prices (see fetch_fairprice.py)
        print("prices.json holds FairPrice data - kept (use --force-prices to regenerate sample prices)")
    for name, payload in out.items():
        (HERE / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ingredients={len(ingredients)} prices={len(prices)} recipes={len(recipes)} "
          f"allergen_rows={n}")


if __name__ == "__main__":
    build()
