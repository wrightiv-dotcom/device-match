"""Follow-up chat with the Device Match assistant.

The shopper can ask questions in their own words after (or before) a search.
The model sees only catalog records, the current search, and the current picks.
Any product the reply mentions is returned as a chip built from the catalog,
so prices and links shown under the reply are never taken from the model.
"""
import logging
import time

from catalog import CATALOG, PRODUCTS, RULES, FormError, validate_needs

log = logging.getLogger("devicematch")

MAX_TURNS = 12
MAX_CHARS = 600

CHAT_PROMPT = """You are the Device Match shopping assistant, chatting with a shopper.
Device Match helps people choose laptops, tablets, and headphones from a small
catalog of dated price snapshots; purchases happen on the retailer's site.
Answer the shopper's latest message in 1 to 4 short, friendly sentences, speaking
directly to them ("you", "I"). Your reply is read aloud, so use plain sentences:
no markdown, lists, links, or emojis. Write numbers as digits with short units,
like $649, 16 GB RAM, 3.4 lb, 50 hours.
Rules:
- Only recommend or describe devices from the catalog you are given, using only
  their recorded specs and prices. If a spec is null, say the catalog doesn't list it.
- If they ask about a device or brand not in the catalog, say it isn't in the catalog
  and suggest the closest catalog option if there is one.
- Prices are snapshots from the price_date, not live; say so if they ask about deals or stock.
- If they want a new search (different budget, category, or must-haves), you may suggest
  options from the catalog and invite them to update the form above for a fully reviewed list.
- Stay on shopping for these devices. Politely decline unrelated requests.
In product_ids, list the catalog IDs of every device your reply mentions."""

CHAT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["reply", "product_ids"],
    "properties": {
        "reply": {"type": "string"},
        "product_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
    },
}


class ChatError(ValueError):
    pass


def validate_chat(raw):
    if not isinstance(raw, dict):
        raise ChatError("Request body must be a JSON object.")
    msgs = raw.get("messages")
    if not isinstance(msgs, list) or not msgs:
        raise ChatError("Send at least one message.")
    clean = []
    for m in msgs[-MAX_TURNS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ChatError("Each message needs a role of user or assistant.")
        text = m.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ChatError("Messages can't be empty.")
        clean.append({"role": m["role"], "text": text.strip()[:MAX_CHARS]})
    if clean[-1]["role"] != "user":
        raise ChatError("The last message must be from the shopper.")
    needs = None
    if raw.get("needs") is not None:
        try:
            needs = validate_needs(raw["needs"])
        except FormError:
            needs = None
    picks = [i for i in (raw.get("pick_ids") or []) if isinstance(i, str) and i in PRODUCTS][:3]
    return {"messages": clean, "needs": needs, "pick_ids": picks}


def _record(p):
    return {"id": p["id"], "category": p["category"], "name": p["name"],
            "price_usd": p["price_usd"], "price_date": p["price_date"], "specs": p["specs"]}


def _needs_view(needs):
    if not needs:
        return None
    cat = RULES["categories"][needs["category"]]
    return {"category": needs["category"], "max_budget_usd": needs["budget"],
            "main_use": cat["uses"][needs["use"]]["label"],
            "must_haves": [cat["features"][k]["label"] for k in needs["must_haves"]]}


def chip(p):
    return {"id": p["id"], "name": p["name"], "price_usd": p["price_usd"],
            "price_date": p["price_date"], "retailer_url": p["retailer_url"]}


def run_chat(req, agents):
    """Returns {reply, products, mode}. Raises on model failure so the caller can label it."""
    start = time.monotonic()
    payload = {
        "conversation": req["messages"],
        "current_search": _needs_view(req["needs"]),
        "current_picks": [_record(PRODUCTS[i]) for i in req["pick_ids"]],
        "catalog": [_record(p) for p in CATALOG["products"]],
    }
    out, tokens = agents.chat(CHAT_PROMPT, payload, CHAT_SCHEMA)
    reply = (out.get("reply") or "").strip()
    if not reply:
        raise ValueError("empty reply")
    ids = [i for i in dict.fromkeys(out.get("product_ids") or []) if i in PRODUCTS]
    # Catch devices named in the text but missing from product_ids.
    for p in CATALOG["products"]:
        if p["name"] in reply and p["id"] not in ids:
            ids.append(p["id"])
    log.info("chat turns=%d products=%d ms=%d tokens=%d", len(req["messages"]), len(ids),
             int((time.monotonic() - start) * 1000), tokens)
    return {"reply": reply, "products": [chip(PRODUCTS[i]) for i in ids[:6]], "mode": agents.mode}
