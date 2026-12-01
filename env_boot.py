"""本地运行用的最小 .env 加载器（不改动 mp/ 与任何业务代码）。

用途：`mp/llm.py` 只认环境变量（GOOGLE_API_KEY / GEMINI_API_KEY），不读 .env。
在 Notebook 或脚本里先 `import env_boot; env_boot.load()`，把 .env 的内容灌进
os.environ，之后 `Config()` 与 `LLMClient` 就能正常拿到 key。

搜索顺序：从本文件所在目录开始，逐级向上找 `.env`（所以放在包根或仓库根都行）。
不覆盖已存在的环境变量，除非显式 override=True —— 终端里 `$env:GOOGLE_API_KEY`
优先于 .env，避免本地文件意外盖掉真实配置。

命令行自检（不打印 key）：`python env_boot.py`
"""
from __future__ import annotations

import os
import pathlib

# 只加载这些键，避免把无关变量灌进进程
ALLOWED = (
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "LLM_BACKEND",
    "GEMINI_MODEL",
    "RETRIEVAL_BACKEND",
    "ONLINE_LLM",          # 历史命名，代码里已不再读取，兼容旧 .env
)


def find_env_file(start: str | pathlib.Path | None = None) -> pathlib.Path | None:
    """向上查找 .env。start 缺省为本文件所在目录。"""
    p = pathlib.Path(start or __file__).resolve()
    if p.is_file():
        p = p.parent
    for cand in (p, *p.parents):
        f = cand / ".env"
        if f.is_file():
            return f
    return None


def parse(path: str | pathlib.Path) -> dict[str, str]:
    """极简 KEY=VALUE 解析：支持 # 注释、空行、export 前缀、成对引号。"""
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
    """把 .env 读进 os.environ，返回实际写入/存在的键值（不含未允许的键）。"""
    f = pathlib.Path(path) if path else find_env_file()
    if not f or not pathlib.Path(f).is_file():
        return {}

    values = {k: v for k, v in parse(f).items() if k in ALLOWED and v}

    # 有 python-dotenv 就用它（更严谨），否则走上面的标准库解析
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
        print("no keys loaded  -> mp 会走离线规则后端（offline-rules）")
    for key, val in vals.items():
        shown = (val[:4] + "…" + val[-2:]) if "KEY" in key and len(val) > 8 else val
        print(f"  {key} = {shown}")
    print("GOOGLE_API_KEY present:", bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")))
