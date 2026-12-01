"""Minimal .env loader for local runs (touches neither mp/ nor any business code).

Why: `mp/llm.py` only reads environment variables (GOOGLE_API_KEY / GEMINI_API_KEY); it never
reads .env. In a notebook or script, `import env_boot; env_boot.load()` first: that pours the
contents of .env into os.environ, after which `Config()` and `LLMClient` find the key normally.

Search order: start at this file's directory and walk upwards looking for `.env` (so it may live
in the package root or in the repository root). Existing environment variables are never
overwritten unless override=True is passed explicitly - `$env:GOOGLE_API_KEY` in the terminal
wins over .env, so a local file can never silently clobber real configuration.

Command-line self-check (never prints the key): `python env_boot.py`
"""
from __future__ import annotations

import os
import pathlib

# Only these keys are loaded, so unrelated variables never leak into the process
ALLOWED = (
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "LLM_BACKEND",
    "GEMINI_MODEL",
    "RETRIEVAL_BACKEND",
    "ONLINE_LLM",          # legacy name, no longer read by the code; kept for old .env files
)


def find_env_file(start: str | pathlib.Path | None = None) -> pathlib.Path | None:
    """Walk upwards looking for .env. start defaults to this file's directory."""
    p = pathlib.Path(start or __file__).resolve()
    if p.is_file():
        p = p.parent
    for cand in (p, *p.parents):
        f = cand / ".env"
        if f.is_file():
            return f
    return None


def parse(path: str | pathlib.Path) -> dict[str, str]:
    """Minimal KEY=VALUE parser: supports # comments, blank lines, an export prefix and paired quotes."""
    out: dict[str, str] = {}
    for raw in pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key:
            out[key] = val
    return out


def load(path: str | pathlib.Path | None = None, override: bool = False) -> dict[str, str]:
    """Read .env into os.environ; return the keys actually written/present (allow-listed only)."""
    f = pathlib.Path(path) if path else find_env_file()
    if not f or not pathlib.Path(f).is_file():
        return {}

    values = {k: v for k, v in parse(f).items() if k in ALLOWED and v}

    # use python-dotenv when installed (stricter), otherwise fall back to the stdlib parser above
    if not override:
        try:
            from dotenv import load_dotenv  # type: ignore

            load_dotenv(f, override=False)
            return {k: os.environ.get(k, "") for k in values}
        except Exception:
            pass

    for key, val in values.items():
        if override or not os.environ.get(key):
            os.environ[key] = val
    return {k: os.environ.get(k, "") for k in values}


if __name__ == "__main__":
    found = find_env_file()
    print("env file :", found or "(not found)")
    vals = load()
    if not vals:
        print("no keys loaded  -> mp will use the offline rule backend (offline-rules)")
    for key, val in vals.items():
        shown = (val[:4] + "…" + val[-2:]) if "KEY" in key and len(val) > 8 else val
        print(f"  {key} = {shown}")
    print("GOOGLE_API_KEY present:", bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")))
