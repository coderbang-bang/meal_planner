"""Interactive CLI:  python -m mp.cli   (also usable in a Colab cell via run_chat())."""
from __future__ import annotations

import argparse

from .config import Config
from .hitl import CLIHuman
from .orchestrator import Session


def run_chat(cfg: Config | None = None, ask=input, say=print) -> None:
    sess = Session(cfg or Config(), CLIHuman(ask, say))
    say("🍽️ Smart Meal Planner（输入 /stop 停止，/memory 查看记忆，/forget 清除记忆，空行退出）")
    say(f"LLM 后端：{sess.cfg.llm_backend}（无 API key 时自动使用离线规则后端）")
    while True:
        text = ask("\n你：").strip()
        if not text:
            break
        res = sess.run(text)
        say(f"\n{res.reply}\n\n— 状态 {res.status} · LLM {res.llm_calls} 次 · 工具 {res.tool_calls} 次 · run {res.run_id}")
        if res.status == "stopped":
            break


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default=None, choices=["auto", "gemini", "offline"])
    ap.add_argument("--input", default=None, help="one-shot input (non-interactive, auto-approves)")
    a = ap.parse_args()
    cfg = Config()
    if a.backend:
        cfg.llm_backend = a.backend
    if a.input:
        from .hitl import AutoHuman
        res = Session(cfg, AutoHuman(answers={"household_size": "2", "allergy": "没有", "budget_amount": "不限"})).run(a.input)
        print(res.reply)
    else:
        run_chat(cfg)


if __name__ == "__main__":
    main()
