"""Interactive CLI:  python -m mp.cli   (also usable in a Colab cell via run_chat())."""
from __future__ import annotations

import argparse

from .config import Config
from .hitl import CLIHuman
from .orchestrator import Session


def run_chat(cfg: Config | None = None, ask=input, say=print) -> None:
    sess = Session(cfg or Config(), CLIHuman(ask, say))
    say("🍽️ Smart Meal Planner ( /stop to stop, /memory to view memory, /forget to clear it, empty line to quit )")
    say(f"LLM backend: {sess.cfg.llm_backend} (offline rule backend is used when no API key is set)")
    while True:
        text = ask("\nYou: ").strip()
        if not text:
            break
        res = sess.run(text)
        say(f"\n{res.reply}\n\n- status {res.status} · LLM {res.llm_calls} calls · tools {res.tool_calls} calls · run {res.run_id}")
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
        res = Session(cfg, AutoHuman(answers={"household_size": "2", "allergy": "none", "budget_amount": "no limit"})).run(a.input)
        print(res.reply)
    else:
        run_chat(cfg)


if __name__ == "__main__":
    main()
