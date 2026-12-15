"""Device Match Flask server.

Serves the storefront from /static and the assistant at POST /api/recommend.
Only this server calls the model; the key stays in an environment variable.
"""
import logging
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import controller
from chat import ChatError, run_chat, validate_chat
from agents import SEEDED_FAULTS, make_agents
from catalog import CATALOG, FormError, validate_needs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

STATIC = Path(__file__).parent / "static"
app = Flask(__name__, static_folder=str(STATIC), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024  # the form is tiny; refuse anything larger

RATE_PER_IP = int(os.environ.get("RATE_PER_IP", "20"))         # runs per IP per 10 minutes
DAILY_RUN_CAP = int(os.environ.get("DAILY_RUN_CAP", "500"))    # assistant runs per day, whole server
ALLOW_SEEDED = os.environ.get("ALLOW_SEEDED_FAULTS", "1") == "1"

_lock = threading.Lock()
_hits = defaultdict(deque)
_day = {"date": None, "count": 0}


def _allow(ip):
    now = time.time()
    with _lock:
        today = time.strftime("%Y-%m-%d")
        if _day["date"] != today:
            _day.update(date=today, count=0)
        if _day["count"] >= DAILY_RUN_CAP:
            return False
        q = _hits[ip]
        while q and now - q[0] > 600:
            q.popleft()
        if len(q) >= RATE_PER_IP:
            return False
        q.append(now)
        _day["count"] += 1
        return True


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    return resp


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/api/health")
def health():
    agents = make_agents()
    return jsonify(ok=True, mode=agents.mode, catalog_version=CATALOG["version"])


@app.post("/api/recommend")
def recommend():
    data = request.get_json(silent=True)
    try:
        needs = validate_needs(data)
    except FormError as e:
        return jsonify(error=str(e)), 400

    seed = data.get("seed_fault")
    if seed is not None and (not ALLOW_SEEDED or seed not in SEEDED_FAULTS):
        return jsonify(error="Unknown test option."), 400
    one_pass = bool(data.get("one_pass"))

    # Zero eligible devices never reaches the model, so it does not count against limits.
    if controller.eligible(needs) and not _allow(request.remote_addr or "?"):
        return jsonify(error="Too many requests. Please wait a few minutes and try again."), 429

    try:
        agents = make_agents()
    except Exception:
        agents = None  # e.g. google-genai package missing: run() falls back to simulated agents
    result = controller.run(needs, agents, one_pass=one_pass, seed_fault=seed)
    result["catalog_version"] = CATALOG["version"]
    return jsonify(result)


@app.post("/api/chat")
def chat():
    data = request.get_json(silent=True)
    try:
        req = validate_chat(data)
    except ChatError as e:
        return jsonify(error=str(e)), 400
    try:
        agents = make_agents()
    except Exception:
        agents = None
    if agents is None or agents.mode != "live":
        # No model configured: the page answers with its built-in simulated responder.
        return jsonify(simulated=True)
    if not _allow(request.remote_addr or "?"):
        return jsonify(error="Too many requests. Please wait a few minutes and try again."), 429
    try:
        agents.timeout = 20.0
        return jsonify(run_chat(req, agents))
    except Exception as e:
        app.logger.warning("chat error type=%s", type(e).__name__)
        return jsonify(error="The assistant couldn't answer just now. Please try again in a moment."), 503


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Request too large."), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
