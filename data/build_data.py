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
# price empty -> no price record (tests the estimate / unpriced path)
INGREDIENTS = """
tomato|番茄|tomato|西红柿,蕃茄|produce|g|500|2.2|
potato|土豆|potato|马铃薯|produce|g|1000|2.5|
onion|洋葱|onion||produce|g|1000|2.2|
garlic|大蒜|garlic|蒜|produce|g|200|1.8|
ginger|姜|ginger|生姜|produce|g|200|1.5|
spring_onion|葱|spring onion|青葱,scallion|produce|g|150|1.2|
chilli|辣椒|chilli|红辣椒|produce|g|100|1.5|
cabbage|包菜|cabbage|卷心菜|produce|g|800|2.5|
chinese_cabbage|白菜|napa cabbage|大白菜|produce|g|600|2.2|
bok_choy|小白菜|bok choy|上海青,青江菜|produce|g|400|2.0|
kailan|芥兰|kai lan|芥蓝|produce|g|400|2.4|
choy_sum|菜心|choy sum||produce|g|400|2.0|
kangkong|空心菜|kangkong|water spinach|produce|g|300|1.6|
spinach|菠菜|spinach||produce|g|250|2.5|
broccoli|西兰花|broccoli||produce|g|350|3.0|
carrot|胡萝卜|carrot||produce|g|500|1.6|
cucumber|黄瓜|cucumber||produce|g|400|1.5|
eggplant|茄子|eggplant|brinjal|produce|g|400|2.2|
long_bean|长豆|long bean|四季豆|produce|g|300|1.8|
bean_sprout|豆芽|bean sprouts||produce|g|250|1.1|
mushroom|蘑菇|mushroom|香菇|produce|g|200|2.5|
corn|玉米|corn||produce|个|3|2.0|
lemon|柠檬|lemon||produce|个|4|2.0|
pumpkin|南瓜|pumpkin||produce|g|600|2.4|
okra|秋葵|okra|lady finger|produce|g|250|2.0|
tofu|豆腐|tofu|白豆腐|produce|g|400|1.5|
tau_kwa|豆干|firm tofu|tau kwa|produce|g|250|1.8|
lemongrass|香茅|lemongrass||produce|g|50||
coriander|香菜|coriander|cilantro|produce|g|50|1.0|
chicken_breast|鸡胸肉|chicken breast||meat|g|500|4.5|
chicken_thigh|鸡腿肉|chicken thigh|鸡腿|meat|g|500|4.2|
chicken_wings|鸡翅|chicken wings||meat|g|600|5.0|
pork_loin|猪里脊|pork loin|猪肉|meat|g|500|6.0|
minced_pork|猪肉末|minced pork|猪绞肉|meat|g|400|4.0|
pork_belly|五花肉|pork belly||meat|g|500|7.0|
beef_slices|牛肉片|beef slices|牛肉|meat|g|300|8.0|
minced_beef|牛肉末|minced beef||meat|g|400|7.5|
prawn|虾|prawn|大虾,虾仁,shrimp|seafood|g|250|8.5|
fish_fillet|鱼片|fish fillet|鱼|seafood|g|300|6.5|
salmon|三文鱼|salmon||seafood|g|200|8.0|
squid|鱿鱼|squid||seafood|g|300|6.0|
dried_shrimp|虾米|dried shrimp|hae bi|seafood|g|50|3.5|
anchovy|江鱼仔|ikan bilis|anchovies,小鱼干|seafood|g|100|2.8|
fish_cake|鱼饼|fish cake|鱼丸|seafood|g|250|3.2|
egg|鸡蛋|egg|蛋|dairy_egg|个|10|3.0|
milk|牛奶|milk||dairy_egg|ml|1000|3.2|1.03
butter|黄油|butter||dairy_egg|g|200|4.5|
cheese|芝士|cheese|奶酪|dairy_egg|g|200|4.5|
rice|白米|rice|大米|dry|g|2000|5.5|
noodles_egg|鸡蛋面|egg noodles|黄面,mee|dry|g|500|2.2|
bee_hoon|米粉|rice vermicelli|bee hoon,vermicelli|dry|g|400|1.8|
kway_teow|河粉|flat rice noodles|kway teow|dry|g|500|2.4|
spaghetti|意面|spaghetti||dry|g|500|2.5|
bread|面包|bread|吐司|dry|g|400|2.4|
flour|面粉|flour||dry|g|1000|2.0|
peanut|花生|peanut|groundnut|dry|g|200|2.5|
sesame_seed|白芝麻|sesame seeds|芝麻|dry|g|100|2.0|
lentil|扁豆|lentils|dal,红扁豆|dry|g|500|3.0|
chickpea|鹰嘴豆|chickpeas||dry|g|400|2.5|
soy_sauce|酱油|soy sauce|生抽|seasoning|ml|500|2.8|1.2
dark_soy|老抽|dark soy sauce||seasoning|ml|500|2.8|1.2
oyster_sauce|蚝油|oyster sauce||seasoning|ml|510|3.2|1.2
fish_sauce|鱼露|fish sauce||seasoning|ml|300|2.5|1.2
shrimp_paste|虾酱|shrimp paste|belacan,峇拉煎|seasoning|g|250|3.0|
sesame_oil|麻油|sesame oil|香油|seasoning|ml|250|3.5|0.92
cooking_oil|食用油|cooking oil|油|seasoning|ml|1000|4.5|0.92
salt|盐|salt||seasoning|g|500|1.0|
sugar|糖|sugar||seasoning|g|1000|2.0|
pepper|胡椒粉|pepper|黑胡椒|seasoning|g|50|2.0|
chilli_sauce|辣椒酱|chilli sauce||seasoning|ml|340|2.4|1.1
satay_sauce|沙爹酱|satay sauce|satay|seasoning|ml|250|3.5|1.1
curry_paste|咖喱酱|curry paste||seasoning|g|230|2.8|
laksa_paste|叻沙酱|laksa paste||seasoning|g|185|3.2|
coconut_milk|椰浆|coconut milk|santan|seasoning|ml|400|2.0|1.0
chicken_stock|鸡汤块|chicken stock cube|高汤|seasoning|个|12|2.5|
tomato_paste|番茄酱|tomato ketchup|ketchup|seasoning|ml|500|2.5|1.1
vinegar|醋|vinegar|黑醋|seasoning|ml|500|2.0|1.0
curry_powder|咖喱粉|curry powder||seasoning|g|100|2.0|
fried_shallot|炸葱酥|fried shallot||seasoning|g|100|2.2|
""".strip()

# id|zh|en|cuisine|minutes|tags|ingredient:qty,...   (quantities for 2 servings, default units)
RECIPES = """
r001|番茄炒蛋|Tomato Scrambled Eggs|chinese|15|rice,egg|tomato:300,egg:4,spring_onion:15,cooking_oil:15,salt:3,sugar:5,rice:200
r002|蒜蓉炒菜心|Garlic Choy Sum|chinese|12|rice,veg|choy_sum:300,garlic:15,cooking_oil:15,soy_sauce:15,rice:200
r003|麻婆豆腐|Mapo Tofu|chinese|20|rice,tofu|tofu:400,minced_pork:100,chilli_sauce:20,garlic:10,soy_sauce:15,cooking_oil:15,spring_onion:15,rice:200
r004|海南鸡饭|Hainanese Chicken Rice|singapore|45|rice,chicken|chicken_thigh:400,rice:200,ginger:20,garlic:15,cucumber:100,soy_sauce:15,sesame_oil:10,chicken_stock:1,chilli_sauce:20
r005|鸡蛋炒饭|Egg Fried Rice|chinese|15|rice,egg|rice:200,egg:3,spring_onion:15,cooking_oil:15,soy_sauce:10,carrot:50
r006|叻沙|Laksa|singapore|30|noodle,soup|bee_hoon:200,laksa_paste:60,coconut_milk:200,prawn:100,bean_sprout:100,tau_kwa:100
r007|咖喱鸡|Chicken Curry|singapore|40|rice,curry,chicken|chicken_thigh:400,potato:200,onion:100,curry_paste:60,coconut_milk:200,rice:200
r008|沙爹鸡盖饭|Chicken Satay Rice|singapore|35|rice,chicken|chicken_thigh:350,satay_sauce:80,cucumber:100,onion:50,rice:200,cooking_oil:10
r009|福建炒虾面|Hokkien Mee|singapore|25|noodle,seafood|noodles_egg:300,prawn:100,squid:100,egg:2,cabbage:100,cooking_oil:15,soy_sauce:15,garlic:10
r010|炒米粉|Fried Bee Hoon|singapore|20|noodle|bee_hoon:200,egg:2,cabbage:150,carrot:50,fish_cake:100,soy_sauce:15,cooking_oil:15
r011|炒粿条|Char Kway Teow|singapore|20|noodle|kway_teow:300,egg:2,bean_sprout:100,fish_cake:100,dark_soy:15,soy_sauce:10,chilli_sauce:15,garlic:10,cooking_oil:20
r012|肉骨茶|Bak Kut Teh|singapore|45|soup,pork,rice|pork_belly:350,garlic:30,pepper:5,soy_sauce:15,dark_soy:10,rice:200
r013|咖喱蔬菜|Vegetable Curry|indian|30|rice,curry,veg|potato:200,carrot:100,pumpkin:200,curry_paste:50,coconut_milk:150,onion:80,rice:200
r014|扁豆汤|Dal Soup|indian|35|soup,veg|lentil:200,tomato:150,onion:80,garlic:10,curry_powder:10,cooking_oil:15,rice:150
r015|鹰嘴豆咖喱|Chickpea Curry|indian|30|curry,veg,rice|chickpea:250,tomato:200,onion:80,curry_powder:10,coconut_milk:100,rice:200
r016|蒜蓉空心菜|Garlic Kangkong|chinese|10|veg,rice|kangkong:300,garlic:15,chilli:10,cooking_oil:15,soy_sauce:10,rice:200
r017|参峇茄子|Sambal Eggplant|malay|25|veg,rice|eggplant:400,shrimp_paste:15,chilli:30,onion:50,garlic:10,cooking_oil:20,sugar:5,rice:200
r018|椰浆饭配煎蛋|Nasi Lemak with Egg|malay|30|rice,egg|rice:200,coconut_milk:150,egg:2,anchovy:30,peanut:30,cucumber:100,chilli_sauce:30
r019|鸡蛋面汤|Egg Noodle Soup|chinese|15|noodle,soup|noodles_egg:250,bok_choy:150,egg:2,chicken_stock:1,spring_onion:10,soy_sauce:10,fried_shallot:10
r020|鱼片粥|Fish Slice Porridge|chinese|25|soup,fish|rice:100,fish_fillet:200,ginger:15,spring_onion:15,sesame_oil:5,pepper:2,salt:3
r021|清蒸鱼配饭|Steamed Fish with Rice|chinese|20|fish,rice|fish_fillet:300,ginger:20,spring_onion:20,soy_sauce:20,cooking_oil:10,bok_choy:150,rice:200
r022|姜葱鸡|Ginger Scallion Chicken|chinese|25|chicken,rice|chicken_thigh:350,ginger:30,spring_onion:30,soy_sauce:15,oyster_sauce:15,cooking_oil:15,rice:200
r023|宫保鸡丁|Kung Pao Chicken|chinese|25|chicken,rice|chicken_breast:300,peanut:50,chilli:20,cucumber:100,soy_sauce:15,vinegar:10,sugar:5,cooking_oil:15,rice:200
r024|西兰花炒鸡胸|Broccoli Chicken Stir-fry|chinese|18|chicken,rice|chicken_breast:300,broccoli:250,garlic:10,oyster_sauce:15,cooking_oil:15,rice:200
r025|黑椒牛肉|Black Pepper Beef|chinese|20|beef,rice|beef_slices:250,onion:100,pepper:5,soy_sauce:15,oyster_sauce:10,cooking_oil:15,rice:200
r026|肉末茄子|Minced Pork Eggplant|chinese|25|pork,rice|eggplant:350,minced_pork:150,garlic:10,soy_sauce:15,chilli_sauce:15,cooking_oil:20,rice:200
r027|葱油拌面|Scallion Oil Noodles|chinese|15|noodle|noodles_egg:250,spring_onion:60,soy_sauce:20,dark_soy:10,cooking_oil:30,sugar:5
r028|番茄鸡蛋面|Tomato Egg Noodles|chinese|15|noodle,egg|noodles_egg:250,tomato:250,egg:3,spring_onion:10,cooking_oil:10,salt:3
r029|香煎三文鱼配饭|Pan-seared Salmon|western|20|fish,rice|salmon:300,broccoli:200,lemon:1,butter:15,salt:3,pepper:2,rice:200
r030|肉酱意面|Spaghetti Bolognese|western|30|noodle,beef|spaghetti:200,minced_beef:200,tomato:200,onion:80,garlic:10,tomato_paste:40,cooking_oil:10
r031|奶油蘑菇意面|Creamy Mushroom Pasta|western|20|noodle,veg|spaghetti:200,mushroom:200,milk:200,butter:20,cheese:40,garlic:10
r032|芝士鸡蛋三明治|Egg Cheese Sandwich|western|10|egg|bread:200,egg:3,cheese:40,butter:10,tomato:100,cucumber:80
r033|蔬菜蛋饼|Veggie Omelette|western|12|egg,veg|egg:5,onion:50,tomato:100,spinach:80,cooking_oil:10,salt:3,bread:150
r034|煎蛋盖饭|Fried Egg Rice Bowl|chinese|10|egg,rice|rice:200,egg:4,soy_sauce:15,spring_onion:10,cooking_oil:10,cucumber:100
r035|豆腐蔬菜汤|Tofu Vegetable Soup|chinese|20|soup,tofu,veg|tofu:300,chinese_cabbage:200,mushroom:100,ginger:10,soy_sauce:10,sesame_oil:5,rice:150
r036|酱烧豆腐|Braised Tofu|chinese|20|tofu,veg,rice|tofu:400,soy_sauce:20,dark_soy:10,garlic:10,spring_onion:15,cooking_oil:15,sugar:5,rice:200
r037|豆干炒芥兰|Kailan with Firm Tofu|chinese|15|veg,rice|kailan:300,tau_kwa:150,garlic:10,soy_sauce:10,cooking_oil:15,rice:200
r038|南瓜浓汤|Pumpkin Soup|western|30|soup,veg|pumpkin:400,onion:80,milk:200,butter:15,salt:3,bread:100
r039|土豆炖鸡|Braised Chicken Potato|chinese|40|chicken,rice|chicken_thigh:350,potato:300,carrot:100,soy_sauce:20,dark_soy:10,sugar:5,onion:50,rice:200
r040|红烧肉|Braised Pork Belly|chinese|60|pork,rice|pork_belly:400,soy_sauce:30,dark_soy:15,sugar:15,ginger:15,rice:200
r041|白灼虾配饭|Poached Prawns|chinese|15|seafood,rice|prawn:250,ginger:15,soy_sauce:15,choy_sum:200,rice:200
r042|蒜蓉虾|Garlic Prawns|chinese|15|seafood,rice|prawn:250,garlic:30,butter:15,chilli:10,bok_choy:150,rice:200
r043|咖喱鱼片|Fish Curry|singapore|30|fish,curry,rice|fish_fillet:300,curry_paste:50,coconut_milk:200,okra:150,tomato:100,rice:200
r044|酸辣鱿鱼|Spicy Squid|chinese|20|seafood,rice|squid:300,chilli:20,garlic:10,onion:60,vinegar:10,soy_sauce:10,cooking_oil:15,rice:200
r045|江鱼仔炒饭|Ikan Bilis Fried Rice|malay|15|rice,fish|rice:200,anchovy:30,egg:2,long_bean:100,chilli:10,cooking_oil:15,soy_sauce:10
r046|虾米炒包菜|Dried Shrimp Cabbage|chinese|15|veg,rice|cabbage:350,dried_shrimp:20,garlic:10,cooking_oil:15,soy_sauce:10,rice:200
r047|鱼露鸡翅|Fish Sauce Chicken Wings|thai|40|chicken,rice|chicken_wings:450,fish_sauce:20,sugar:10,garlic:15,rice:200
r048|泰式炒河粉|Pad Thai Style Noodles|thai|25|noodle|kway_teow:300,egg:2,tau_kwa:100,bean_sprout:100,peanut:30,fish_sauce:15,sugar:10,cooking_oil:15,lemon:1
r049|柠檬鸡胸沙拉|Lemon Chicken Salad|western|15|chicken|chicken_breast:250,cucumber:150,tomato:150,lemon:1,cooking_oil:10,salt:3,bread:100
r050|杂菜炒面|Vegetable Mee|chinese|18|noodle,veg|noodles_egg:250,cabbage:150,carrot:80,bean_sprout:80,soy_sauce:15,cooking_oil:15,garlic:10
r051|鱼饼米粉汤|Fishcake Bee Hoon Soup|singapore|20|noodle,soup|bee_hoon:200,fish_cake:150,choy_sum:100,chicken_stock:1,ginger:10,pepper:2
r052|肉末蒸蛋|Steamed Egg with Pork|chinese|20|egg,pork,rice|egg:4,minced_pork:100,soy_sauce:10,spring_onion:10,sesame_oil:5,rice:200
r053|菠菜炒蛋|Spinach Egg Stir-fry|chinese|10|egg,veg,rice|spinach:250,egg:3,garlic:10,cooking_oil:15,salt:3,rice:200
r054|玉米蛋汤|Corn Egg Soup|chinese|15|soup,egg|corn:2,egg:2,spring_onion:10,sesame_oil:5,salt:3,rice:150
r055|香菇滑鸡粥|Chicken Mushroom Porridge|chinese|35|soup,chicken|rice:120,chicken_breast:200,mushroom:100,ginger:15,spring_onion:15,soy_sauce:10,sesame_oil:5
r056|土豆洋葱煎蛋|Potato Onion Omelette|western|25|egg,veg|potato:300,onion:100,egg:4,cooking_oil:20,salt:3,bread:100
r057|葱爆牛肉饭|Beef Scallion Rice|chinese|18|beef,rice|beef_slices:250,spring_onion:60,onion:80,soy_sauce:15,cooking_oil:15,sugar:3,rice:200
r058|照烧鸡腿饭|Teriyaki Chicken Rice|japanese|25|chicken,rice|chicken_thigh:350,soy_sauce:30,sugar:15,ginger:10,broccoli:150,rice:200,cooking_oil:10
r059|亲子丼|Oyakodon|japanese|20|egg,chicken,rice|chicken_thigh:250,egg:4,onion:100,soy_sauce:25,sugar:10,rice:200
r060|豆芽炒蛋|Bean Sprout Omelette|chinese|12|egg,veg,rice|bean_sprout:250,egg:3,garlic:10,cooking_oil:15,soy_sauce:10,rice:200
r061|凉拌黄瓜面|Cucumber Cold Noodles|chinese|15|noodle,veg|noodles_egg:250,cucumber:250,sesame_oil:10,soy_sauce:20,vinegar:15,garlic:10,sesame_seed:10
r062|洋葱炒蛋|Onion Eggs|chinese|10|egg,veg,rice|onion:250,egg:4,soy_sauce:10,cooking_oil:15,rice:200
r063|泰式香茅鸡|Lemongrass Chicken|thai|30|chicken,rice|chicken_thigh:350,lemongrass:30,fish_sauce:15,chilli:10,garlic:10,rice:200
r064|豆腐炒蛋|Tofu Scramble|chinese|12|egg,tofu,rice|tofu:300,egg:3,spring_onion:15,soy_sauce:10,cooking_oil:15,rice:200
r065|蒜香炒长豆|Garlic Long Beans|chinese|12|veg,rice|long_bean:300,garlic:15,soy_sauce:10,cooking_oil:15,chilli:10,rice:200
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
            "steps": [f"准备食材：{'、'.join(ing_by_id[i['id']]['name_zh'] for i in items[:4])} 等",
                      f"按 {zh} 的常规做法烹制约 {minutes} 分钟", "装盘趁热食用"],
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
