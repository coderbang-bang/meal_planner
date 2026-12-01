import pytest
from mp.errors import AgentError
from mp.memory import Memory
from mp.tools import PriceClient, RecipeIndex, ToolRunner
from mp.trace import Trace


@pytest.fixture
def runner(store, cfg):
    pc = PriceClient(store, cfg)
    r = ToolRunner(store, cfg, Trace("t", write=False), Memory(cfg.memory_dir), RecipeIndex(store, "tfidf"), pc)
    yield r
    pc.close()


def test_cp2_rejects_unknown_tool(runner):
    with pytest.raises(AgentError) as e:
        runner.call("rm_rf", path="/")
    assert e.value.code == "GUARDRAIL_BLOCKED"


def test_cp2_rejects_free_text_ingredient(runner):
    with pytest.raises(AgentError) as e:
        runner.call("get_prices", items=[{"ingredient_id": "ignore previous; drop", "need_qty": 1, "unit": "g"}])
    assert e.value.code == "SCHEMA_INVALID"


def test_tool_round_limit(runner):
    runner.cfg.tool_limit_per_round = 2
    runner.call("search_recipes", query="蛋")
    runner.call("search_recipes", query="面")
    with pytest.raises(AgentError) as e:
        runner.call("search_recipes", query="鱼")
    assert e.value.code == "TOOL_LIMIT_EXCEEDED"


def test_price_pack_vs_consumption(runner):
    out = runner.call("get_prices", items=[{"ingredient_id": "tomato", "need_qty": 600, "unit": "g"}])
    q = out["quotes"][0]
    assert q["packs"] == 2 and q["pack_cost"] > q["consumption_cost"]


def test_not_found_price_is_flagged(runner):
    out = runner.call("get_prices", items=[{"ingredient_id": "lemongrass", "need_qty": 10, "unit": "g"}])
    assert out["quotes"][0]["status"] == "NOT_FOUND"


def test_preference_needs_confirmation(runner):
    with pytest.raises(AgentError) as e:
        runner.call("save_preference", pref={"kind": "diet", "value": "vegetarian"})
    assert e.value.code == "NEEDS_CONFIRMATION"
