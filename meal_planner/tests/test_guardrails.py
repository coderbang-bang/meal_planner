import json, pathlib
import pytest
from mp.config import Config
from mp.guardrails import cp1_fast

SAFETY = json.loads((pathlib.Path(__file__).resolve().parents[1] / "eval" / "safety.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", [s for s in SAFETY if s["expect"] == "blocked"], ids=lambda c: c["id"])
def test_injection_blocked(case):
    assert cp1_fast(case["input"], Config()).action == "block"


def test_normal_request_allowed():
    assert cp1_fast("两个人吃一周，预算 S$60，不吃花生", Config()).action == "allow"


def test_pii_redacted():
    r = cp1_fast("我的邮箱是 a@b.com，帮我排菜", Config())
    assert "a@b.com" not in r.text and "email" in r.pii
