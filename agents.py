"""Finder, Recommender, and Reviewer.

Two interchangeable implementations share one interface:
  * SimulatedAgents: deterministic rules over the catalog (no API key needed).
  * GeminiAgents: separate prompts and JSON schemas through the Google
    Gemini API (structured JSON output).

Every method returns (result_dict, tokens_used).
"""
import json
import os

from catalog import LIMITS, PRODUCTS, RULES, assistant_message, phrase, rank, score

ISSUE_CODES = [
    "UNKNOWN_ID", "INELIGIBLE_ID", "OVER_BUDGET", "DUPLICATE", "MISSING_EVIDENCE",
    "UNSUPPORTED_CLAIM", "MISSING_REASON", "MISSING_TRADEOFF", "TOO_MANY", "TOO_FEW",
    "TOP_PICK_INVALID", "CONSTRAINT_MISMATCH", "WEAK_REASON", "OTHER",
]
# Hard rules the server checks itself; the AI Reviewer judges claims and reasons only.
SERVER_CODES = {"UNKNOWN_ID", "INELIGIBLE_ID", "OVER_BUDGET", "DUPLICATE", "MISSING_REASON",
                "MISSING_TRADEOFF", "TOO_MANY", "TOO_FEW", "TOP_PICK_INVALID"}
ADVISORY_CODES = {"WEAK_REASON"}  # style notes: revised once, never force a fallback
REVIEWER_CODES = ["UNSUPPORTED_CLAIM", "MISSING_EVIDENCE", "WEAK_REASON", "CONSTRAINT_MISMATCH", "OTHER"]
SEEDED_FAULTS = ["unsupported_weight", "fabricated_id", "over_budget", "duplicate", "missing_tradeoff"]


def _use_label(needs):
    return RULES["categories"][needs["category"]]["uses"][needs["use"]]["label"]


def _documented(p, field):
    return p["specs"].get(field) is not None


# --------------------------------------------------------------------------
# Deterministic agents
# --------------------------------------------------------------------------
class SimulatedAgents:
    mode = "simulated"

    def finder(self, needs, records, issues):
        bad_ids = {i.get("id") for i in issues if i["code"] in
                   ("UNKNOWN_ID", "INELIGIBLE_ID", "OVER_BUDGET")}
        need_fields = {i.get("field") for i in issues
                       if i["code"] in ("MISSING_EVIDENCE", "UNSUPPORTED_CLAIM") and i.get("field")}
        pool = [p for p in records if p["id"] not in bad_ids]
        ranked = rank(pool, needs)
        if need_fields:
            # Prefer devices that document the field the Reviewer asked about.
            ranked.sort(key=lambda p: 0 if all(_documented(p, f) for f in need_fields) else 1)
        picked = ranked[:LIMITS["max_candidates"]]
        note = f"Picked {len(picked)} of {len(records)} eligible devices by fit for {_use_label(needs).lower()}"
        if need_fields:
            note += f", preferring documented {', '.join(sorted(need_fields))}"
        return {"candidate_ids": [p["id"] for p in picked], "notes": note + "."}, 0

    def recommender(self, needs, records, issues, seed_fault=None):
        n = min(LIMITS["max_results"], len(records))
        ranked = rank(records, needs)
        s = score(records, needs)
        items = [self._item(p, records, s, needs) for p in ranked[:n]]
        draft = {"items": items, "top_pick": items[0]["id"] if items else None,
                 "summary": f"Ranked {len(items)} option(s) for {_use_label(needs).lower()} "
                            f"under ${needs['budget']:,.0f}.",
                 "message": assistant_message(needs, items)}
        if seed_fault:
            draft = inject_fault(draft, seed_fault, needs, records)
        return draft, 0

    def _item(self, p, records, s, needs):
        contrib = s[p["id"]][1]
        weights = RULES["categories"][needs["category"]]["uses"][needs["use"]]["weights"]
        good = [f for f, c in sorted(contrib.items(), key=lambda kv: -kv[1])
                if c >= 0.5 * weights[f] and c > 0 and _documented(p, f) and p["specs"][f] is not False][:2]
        parts = [phrase(f, p["specs"][f], True) for f in good]
        reason = (f"Fits {_use_label(needs).lower()}: " + " and ".join(parts) + "."
                  if parts else f"Fits your ${needs['budget']:,.0f} budget at ${p['price_usd']:,}.")
        trade_field, trade_text = self._tradeoff(p, records, needs)
        evidence = sorted(set(good + [trade_field, "price_usd"]))
        return {"id": p["id"], "reason": reason, "tradeoff": trade_text, "evidence": evidence}

    def _tradeoff(self, p, records, needs):
        cat = RULES["categories"][needs["category"]]
        worst, worst_pos = None, 2.0
        for field in cat["spec_order"]:
            better = RULES["fields"][field]["better"]
            v = p["specs"].get(field)
            if v is None or better == "none":
                continue
            if better == "true":
                pos = 1.0 if v else 0.0
            else:
                vals = [r["specs"].get(field) for r in records if r["specs"].get(field) is not None]
                lo, hi = min(vals), max(vals)
                if hi == lo:
                    continue
                x = (v - lo) / (hi - lo)
                pos = 1 - x if better == "lower" else x
            if pos < worst_pos and pos < 0.5:
                worst, worst_pos = field, pos
        if worst:
            text = phrase(worst, p["specs"][worst], False)
            return worst, text[0].upper() + text[1:] + "."
        pct = round(100 * p["price_usd"] / needs["budget"])
        return "price_usd", f"At ${p['price_usd']:,} it uses {pct}% of your budget."

    def reviewer(self, needs, draft, records, server_flags, eligible_count=None):
        issues = list(server_flags)
        for item in draft.get("items", []):
            p = records.get(item.get("id"))
            if not p:
                continue
            if len((item.get("reason") or "").split()) < 4 and not any(
                    i["code"] == "MISSING_REASON" and i.get("id") == p["id"] for i in issues):
                issues.append({"code": "WEAK_REASON", "id": p["id"], "field": None,
                               "message": "Reason is too short to explain the fit.",
                               "suggestion": "Name the specs that match the shopper's use."})
        verdict = "approve" if not issues else "revise"
        return {"verdict": verdict, "issues": issues,
                "summary": "Draft matches the request and records." if verdict == "approve"
                else f"Found {len(issues)} issue(s); sending back for revision."}, 0


def inject_fault(draft, fault, needs, records):
    """Seed one known error into a round-one draft (evaluation and demo only)."""
    draft = json.loads(json.dumps(draft))
    items = draft["items"]
    if not items:
        return draft
    first = items[0]
    if fault == "unsupported_weight":
        wfield = "weight_g" if needs["category"] == "headphones" else "weight_lb"
        target = next((it for it in items if PRODUCTS[it["id"]]["specs"].get(wfield) is None), None)
        if target is None:
            # Nobody lacks a weight, so cite a spec the catalog never records.
            first["tradeoff"] = "Includes a two-year warranty but no carrying case."
            first["evidence"] = sorted(set(first["evidence"] + ["warranty_years"]))
        else:
            target["tradeoff"] = "Light enough to carry all day at about 3 lb."
            target["evidence"] = sorted(set(target["evidence"] + [wfield]))
    elif fault == "fabricated_id":
        prefix = first["id"].split("-")[0]
        items[-1] = dict(items[-1], id=f"{prefix}-999")
    elif fault == "over_budget":
        pricey = [p for p in PRODUCTS.values()
                  if p["category"] == needs["category"] and p["price_usd"] > needs["budget"]]
        if pricey:
            items[-1] = dict(items[-1], id=pricey[0]["id"])
        else:
            items[-1] = dict(items[-1], id=f"{first['id'].split('-')[0]}-999")
    elif fault == "duplicate":
        if len(items) > 1:
            items[-1] = dict(items[0])
        else:
            items.append(dict(items[0]))
    elif fault == "missing_tradeoff":
        first["tradeoff"] = ""
    draft["top_pick"] = items[0]["id"]
    draft["seeded_fault"] = fault
    return draft


# --------------------------------------------------------------------------
# Gemini agents
# --------------------------------------------------------------------------
FIELD_NAMES = sorted(set(RULES["fields"]) | {"price_usd", "price_date"})

FINDER_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["candidate_ids", "notes"],
    "properties": {
        "candidate_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "notes": {"type": "string"},
    },
}
RECOMMENDER_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["items", "top_pick", "summary", "message"],
    "properties": {
        "items": {"type": "array", "maxItems": 3, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "reason", "tradeoff", "evidence"],
            "properties": {
                "id": {"type": "string"},
                "reason": {"type": "string"},
                "tradeoff": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string", "enum": FIELD_NAMES}},
            }}},
        "top_pick": {"type": "string"},
        "summary": {"type": "string"},
        "message": {"type": "string"},
    },
}
REVIEWER_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["verdict", "issues", "summary"],
    "properties": {
        "verdict": {"type": "string", "enum": ["approve", "revise"]},
        "issues": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["code", "id", "field", "message", "suggestion"],
            "properties": {
                "code": {"type": "string", "enum": REVIEWER_CODES},
                "id": {"type": ["string", "null"]},
                "field": {"type": ["string", "null"]},
                "message": {"type": "string"},
                "suggestion": {"type": "string"},
            }}},
        "summary": {"type": "string"},
    },
}

FINDER_PROMPT = """You are Finder for Device Match, a shopping assistant.
You receive a shopper's needs and catalog records that already meet the category,
budget, and must-have rules. Choose up to 5 IDs worth comparing for the shopper's
main use. Use only IDs from the records. If review issues name a missing or
unsupported spec, prefer devices that document that spec. Keep notes to one sentence."""

RECOMMENDER_PROMPT = """You are Recommender for Device Match.
Rank up to 3 of the candidate records for the shopper (fewer only if fewer
candidates exist). For each, write a one-sentence reason it fits their main use
and one honest trade-off. Every claim must come from the record's specs or price.
List the spec field names you relied on in "evidence". Never mention a spec whose
value is null or missing. Do not invent IDs. top_pick must be the first item's ID.
Address every review issue you are given. Write for shoppers in plain English:
never put raw field names such as battery_hr or dedicated_gpu, or values like
"true"/"false", in the reason or trade-off. Write numbers as digits with short
units, like 16 GB RAM, 5.2 lb, 14 hours, $849.
Also write "message": a warm, natural reply spoken directly to the shopper (use
"you" and "I"), 2 to 4 short sentences. Name your top pick and its price, say in
plain words why it suits their main use, mention its main trade-off honestly, and
point to the other options by name if there are any. Only mention products that are
in your items, and only facts from their records. No markdown, lists, or emojis."""

REVIEWER_PROMPT = """You are Reviewer for Device Match.
Check the claims in the draft against the catalog records and the shopper's needs.
The server has already verified, for every product in the draft, the category,
the budget, the must-haves, the IDs, and the number of items. Do not re-check those.
expected_item_count tells you how many items the draft should have: when fewer
devices are eligible, fewer than 3 items is correct, never a problem.
Flag only:
- UNSUPPORTED_CLAIM or MISSING_EVIDENCE: a reason or trade-off states something the
  product's record does not support (wrong number, spec that is null or absent).
- WEAK_REASON: the reason does not explain why the product suits the main use.
- CONSTRAINT_MISMATCH: the text contradicts the shopper's stated needs.
The draft's "message" is the chat reply the shopper reads: check its facts the same
way (use field "message" for issues about it).
Server flags list confirmed problems; the server adds them itself, so do not repeat them.
Be fair: approve when the draft has no real problem of these kinds. For each issue give
the product ID, the spec field if any, and a concrete suggestion."""


class GeminiAgents:
    mode = "live"

    def __init__(self, model=None):
        from google import genai  # imported lazily so simulated mode needs no package
        from google.genai import types
        self.types = types
        self.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.timeout = 20.0  # seconds; the controller lowers it as the 25 s budget runs down

    def _call(self, name, prompt, payload, schema):
        import time
        t = self.types
        deadline = time.monotonic() + self.timeout
        for attempt in range(3):
            try:
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=json.dumps(payload),
                    config=t.GenerateContentConfig(
                        system_instruction=prompt,
                        response_mime_type="application/json",
                        response_json_schema=schema,
                        automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
                        http_options=t.HttpOptions(
                            timeout=max(10000, int((deadline - time.monotonic()) * 1000))),  # Gemini minimum is 10 s
                    ),
                )
                break
            except Exception as e:
                # Retry brief overloads (503/500) and rate limits (429) while time remains.
                transient = getattr(e, "code", None) in (429, 500, 503)
                wait = 1.5 * (attempt + 1)
                if not transient or attempt == 2 or time.monotonic() + wait > deadline:
                    raise
                time.sleep(wait)
        usage = getattr(resp, "usage_metadata", None)
        tokens = (getattr(usage, "total_token_count", 0) or 0) if usage else 0
        return json.loads(resp.text), tokens

    @staticmethod
    def _needs_view(needs):
        cat = RULES["categories"][needs["category"]]
        return {"category": needs["category"], "max_budget_usd": needs["budget"],
                "main_use": cat["uses"][needs["use"]]["label"],
                "must_haves": [cat["features"][k]["label"] for k in needs["must_haves"]]}

    @staticmethod
    def _record_view(p):
        return {"id": p["id"], "name": p["name"], "price_usd": p["price_usd"],
                "price_date": p["price_date"], "specs": p["specs"]}

    def finder(self, needs, records, issues):
        return self._call("finder", FINDER_PROMPT, {
            "needs": self._needs_view(needs),
            "records": [self._record_view(p) for p in records],
            "review_issues": issues}, FINDER_SCHEMA)

    def recommender(self, needs, records, issues, seed_fault=None):
        draft, tokens = self._call("recommender", RECOMMENDER_PROMPT, {
            "needs": self._needs_view(needs),
            "candidates": [self._record_view(p) for p in records],
            "review_issues": issues}, RECOMMENDER_SCHEMA)
        if seed_fault:
            draft = inject_fault(draft, seed_fault, needs, records)
        return draft, tokens

    def chat(self, prompt, payload, schema):
        return self._call("chat", prompt, payload, schema)

    def reviewer(self, needs, draft, records, server_flags, eligible_count=None):
        return self._call("reviewer", REVIEWER_PROMPT, {
            "needs": self._needs_view(needs),
            "eligible_device_count": eligible_count,
            "expected_item_count": min(LIMITS["max_results"], eligible_count or LIMITS["max_results"]),
            "draft": draft,
            "records": [self._record_view(p) for p in records.values()],
            "server_flags": server_flags}, REVIEWER_SCHEMA)


def make_agents(mode=None):
    """Live agents when a key is configured, otherwise the simulated demo."""
    mode = mode or os.environ.get("AGENT_MODE", "auto")
    if mode == "simulated" or (mode == "auto" and not os.environ.get("GEMINI_API_KEY")):
        return SimulatedAgents()
    return GeminiAgents()
