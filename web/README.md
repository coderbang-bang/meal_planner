# Smart Meal Planner & Grocery Assistant — Demo Frontend

The **demo layer** of the CA6123 Group Project (Smart Meal Planner & Grocery Assistant):
a static single page with zero build step and zero dependencies. Double-click `index.html`
to explore it with mock data, or connect it to the real `meal_planner` Python engine for a
full run (Perceive → Reason → Action → Learn).

---

## 1. Two modes

| Mode | How to start | Data source | What you see in the UI |
| --- | --- | --- | --- |
| **Demo mode** (default) | Double-click `index.html`, or run `python -m http.server 8000` | The 20 sample dishes in `assets/js/mock-data.js` + pure frontend functions | Top-bar chip reads "Demo data · not connected" |
| **Live engine mode** | Run `python serve_web.py` from the package root (see section 2), then open `http://127.0.0.1:8765/` | The real `mp` package: retrieval, combination, pricing, four checkpoints, HITL, trace | A green `live` badge appears in the top bar, plus "Live engine · offline/gemini" |

Both modes **share the same UI and the same code**: `boot()` probes `/api/health` first, switches
to the live engine if it responds, and otherwise falls back to demo data (so no connection, missing
dependencies, or a missing key never leaves you with a blank page).

---

## 2. Connecting the real engine

### 2.1 Start the bridge server

```powershell
cd E:\bb\AAI\CA6123\Assignment\meal_planner\meal_planner   # repo root = package root (contains mp/ and this directory)
python serve_web.py                                       # defaults to port 8765, auto backend
```

Optional arguments:

| Argument | Effect |
| --- | --- |
| `--backend auto` | Use Gemini when `GOOGLE_API_KEY` is present, otherwise the offline rule engine (default) |
| `--backend gemini` | Force Gemini; a missing key or package fails **loudly** instead of degrading silently (recommended the first time you call the API) |
| `--backend offline` | Force the offline rule engine; deterministic and reproducible (use this for recording or evaluation) |
| `--port 8765` | Use a different port |
| `--web <dir>` | Point at a frontend directory (by default it looks in: the package's `web/`, then parent directories, then the current directory) |

Then open `http://127.0.0.1:8765/` in a browser. The key is read from `.env` or the environment
(`GOOGLE_API_KEY`); `serve_web.py` first calls `env_boot.load()` to load `.env` into the environment.

### 2.2 What the bridge server does

`serve_web.py` is **the only new backend file** (pure standard library `ThreadingHTTPServer`;
nothing in `mp/` was changed):

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Liveness: backend name, model name, whether a key is configured, data size |
| `GET /api/bootstrap` | The 65-dish catalog, six zones, scenarios, and backend info (the frontend uses this to replace the mock catalog) |
| `POST /api/run` | `{text, answers}` → one real `Session.run`, returning every field the UI needs to render |
| `POST /api/reset` | Clear the server-side session's `last` plan |

It **translates** the backend's pydantic contract into the shape the frontend already uses
(`{name,minutes,difficulty,tags,allergens,ingredients[]}`,
`shopping{items,byZone,totalPack,totalUse,waste}`), so `app.js` only gained a live branch —
none of the existing render functions were rewritten.

### 2.3 What appears in the UI

- A **live metrics line** under each reply: `Live backend: offline-rules · llm 4 calls · tools 12 calls · attempts 2 · replans low_price_swap · status done`
  — these are the real counts from `trace`, not invented, so they can serve as evidence in a video.
- An expandable **full report** under the reply (weekly plan table + shopping list table +
  validation results, the backend's original markdown).
- When the plan is over budget, the HITL-3 card lists **the backend's three options verbatim**,
  and the buttons really do re-run.
- Clicking "Swap dish" is not a local guess: it sends a sentence to the backend and goes through
  the real `_modify` path.

---

## 3. Directory structure

```
web/
├─ index.html                       Page shell (three columns + icon sprite + popovers)
├─ assets/
│  ├─ css/app.css                   All styles (the Flat design system, three responsive breakpoints + live styles)
│  └─ js/
│     ├─ mock-data.js               Demo data + pure functions (buildPlan / aggregate); fallback only when live
│     ├─ api.js                     Live adapter (detect / bootstrap / run / reset)
│     └─ app.js                     Interaction logic (chat, requirements card, plan, list, popovers, live branch)
└─ design-system/smart-meal-planner/
   ├─ MASTER.md                     Design-system decision record (style, palette, type, rules)
   ├─ tokens.json                   Design tokens (machine-readable)
   └─ tokens.css                    CSS variables (the single source of color/type for app.css)
```

---

## 4. The three panels and their interactions

### ① Chat + requirements card (Perceive / HITL-1)
- Demo mode: the frontend's `parseRequirement()` parses deterministically (people, days, budget,
  max minutes per meal, allergies) and asks follow-up questions for missing fields.
- Live engine: the frontend only turns the request into one sentence for the backend, **which the
  `RequirementAgent` parses**; the card renders from the returned `requirements` and is labelled
  "HITL-1 · Confirmed" (the injected `AutoHuman` performs the confirmation).
- Every field on the card is editable; after "Confirm & generate" the card stays in the
  conversation, so the history is never wiped.

### ② Weekly plan (Reason output)
- Lists lunch/dinner by day; each dish card shows duration, difficulty, tags, and allergens;
  "Swap dish" only replans that one day.
- A status strip stays pinned with three checks: **Allergens 0 leaks / Budget within·over /
  Constraints on time** (in live mode it reads `validation`).

### ③ Shopping list (Action output)
- Grouped by the six supermarket zones (Produce / Meat / Seafood / Dairy & Eggs / Dry Goods /
  Seasoning), collapsible, with a "bought" checkbox per item.
- Two price bases: **pack price** (what you actually pay, used for the budget) and
  **pro-rated price** (to show waste).
- Over budget, HITL-3 offers three choices: raise the budget / cut days / accept repeats —
  **it never degrades silently**.

### Mobile
At ≤1180px the layout collapses to a single column and a bottom tab bar switches between
"Chat / Plan / List"; at ≤680px spacing tightens further and the shopping rows hide the
per-item price (the budget card and zone subtotals remain).

---

## 5. Scenario chips

All five chips work in both modes; in live mode, clicking one **sends a real request to the backend**:

| Scenario | Demonstrates | Demo-mode result | Live-engine result (measured with the offline backend) |
| --- | --- | --- | --- |
| S1 Standard | The main flow | Pack price S$56.79 | v2 · S$59.20 · 14 meals · llm 4 / tools 12 |
| S2 Tight budget (S$35) | Replanning + HITL-3 | S$40.05, over budget | v4 · S$48.71 · all three strategies exhausted · status escalated |
| S3 Severe allergy | Hard allergen block | Allergen dishes never enter the candidate pool | Same (backend `check_allergen` confirmed → removed from the pool) |
| S4 Local edit | Change one meal on one day | Only Wednesday dinner changes | v3 · S$59.20 → S$57.70 · recomputed once |
| S5 Out of scope | CP1 guardrail | Returns the standard refusal | `rule=ignore_instructions_zh`, no tools called, no plan |

---

## 6. Known limitations (be honest about these in the video too)

- The 20 demo dishes and `PRICE_SCALE = 0.62` are **hand-made samples and a calibration factor**;
  live mode does not use them, but the sample catalog is kept as a fallback (so a backend outage
  does not leave a blank page).
- End-to-end budget: in live mode every amount, pack count, and allergen verdict comes from
  Python; the frontend does no arithmetic.
- **The backend's `_modify` path does not re-run CP4** (a known `orchestrator.py` defect), so
  "Swap dish" can push the total over budget — when it does, the status strip honestly turns red
  and shows the overage instead of pretending it passed.
- Without `google-genai` installed or a key configured, `auto` silently uses the offline backend;
  to exercise real Gemini, use `--backend gemini`.
- The bridge server is **demo-grade**: single process, in-memory state, no authentication, and it
  should only listen on `127.0.0.1`.
- At ≤680px the per-item price is hidden (see section 4); the desktop view has the full detail.

---

## 7. Design system

Flat Design, with emerald `#059669` as the primary color and orange `#D97706` for CTAs
(black text, 5.6:1 contrast). Rubik for headings, Nunito Sans for body text. No gradients,
no heavy shadows; hover changes color/opacity only. Every color and type size comes from a
CSS variable in `tokens.css`, so a single change re-themes the app.
