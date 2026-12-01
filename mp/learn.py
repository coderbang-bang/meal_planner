"""Learn stage (PRD 8): few-shot retrieval and reflection prompts. All memory is external; no fine-tuning."""
from __future__ import annotations

# 12 curated examples. They demonstrate *how to compose and justify* - deliberately free of concrete numbers.
FEWSHOT: list[dict] = [
    {"tags": {"budget": "tight", "diet": "none", "meals": 2},
      "text": "Tight budget: reach for egg, tofu and seasonal greens first; spread expensive protein across a few meals and let adjacent meals share ingredients so fewer packs are bought."},
    {"tags": {"budget": "tight", "diet": "vegetarian", "meals": 2},
      "text": "Vegetarian on a tight budget: build protein from tofu, dried tofu, egg and lentils; rotate staples between noodles, vermicelli and rice; never repeat the same category twice in a row."},
    {"tags": {"budget": "normal", "diet": "none", "meals": 2},
      "text": "Normal budget: 2-3 fish or prawn dishes a week, chicken/pork/egg on the rest; prefer quick dishes for weekday dinners."},
    {"tags": {"budget": "loose", "diet": "none", "meals": 2},
      "text": "Loose budget: add pricier protein such as salmon or beef, but still keep at least one <=20-minute dish every day."},
    {"tags": {"budget": "normal", "diet": "vegetarian", "meals": 2},
      "text": "Vegetarian: rotate curry, tofu soup and egg dishes; do not reuse the same main vegetable on two consecutive days."},
    {"tags": {"budget": "tight", "diet": "none", "meals": 3},
      "text": "Three meals a day on a tight budget: egg/bread quick dishes at breakfast, rice or noodles at lunch and dinner, and avoid niche seasoning that forces a whole pack."},
    {"tags": {"budget": "normal", "diet": "none", "meals": 1},
      "text": "One meal a day: make each dish share ingredients with the next (e.g. chicken thigh and potato) to cut waste."},
    {"tags": {"budget": "loose", "diet": "vegetarian", "meals": 2},
      "text": "Vegetarian with a loose budget: add mushroom pasta, pumpkin soup and other dairy dishes, and flag the dairy so the allergen check sees it."},
    {"tags": {"budget": "none", "diet": "none", "meals": 2},
      "text": "No budget set: optimise for variety, never the same cuisine more than two meals running, but still report the total price and packaging waste."},
    {"tags": {"budget": "tight", "diet": "none", "meals": 1},
      "text": "One meal a day on a tight budget: vary the method for the same staple and keep meat to at most three meals a week."},
    {"tags": {"budget": "normal", "diet": "none", "meals": 3},
      "text": "Three meals a day: breakfast under 10 minutes, lunch under 20, dinner may use the full limit; stagger the main protein between meals."},
    {"tags": {"budget": "loose", "diet": "none", "meals": 3},
      "text": "Three meals a day with a loose budget: slow-braise or pan-fry at dinner, keep the rest quick, and stay within the usable amount of each pack."},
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
    return (f"Last failure: {refl['failure_type']} ({refl.get('trigger', '')}); "
            f"what worked: {refl['effective_strategy']}.")
