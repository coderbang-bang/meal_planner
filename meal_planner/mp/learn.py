"""Learn stage (PRD 8): few-shot retrieval and reflection prompts. All memory is external; no fine-tuning."""
from __future__ import annotations

# 12 curated examples. They demonstrate *how to compose and justify* - deliberately free of concrete numbers.
FEWSHOT: list[dict] = [
    {"tags": {"budget": "tight", "diet": "none", "meals": 2},
     "text": "预算紧时，优先蛋、豆腐、时蔬类菜；把昂贵蛋白分散到少数几餐，并让相邻两餐共用食材以减少整包采购。"},
    {"tags": {"budget": "tight", "diet": "vegetarian", "meals": 2},
     "text": "素食且预算紧：用豆腐、豆干、鸡蛋和扁豆做蛋白，主食在面、米粉、米饭之间轮换，避免连续两餐同类。"},
    {"tags": {"budget": "normal", "diet": "none", "meals": 2},
     "text": "预算正常：每周安排 2-3 道鱼或虾，其余以鸡、猪、蛋类为主；工作日晚餐优先快手菜。"},
    {"tags": {"budget": "loose", "diet": "none", "meals": 2},
     "text": "预算宽松：可加入三文鱼、牛肉等更贵的蛋白，但仍保证每天至少一餐为 20 分钟内的快手菜。"},
    {"tags": {"budget": "normal", "diet": "vegetarian", "meals": 2},
     "text": "素食：咖喱、豆腐汤、炒蛋类轮换，注意不要连续两天使用同一种主要蔬菜。"},
    {"tags": {"budget": "tight", "diet": "none", "meals": 3},
     "text": "每日三餐且预算紧：早餐用蛋/面包类快手菜，午晚餐用米饭或面条类，减少需要整包采购的小众调料。"},
    {"tags": {"budget": "normal", "diet": "none", "meals": 1},
     "text": "每天一餐：每道菜的食材尽量与下一道重叠，如鸡腿肉与土豆，减少浪费。"},
    {"tags": {"budget": "loose", "diet": "vegetarian", "meals": 2},
     "text": "素食且预算宽松：加入蘑菇意面、南瓜汤等奶制品菜，同时标注奶制品以便过敏核对。"},
    {"tags": {"budget": "none", "diet": "none", "meals": 2},
     "text": "未设预算：以口味多样为主，同一菜系不连续超过两餐，仍需在报告里给出总价与包装浪费。"},
    {"tags": {"budget": "tight", "diet": "none", "meals": 1},
     "text": "每天一餐且预算紧：选择同一主食的不同做法，把荤菜餐次限制在一周三餐以内。"},
    {"tags": {"budget": "normal", "diet": "none", "meals": 3},
     "text": "三餐/天：早餐 10 分钟内，午餐 20 分钟内，晚餐可到时间上限；不同餐次错开主要蛋白。"},
    {"tags": {"budget": "loose", "diet": "none", "meals": 3},
     "text": "三餐/天且预算宽松：晚餐安排慢炖或煎烤类，其余保持快手，注意总量不超过包装可用量。"},
]


def budget_tier(budget: float | None, people: int, days: int, meals_per_day: int) -> str:
    if not budget:
        return "none"
    per = budget / max(1, people * days * meals_per_day)      # SGD per person-meal
    return "tight" if per < 1.5 else "normal" if per < 2.5 else "loose"


def select_fewshot(tier: str, vegetarian: bool, meals_per_day: int, k: int = 2) -> list[str]:
    diet = "vegetarian" if vegetarian else "none"

    def score(ex: dict) -> int:
        t = ex["tags"]
        return (t["budget"] == tier) * 3 + (t["diet"] == diet) * 2 + (t["meals"] == meals_per_day)

    return [ex["text"] for ex in sorted(FEWSHOT, key=score, reverse=True)[:k]]


def reflection_text(refl: dict | None) -> str:
    if not refl:
        return ""
    return (f"上次失败原因：{refl['failure_type']}（{refl.get('trigger', '')}）；"
            f"有效做法：{refl['effective_strategy']}。")
