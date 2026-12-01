# Setup — running this project on your own machine

Everything here is plain Python + a static web page. No Docker, no database, no GPU.
Tested on Windows 11 with Python 3.12.3; the same steps work on macOS and Linux
(use `python3` / `source .venv/bin/activate` where the commands below say `python` / `.venv\Scripts\activate`).

## 0. Requirements

| | needed for | notes |
|---|---|---|
| **Python 3.10+** | everything | 3.11 / 3.12 recommended. 3.9 may work but is untested. |
| `pip` | installing the deps | comes with Python |
| internet | first `pip install`, and for the Gemini backend | the offline mode works with no internet at all |

## 1. Quick start (3 commands)

```bash
cd CA6123_Group-XX_SmartMealPlanner        # the folder that contains mp/ and serve_web.py

python -m venv .venv                       # Windows: py -3.12 -m venv .venv
.venv\Scripts\activate                     # macOS/Linux: source .venv/bin/activate

python -m pip install -r requirements.txt
```

Then pick one entry point (all three go through the same engine):

```bash
# a) one-off question in the terminal
python -m mp.cli --backend offline --input 'Two people for one week, budget S$60, no peanut, 30 minutes per meal at most.'

# b) the web UI  ->  open http://127.0.0.1:8765/
python serve_web.py --backend offline

# c) the notebook (S1-S5 walkthrough)
python -m pip install jupyter nbclient
jupyter notebook notebooks/colab_demo.ipynb
```

> **PowerShell users:** keep the prompt in **single** quotes. In `"…S$60…"` PowerShell treats
> `$60` as a variable and deletes it, so the budget silently disappears and the plan comes back
> unbudgeted. cmd.exe and bash are fine with double quotes.

`--backend offline` means "use the built-in rule engine, no API calls". Drop the flag
(or pass `--backend gemini`) to let it use Gemini when a key is available — see §3.

## 2. Dependencies

`requirements.txt` holds the four that the engine actually imports:

```
pydantic>=2.0      contracts / LLM output validation
requests>=2.28     price service client
scikit-learn>=1.2  TF-IDF fallback retriever (used when ChromaDB is absent)
numpy              numeric helpers for the retriever
```

Everything else is optional and the code degrades gracefully without it:

| package | what you get | without it |
|---|---|---|
| `google-genai` | Gemini backend | offline rule backend only |
| `chromadb` | vector store for Agentic RAG | falls back to scikit-learn TF-IDF (same tool contract) |
| `fastapi` + `uvicorn` | optional HTTP price service | the stdlib price service is used |
| `pytest` | the 43-test suite | — |
| `jupyter` + `nbclient` | the demo notebook | — |

One-shot install of everything:

```bash
python -m pip install -r requirements.txt google-genai pytest jupyter nbclient
```

## 3. The API key

The zip ships with a `.env` already containing the course Google AI Studio key,
so the Gemini backend works out of the box. Two rules:

* `.env` is listed in `.gitignore` — it never enters git history. Keep it that way.
* **Environment variables win over `.env`.** `env_boot.load()` only fills in what is
  not already set, so `set LLM_BACKEND=offline` (or `export LLM_BACKEND=offline`)
  overrides the file for that shell.

To use your own key instead, edit `.env`:

```
GOOGLE_API_KEY=your-key-here
GEMINI_MODEL=gemini-3.5-flash-lite      # optional
LLM_BACKEND=auto                        # auto | gemini | offline   (optional)
```

`python env_boot.py` prints what the loader found (the key is masked) without spending a call.

## 4. Which backend am I actually using?

This is the one thing that is easy to get wrong, so it is worth 10 seconds:

```bash
python -c "import env_boot, os; env_boot.load(); from mp.config import Config; from mp.llm import LLMClient; from mp.trace import Trace; from mp.data_store import DataStore; c=Config(); s=DataStore(c.data_dir); print(LLMClient(c, s, Trace('x', write=False)).backend_name)"
```

or, after any run, look at the run log — every run writes one file to `traces/`:

```bash
python -c "import glob,json; f=sorted(glob.glob('traces/*.jsonl'))[-1]; print([json.loads(l)['model'] for l in open(f, encoding='utf-8') if json.loads(l).get('model')][:3])"
```

`offline-rules` = the rule engine answered; a `gemini-*` name = a real API call happened.
The web UI shows the same fact in the top bar (`Live engine · offline` / `· gemini`).

## 5. Where state is written

| folder | what | safe to delete? |
|---|---|---|
| `traces/` | one JSONL per run (observability / replay) | yes — recreated on the next run |
| `memory/` | preferences, rejections, reflections (the Learn phase) | yes — deleting resets "what the agent learned" |

Both are gitignored. A fresh unzip starts with neither.

Because `memory/` feeds the "learn" step, two machines can produce slightly different but
equally valid plans for the same prompt (e.g. S1 ≈ S$47.81 on a fresh copy, ≈ S$59.30 after a
few demo runs). Delete `memory/` before a rehearsal if you want the numbers you wrote on the slide.

## 6. Troubleshooting

**`ModuleNotFoundError: No module named 'mp'`** — you are not in the folder that contains `mp/`.
Run `pwd` / `dir` and check for `mp/ serve_web.py README.md` side by side.

**`UnicodeEncodeError: 'gbk' codec can't encode character`** — an old Windows console.
Either use Windows Terminal, or `set PYTHONIOENCODING=utf-8` before running.

**`pip` is slow or times out in mainland China** — `python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`

**Every reply says "offline-rules"** — no key was found. Check `python env_boot.py`, and make
sure you are in the folder that contains `.env` (the loader walks up from the package root).

**A 404 / NOT_FOUND from Gemini** — the model name is not enabled for that key. Set
`GEMINI_MODEL` to a model your key lists: `curl "https://generativelanguage.googleapis.com/v1beta/models?key=$GOOGLE_API_KEY"`.

**The plan comes back "over budget" with three options** — that is a real outcome, not a crash:
the deterministic layer refused to spend silently and escalated to you instead. Use a tighter
budget (e.g. S$35) to demo that path deliberately; S1 at S$60 for two people normally fits.

## 7. Reproducing the numbers in the report

```bash
python -m pytest -q                 # 43 passed
python -m eval.run_eval             # 20 golden + 10 safety cases, gates at the end
python -m interop.demo_mcp --list   # the same tools exposed over MCP
```

`eval` runs the offline backend by default so it costs nothing; `--backend auto` makes it
use Gemini instead. Prices and recipes are hand-curated sample data (`data/build_data.py`),
so all money figures are estimates — the report and the UI both say so.
