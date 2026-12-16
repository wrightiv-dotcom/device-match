# Device Match

A new online tech shopping site with AI helpers. Final project by **Ivy, Julian, and Chris**.

Shoppers browse laptops, tablets, and headphones, open a product to see specs with a dated
price and source links, compare up to three devices side by side, or ask the AI shopping
assistant. The assistant takes a category, maximum pre-tax budget, main use, and must-haves,
and returns up to three ranked options with a reason, one trade-off, the recorded price and
date, and a source link. The first card is the "Top pick for you". It explains its picks in a
chat reply that is read aloud, and shoppers can ask follow-up questions by typing or speaking.
Purchases happen on the retailer's site.

## Links

| | URL |
|---|---|
| Live site (Gemini AI helpers) | https://device-match.onrender.com |
| Backup site (simulated helpers, static) | https://wrightiv-dotcom.github.io/device-match/ |
| Source code | https://github.com/wrightiv-dotcom/device-match |

The Render free plan sleeps after about 15 minutes idle; the first visit can take up to a
minute to wake it.

## Dependencies

**Server (Python 3.10 or newer; tested on 3.12)** — listed in [requirements.txt](requirements.txt):

| Package | Version range | Tested with | Used for |
|---|---|---|---|
| `flask` | >=3.0, <4 | 3.1.3 | Web server and JSON API |
| `gunicorn` | >=22.0 | 27.0.1 | Production server on Render (Linux/macOS only) |
| `google-genai` | >=1.30 | 3.9.0 | Google Gemini API client for the three AI helpers and chat |
| `python-dotenv` | >=1.0 | 1.2.4 | Loads `GEMINI_API_KEY` from `.env` for local runs |
| `pytest` | >=8.0 | 9.2.0 | Automated tests |

**Front end:** no packages or build step. Plain HTML, CSS, and JavaScript in [static/](static/).
Read-aloud uses the browser's built-in Web Speech API (`speechSynthesis`); the microphone
button uses `SpeechRecognition`, which works in Chrome and Edge.

**External service:** a Google Gemini API key (free tier works) from
https://aistudio.google.com/apikey. Without a key the app runs in simulated mode.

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

`POST /api/chat` ([chat.py](chat.py)) answers follow-up questions. Gemini sees only the
catalog, the current search, and the current picks, replies in 1–4 spoken-style sentences,
and every device it mentions is shown as a chip built from the catalog.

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

## Setup instructions (run locally)

1. **Install Python 3.10+** from https://www.python.org/downloads/ (on Windows, tick
   "Add python.exe to PATH"). Check with `python --version`.
2. **Get the code:**
   ```bash
   git clone https://github.com/wrightiv-dotcom/device-match.git
   cd device-match
   ```
   (Or on GitHub click **Code → Download ZIP** and unzip it.)
3. **Create a virtual environment and install the dependencies:**
   ```bash
   python -m venv .venv
   .venv\Scripts\activate          # Windows
   source .venv/bin/activate       # macOS / Linux
   pip install -r requirements.txt
   ```
4. **Add your Gemini key (optional):** copy the example settings file, then open `.env` and
   paste your key after `GEMINI_API_KEY=` with no spaces or quotes.
   ```bash
   copy .env.example .env          # Windows
   cp .env.example .env            # macOS / Linux
   ```
   Skip this step to run with the simulated helpers. Never commit `.env`.
5. **Start the server:**
   ```bash
   python app.py
   ```
   Open http://127.0.0.1:5000. The form shows **"Live AI helpers (Gemini) on the server"**
   when the key works, or the simulated mode otherwise.

Without Python you can still preview the front end in simulated mode:
`npx serve static` (or any static server), then open the printed URL.

### Settings (`.env` or Render environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | (empty) | Google Gemini key. Empty means simulated mode. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model used by all helpers |
| `AGENT_MODE` | `auto` | `auto`, `live`, or `simulated` |
| `RATE_PER_IP` | `20` | Assistant runs per visitor per 10 minutes |
| `DAILY_RUN_CAP` | `500` | Assistant runs per day across all visitors |
| `ALLOW_SEEDED_FAULTS` | `1` | Show the seeded-fault demo option (`0` hides it) |

### Troubleshooting

- **`python` not found** — reinstall Python with "Add to PATH", or use `py` on Windows.
- **Page says simulated mode** — `.env` is missing, the key is blank, or the server was
  started before the key was saved. Fix `.env` and restart `python app.py`.
- **"Please try again in a moment" / fallback matches** — the Gemini free tier hit its
  per-minute limit or was busy. Wait a minute and retry.
- **Microphone button missing** — use Chrome or Edge and allow microphone access.
- **No voice** — check the computer's volume and that "Speak replies out loud" is ticked.

## Tests and evaluation

```bash
python -m pytest -q            # acceptance tests from the proposal (simulated agents, no API cost)
python eval/run_eval.py        # 20 paired cases: one-pass vs full loop, plus 5 seeded faults
```

`run_eval.py` writes `eval/results.csv` (pass/fail, fallback, rounds, calls, ms, tokens,
review codes per case). With the simulated agents both variants pass every natural case, so
the meaningful comparison is with `GEMINI_API_KEY` set. Hand-audit the reason text too.

## Deploy on Render

1. Fork or push this repo to GitHub.
2. In https://dashboard.render.com choose **New → Blueprint** and pick the repo (give Render
   access to it under GitHub → Settings → Applications → Render → Configure if it is not listed).
3. Render reads [render.yaml](render.yaml). Paste your key into `GEMINI_API_KEY` and click
   **Apply**. Render redeploys on every push to `main`.
4. Warm the service (open `/api/health`) before the demo and keep the local build or the
   GitHub Pages backup ready for cold starts or network trouble.

The GitHub Pages backup serves the `static/` folder from the `gh-pages` branch:
`git subtree split --prefix static -b gh-pages && git push -f origin gh-pages`.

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

## Project structure

```
app.py              Flask routes: /, /api/health, /api/recommend, /api/chat
controller.py       Review-and-revision loop, server checks, limits, fallback
agents.py           Finder, Recommender, Reviewer (Gemini and simulated)
chat.py             Follow-up chat with the assistant
catalog.py          Catalog loading, filtering, scoring, message templates
static/             Website: index.html, styles.css, app.js, sim.js
static/data/        catalog.json (30 devices) and rules.json (matching rules)
tests/              Automated tests (pytest)
eval/               20-case evaluation: one-pass vs full loop
render.yaml         Render deployment blueprint
requirements.txt    Python dependencies
.env.example        Settings template (copy to .env)
```

## Team

| | Leads |
|---|---|
| Ivy | User experience, usability testing, report |
| Julian | Flask, catalog, hosting |
| Chris | Agent prompts, review logic, automated tests |
