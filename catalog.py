"""Catalog loading, form validation, eligibility filtering, and scoring.

Everything shown on a result card (price, specs, links) comes from these
records. The agents only choose IDs and write reasons and trade-offs.
"""
import json
from pathlib import Path

DATA_DIR = Path(__file__).parent / "static" / "data"


def _load(name):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


CATALOG = _load("catalog.json")
RULES = _load("rules.json")
PRODUCTS = {p["id"]: p for p in CATALOG["products"]}
LIMITS = RULES["limits"]


class FormError(ValueError):
    pass


def validate_needs(raw):
    """Turn a submitted form into a clean needs dict or raise FormError."""
    if not isinstance(raw, dict):
        raise FormError("Request body must be a JSON object.")
    category = raw.get("category")
    if category not in RULES["categories"]:
        raise FormError("Choose laptops, tablets, or headphones.")
    cat = RULES["categories"][category]
    try:
        budget = float(raw.get("budget"))
    except (TypeError, ValueError):
        raise FormError("Enter a maximum budget in US dollars.")
    if not (1 <= budget <= 10000):
        raise FormError("Budget must be between $1 and $10,000.")
    use = raw.get("use") or "everyday"
    if use not in cat["uses"]:
        raise FormError("Choose a main use from the list.")
    must = raw.get("must_haves") or []
    if not isinstance(must, list) or len(must) > len(cat["features"]):
        raise FormError("Must-haves must be a short list.")
    for key in must:
        if key not in cat["features"]:
            raise FormError("Unknown must-have feature.")
    return {"category": category, "budget": round(budget, 2), "use": use,
            "must_haves": sorted(set(must))}


def feature_ok(product, feature):
    """True only when the spec is documented and meets the rule.
    Unknown (null) values never qualify."""
    v = product["specs"].get(feature["field"])
    if v is None:
        return False
    op, target = feature["op"], feature["value"]
    if op == ">=":
        return v >= target
    if op == "<":
        return v < target
    if op == "==":
        return v == target
    raise ValueError(op)


def eligible(needs):
    cat = RULES["categories"][needs["category"]]
    feats = [cat["features"][k] for k in needs["must_haves"]]
    return [p for p in CATALOG["products"]
            if p["category"] == needs["category"]
            and p["price_usd"] <= needs["budget"]
            and all(feature_ok(p, f) for f in feats)]


def explain_no_match(needs):
    """Say which constraints limited the search: count matches with each one relaxed."""
    cat = RULES["categories"][needs["category"]]
    in_cat = [p for p in CATALOG["products"] if p["category"] == needs["category"]]
    limits = []
    under = [p for p in in_cat if p["price_usd"] <= needs["budget"]]
    cheapest = min(p["price_usd"] for p in in_cat)
    if not under:
        limits.append(f"No {cat['label'].lower()} in the catalog cost ${needs['budget']:,.0f} or less "
                      f"(the lowest recorded price is ${cheapest:,.0f}).")
    for key in needs["must_haves"]:
        f = cat["features"][key]
        relaxed = dict(needs, must_haves=[k for k in needs["must_haves"] if k != key])
        n = len(eligible(relaxed))
        if n:
            limits.append(f"Removing “{f['label']}” would give {n} option{'s' if n != 1 else ''}.")
    relaxed_budget = dict(needs, budget=10000)
    n = len(eligible(relaxed_budget))
    if under and n:
        limits.append(f"A higher budget would give {n} option{'s' if n != 1 else ''} with all your must-haves.")
    if not limits:
        limits.append("No single change finds a match. Try fewer must-haves and a higher budget.")
    return limits


def score(products, needs):
    """Deterministic use-weighted score, normalized over the given set.
    Returns {id: (total, {field: contribution})}."""
    cat = RULES["categories"][needs["category"]]
    weights = dict(cat["uses"][needs["use"]]["weights"])
    out = {p["id"]: [0.0, {}] for p in products}
    fields = RULES["fields"]

    def norm(values, lower_better):
        nums = [v for v in values if v is not None]
        lo, hi = (min(nums), max(nums)) if nums else (0, 0)
        res = []
        for v in values:
            if v is None:
                res.append(0.0)
            elif hi == lo:
                res.append(1.0)
            else:
                x = (v - lo) / (hi - lo)
                res.append(1 - x if lower_better else x)
        return res

    for field, w in weights.items():
        better = fields[field]["better"]
        raw = []
        for p in products:
            v = p["specs"].get(field)
            raw.append(None if v is None else (1.0 if v is True else 0.0 if v is False else float(v)))
        for p, n in zip(products, norm(raw, better == "lower")):
            out[p["id"]][0] += w * n
            out[p["id"]][1][field] = w * n
    for p, n in zip(products, norm([float(p["price_usd"]) for p in products], True)):
        out[p["id"]][0] += RULES["price_weight"] * n
    return {k: (round(v[0], 4), v[1]) for k, v in out.items()}


def rank(products, needs):
    s = score(products, needs)
    return sorted(products, key=lambda p: (-s[p["id"]][0], p["price_usd"], p["id"]))


def fmt_value(field, v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if field == "storage_gb" and isinstance(v, int) and v >= 1024:
        return f"{v // 1024} TB"
    return v


def phrase(field, value, good=True):
    f = RULES["fields"][field]
    tpl = f["good" if good else "bad"]
    v = fmt_value(field, value)
    text = tpl.replace("{v}", str(v))
    if field == "storage_gb" and isinstance(v, str):
        text = text.replace(f"{v} GB", v)
    return text


def public_record(p):
    """Fields a result card may display. All from the catalog, never from a model."""
    return {k: p[k] for k in ("id", "category", "name", "price_usd", "price_date",
                              "specs", "manufacturer_url", "retailer_url")}


SINGULAR = {"laptops": "laptop", "tablets": "tablet", "headphones": "pair of headphones"}


def _lower_first(t):
    return t[:1].lower() + t[1:] if t else t


def assistant_message(needs, items, kind="approved", no_match_reasons=None):
    """A short chat-style reply to the shopper built only from verified fields."""
    cat = RULES["categories"][needs["category"]]
    use = cat["uses"][needs["use"]]["label"].lower()
    thing = SINGULAR[needs["category"]]
    budget = f"${needs['budget']:,.0f}"
    if kind == "no_match":
        first = (no_match_reasons or [""])[0]
        return (f"I couldn't find a {thing} under {budget} with everything you asked for. "
                f"{first} Want to adjust your needs and try again?").strip()
    if not items:
        return ""
    top = PRODUCTS[items[0]["id"]]
    others = [PRODUCTS[i["id"]]["name"] for i in items[1:]]
    if kind == "fallback":
        msg = (f"My helpers couldn't agree on a fully reviewed answer, so here are the closest "
               f"matches straight from the catalog. The {top['name']} at ${top['price_usd']:,} "
               f"fits your budget and must-haves.")
    else:
        reason = items[0].get("reason", "").rstrip(".")
        if reason.lower().startswith("fits ") and ": " in reason:
            why = "What makes it a good fit: " + reason.split(": ", 1)[1] + "."
        else:
            why = reason + "."
        msg = (f"For {use}, I'd go with the {top['name']} at ${top['price_usd']:,}. {why} "
               f"The catch: {_lower_first(items[0].get('tradeoff', '').rstrip('.'))}.")
    if others:
        msg += (f" The {others[0]} and the {others[1]} are also worth a look."
                if len(others) == 2 else f" The {others[0]} is also worth a look.")
        msg += " Tap Compare to see them side by side."
    elif kind != "fallback":
        msg += f" It's the only {thing} in our catalog that meets all your needs."
    return msg
