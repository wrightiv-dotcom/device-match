# Device Match

A new online tech shopping site with AI helpers. Final project by **Ivy, Julian, and Chris**.

Shoppers browse laptops, tablets, and headphones, open a product to see specs with a dated
price and source links, compare up to three devices side by side, or ask the AI shopping
assistant. The assistant takes a category, maximum pre-tax budget, main use, and must-haves,
and returns up to three ranked options with a reason, one trade-off, the recorded price and
date, and a source link. The first card is the "Top pick for you". Purchases happen on the
retailer's site.

## How it works

`POST /api/recommend` → the Flask controller ([controller.py](controller.py)):

1. Validates the form and filters the catalog (category, budget, must-haves). Unknown spec
   values never qualify. With zero eligible devices it stops **before any model call** and
   explains which constraint limited the search.
2. **Finder** picks up to five candidate IDs.
3. **Recommender** drafts up to three ranked items with reason, trade-off, and the spec
   fields it relied on (`evidence`).
4. **Reviewer + server checks** compare the draft with the request and catalog records:
   allowed IDs, price ≤ budget, documented specs, unique cards, reasons and trade-offs.
5. If round one fails, issue codes, IDs, and suggested fixes go back to Finder and
   Recommender. Stops after 2 rounds, 6 calls, or 25 seconds. On timeout, API failure, or a
   second failed review it shows **labeled fallback** matches built only from catalog fields.

Prices, specs, and links on cards always come from [static/data/catalog.json](static/data/catalog.json),
never from the model. Matching rules (must-haves, main uses, scoring weights, limits) live in
[static/data/rules.json](static/data/rules.json) and are shared by the server and the browser.

### Agent modes

| Mode | When | What runs |
|---|---|---|
| Live | `GEMINI_API_KEY` set | Three prompts + JSON schemas via the Google Gemini API (`gemini-3.5-flash-lite`) — [agents.py](agents.py) |
| Simulated (server) | no key, or `AGENT_MODE=simulated` | Deterministic Finder/Recommender/Reviewer over the same catalog |
| Simulated (browser) | Flask not reachable (static hosting, network failure) | [static/sim.js](static/sim.js), a copy of the controller in JavaScript |

The page always says which mode produced a result.

### Demo test options

Under **Test options for the demo** in the assistant form:

- **Seed a review failure in round one**: unsupported weight claim, made-up product ID,
  over-budget device, duplicate card, or missing trade-off. The Reviewer catches it, sends
  it back, and round two fixes it. Open **How the helpers decided** to show the trace.
- **One-pass baseline**: Finder + Recommender only, for the comparison.

Set `ALLOW_SEEDED_FAULTS=0` on a public deployment to turn the seeded option off.

## Run locally

Requires Python 3.10+.

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # then paste your key into .env (optional)
python app.py                  # http://127.0.0.1:5000
```

Without Python you can still preview the front end in simulated mode:
`npx serve static` (or any static server), then open the printed URL.

## Tests and evaluation

```bash
python -m pytest -q            # acceptance tests from the proposal (simulated agents, no API cost)
python eval/run_eval.py        # 20 paired cases: one-pass vs full loop, plus 5 seeded faults
```

`run_eval.py` writes `eval/results.csv` (pass/fail, fallback, rounds, calls, ms, tokens,
review codes per case). With the simulated agents both variants pass every natural case, so
the meaningful comparison is with `GEMINI_API_KEY` set. Hand-audit the reason text too.

## Deploy on Render

Push the repo, create a Blueprint from [render.yaml](render.yaml), and set `GEMINI_API_KEY`
in the Render dashboard. Warm the service (open `/api/health`) before the demo and keep the
local build ready for cold starts or network trouble.

## Privacy and safety

- The key lives only in a Render environment variable or a gitignored `.env`.
- Only the Flask server calls the model. Request bodies are capped at 4 KB; per-IP and daily
  run limits apply (`RATE_PER_IP`, `DAILY_RUN_CAP`).
- Form values and model JSON are validated; all displayed text is inserted as text, not HTML.
- Logs record case ID, status, review codes, duration, and token counts — no keys or raw input.
- The form asks for no names, emails, or payment details.

## Before demo day

The catalog in `static/data/catalog.json` is a **sample snapshot** (version
`2026-11-15-sample`). Check every price and spec against the manufacturer page (specs) and
retailer listing (price), update `price_date`, and bump `version`. Some specs are left as
`null` on purpose (e.g. `lap-006` weight) to exercise the "unknown values don't qualify" and
"missing weight" test cases.

## Team

| | Leads |
|---|---|
| Ivy | User experience, usability testing, report |
| Julian | Flask, catalog, hosting |
| Chris | Agent prompts, review logic, automated tests |
