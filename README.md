# Smart Meal Planner & Grocery Assistant

CA6123 Agentic AI group assignment: a **multi-agent** weekly meal planner and grocery-list
assistant built around the four stages **Perceive → Reason → Action → Learn**, with three
human-in-the-loop (HITL) checkpoints and four guardrail checkpoints.

Core principle: **the LLM only proposes, Python decides** — headcount, budget, pack counts and
allergen verdicts are all computed and re-checked by deterministic code; numbers emitted by the
LLM are never taken on trust.

```
web/  ← demo front end (static pages, zero build)     serve_web.py ← bridge service (the only new backend file)
  │                                                         │
  └─────────────── http://127.0.0.1:8765 ───────────────────┘
                                                            │
                                  mp/ ← backend engine (21 modules, untouched)
```

## Quick start

See **[SETUP.md](SETUP.md)** for the per-OS walkthrough (venv, key, troubleshooting).
Short version:

```powershell
# 1) Dependencies (Python 3.10+ recommended)
pip install -r requirements.txt            # optional: google-genai (real Gemini), chromadb, fastapi, uvicorn, pytest

# 2) (Optional) put the key in .env to leave silent offline mode
#    GOOGLE_API_KEY=...    ← see .env.example

# 3) Start the front end + backend
python serve_web.py                        # → http://127.0.0.1:8765/
```

> PowerShell note: wrap prompts in **single** quotes — `"…S$60…"` loses `$60`
> (PowerShell reads it as a variable), which silently drops the budget.

When the page opens, a green `live` badge in the top bar means it is really running the `mp/`
engine; without the badge the backend is not up and the page falls back to its built-in demo
data (it never goes blank).

### Backend only

```powershell
python -m mp.cli                           # interactive conversation
python -m mp.cli --input 'Two people for one week, budget S$60, no peanut' --backend offline
python -m pytest -q                        # 43 test cases
python -m eval.run_eval                    # 20 golden + 10 safety cases
```

The planner accepts both Chinese and English input; the example above is the canonical S1 request.

### Running in Google Colab

Upload and unzip the archive, then: `!pip install -q pydantic scikit-learn requests` → add
`GOOGLE_API_KEY` under 🔑 Secrets in the left sidebar → run `notebooks/colab_demo.ipynb` (the same
notebook also runs directly in local VS Code, where it locates the package root and reads `.env`
automatically).

## Layout

| Path | Contents |
| --- | --- |
| `mp/` | Backend engine: `orchestrator` (routing / replanning / HITL / Learn), `agents` (three sub-agents), `planner` (deterministic arbitration), `tools` (retrieval / allergens / unit conversion / prices + CP2/CP3), `guardrails` (CP1/CP4), `llm` (Gemini / offline adapters), `memory`, `price_service` |
| `data/` | 79 ingredients, 65 dishes, 78 price entries, allergen mapping (`data/build_data.py` regenerates them) |
| `eval/` | 20 golden + 10 safety cases and the evaluation runner |
| `tests/` | 39 pytest cases |
| `notebooks/` | `colab_demo.ipynb`: Colab / local dual mode, walking through S1–S5 cell by cell |
| `web/` | **Demo front end**: `index.html` + `assets/{css,js}` + `design-system/`, see [web/README.md](web/README.md) |
| `serve_web.py` | **Bridge service**: turns `Session.run` results into the front-end contract and serves `web/` |
| `interop/` | **MCP interop layer** (bonus): stdio JSON-RPC server + client + runtime swap, with `mp/` untouched |
| `env_boot.py` | Local `.env` loader (standard library only, no third-party dependency) |

## Front end

`web/` is a static single page: the same code can run on built-in demo data (double-click
`index.html`) or against the real engine (`python serve_web.py`). The three panels map to the three
visible outputs of the four stages:

| Panel | Maps to | What you see |
| --- | --- | --- |
| Conversation + requirement card | Perceive / HITL-1 | One sentence of need → the constraint card parsed by the backend (people / days / budget / avoid list / per-meal cap) |
| Weekly plan | Reason output | 7 days × lunch and dinner; each dish card carries duration, difficulty and allergens; a status strip always shows "allergen leaks 0 / budget / constraints" |
| Shopping list | Action output | Folded by the six supermarket zones, with **full-pack price vs. consumed-value price** side by side; going over budget raises HITL-3 with three options |

Every reply ends with a **measured ledger** line (backend, LLM calls, tool calls, attempts, status).
The numbers come from `traces/*.jsonl` and can be used directly as demo evidence.

Five scenario chips (S1 standard / S2 low budget / S3 severe allergy / S4 partial change /
S5 out-of-scope request) are clickable in both modes.

## MCP interop (bonus 4)

The whole tool layer can move into a separate MCP process while **not a single line of `mp/`
changes**: at runtime `interop/patch_runtime.py` swaps `ToolRunner` for `McpToolRunner`, so the
orchestrator, the three sub-agents and the names the tests import stay identical.

```powershell
python -m interop.demo_mcp --list                    # tools/list: 4 read-only tools
python -m interop.demo_mcp --call search_recipes -q "quick noodle" -k 3
python -m interop.demo_mcp --run-s1                  # the full S1 chain, every tool served over MCP
python -m interop.demo_mcp --parity                  # local vs MCP, side by side
python -m interop.selftest_guardrails                # proves CP2/CP3 did not move out
```

Measured on the same S1: locally `done / 14 meals / packs 59.20 / llm 4 / tools 12`; over MCP
`done / 14 meals / packs 59.20 / llm 4 / tools 12`, and all 12 `tool_call` events in the `trace`
carry `reason="mcp"`. **The outcome is identical; only the transport changed** — that is the
evidence for "a protocol is a seam, not a rewrite".

Design boundary (for the report and the video):

| Where | Owner | Why |
| --- | --- | --- |
| CP2 tool whitelist / call budget / schema validation | Orchestrator process | Replacing the MCP server still cannot bypass the policy |
| CP3 price anomaly / allergen coverage checks | Orchestrator process | Same reason |
| `save_preference` (writes a preference) | Orchestrator process | Writes must happen after HITL (PRD 10.4 least privilege) |
| The actual capability of the four read-only tools | MCP server | Reusable by any MCP host |

`interop/` files: `mcp_server.py` (stdio JSON-RPC 2.0, 3 methods), `mcp_client.py` (subprocess +
reader thread with timeout), `mcp_tools.py` (`ToolRunner` subclass, CP2/CP3 stay local),
`patch_runtime.py`, `demo_mcp.py`, `selftest_guardrails.py`.

To see it in the front end: `MP_TOOLS=mcp python serve_web.py` — the top-bar chip then reads
"tool MCP", and plans, prices and the status strip all come from the MCP round trip.

## Configuration

| Environment variable | Default | Description |
| --- | --- | --- |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` | empty | Without one, the offline rule backend is used (fully functional, deterministic, reproducible) |
| `LLM_BACKEND` | `auto` | `auto` / `gemini` / `offline`; `auto` uses Gemini when a key is present |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Change models without touching code |
| `RETRIEVAL_BACKEND` | automatic | `chroma` / `tfidf` / `overlap` |

`serve_web.py --backend gemini` **forces** Gemini: a missing key or package is a hard error instead
of a silent downgrade (in `auto` mode a missing package silently falls back to offline, which is
easy to misread while debugging).

## Differences from the PRD (please report these honestly)

- **LangGraph is not used**: orchestration is a hand-written state machine (same node / retry / HITL
  semantics); `config.use_langgraph` is a dead switch.
- The price service defaults to the standard-library HTTP server; with fastapi installed,
  `create_fastapi_app` is available (not exercised in tests).
- Basic seasonings (salt, sugar, oil, soy sauce, vinegar, ...) are **assumed to be in the pantry and
  excluded from the budget**; they are shown on the confirmation card and can be excluded by
  declining the pantry assumption.
- Prices and recipes are **synthetic sample data** (not real supermarket prices); every output
  labels them as estimates.
- Known defect: the `_modify` (single-dish swap) path does not re-run the CP4 check, so the total
  can exceed the budget after a swap (the front end shows it in red rather than silently passing).

## Documentation

Outside the repository (in the same `Assignment/` directory) there are the course deliverables:
PRD v2.0 (docx/pdf/md), the code analysis report, and the assignment breakdown and schedule. The
repository itself keeps only runnable code and the front end.
