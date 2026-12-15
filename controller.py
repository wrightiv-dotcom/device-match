"""The controller: keeps one request's state and runs the review-and-revision loop.

Stops before any model call when nothing is eligible. Otherwise runs at most
two rounds, six calls, or 25 seconds, then shows approved results, labeled
fallback matches, or nothing.
"""
import logging
import os
import time

from catalog import (LIMITS, PRODUCTS, RULES, assistant_message, eligible, explain_no_match, fmt_value,
                     public_record, rank)
from agents import ADVISORY_CODES, SERVER_CODES, SimulatedAgents

log = logging.getLogger("devicematch")


class StopLimit(Exception):
    pass


def server_checks(draft, needs, allowed_ids):
    """Hard checks the server runs on every draft, independent of the Reviewer."""
    flags = []
    items = draft.get("items") or []
    expected = min(LIMITS["max_results"], len(allowed_ids))
    seen = set()

    def flag(code, pid, field, message, suggestion):
        flags.append({"code": code, "id": pid, "field": field,
                      "message": message, "suggestion": suggestion})

    if len(items) > LIMITS["max_results"]:
        flag("TOO_MANY", None, None, f"Draft lists {len(items)} items; the limit is 3.",
             "Keep the three best matches.")
    if len(items) < expected:
        flag("TOO_FEW", None, None, f"Draft lists {len(items)} items but {expected} eligible options exist.",
             f"Return {expected} options.")
    for it in items:
        pid = it.get("id")
        p = PRODUCTS.get(pid)
        if p is None:
            flag("UNKNOWN_ID", pid, None, f"{pid} is not in the catalog.",
                 "Replace it with an eligible catalog ID.")
            continue
        if pid not in allowed_ids:
            code = "OVER_BUDGET" if p["price_usd"] > needs["budget"] else "INELIGIBLE_ID"
            flag(code, pid, "price_usd" if code == "OVER_BUDGET" else None,
                 f"{p['name']} is not eligible for this request"
                 + (f" (${p['price_usd']:,} is over the ${needs['budget']:,.0f} budget)." if code == "OVER_BUDGET" else "."),
                 "Replace it with an eligible catalog ID.")
            continue
        if pid in seen:
            flag("DUPLICATE", pid, None, f"{p['name']} appears more than once.",
                 "Use a different eligible device for the repeated card.")
        seen.add(pid)
        if not (it.get("reason") or "").strip():
            flag("MISSING_REASON", pid, None, "Card has no reason.", "Explain the fit in one sentence.")
        if not (it.get("tradeoff") or "").strip():
            flag("MISSING_TRADEOFF", pid, None, "Card has no trade-off.", "Name one honest downside.")
        for field in it.get("evidence") or []:
            if field in ("price_usd", "price_date"):
                continue
            if p["specs"].get(field) is None:
                label = RULES["fields"].get(field, {}).get("label", field)
                flag("MISSING_EVIDENCE", pid, field,
                     f"The draft cites {label.lower()} for {p['name']}, but the catalog does not record it.",
                     f"Remove the {label.lower()} claim or choose a device that documents it.")
        if not it.get("evidence"):
            flag("MISSING_EVIDENCE", pid, None, "Card lists no evidence fields.",
                 "Cite the spec fields the reason relies on.")
    msg = draft.get("message") or ""
    if msg:
        in_draft = {it.get("id") for it in items}
        for p in PRODUCTS.values():
            if p["category"] == needs["category"] and p["id"] not in in_draft and p["name"] in msg:
                flag("UNSUPPORTED_CLAIM", p["id"], "message",
                     f"The chat message mentions {p['name']}, which is not one of the picks.",
                     "Only talk about the recommended devices.")
    if items and draft.get("top_pick") != items[0].get("id"):
        flag("TOP_PICK_INVALID", draft.get("top_pick"), None, "Top pick is not the first card.",
             "Make the top pick the first ranked item.")
    return flags


def spec_text(field, v):
    if v is True:
        return "yes"
    if v is False:
        return "no"
    x = fmt_value(field, v)
    unit = RULES["fields"][field]["unit"]
    return str(x) if isinstance(x, str) or not unit else f"{x} {unit}"


def fallback_results(needs, pool):
    """Basic matches built only from verified catalog fields."""
    cat = RULES["categories"][needs["category"]]
    weights = cat["uses"][needs["use"]]["weights"]
    out = []
    for p in rank(pool, needs)[:LIMITS["max_results"]]:
        facts = [f"{RULES['fields'][f]['label']}: {spec_text(f, p['specs'][f])}" for f in weights
                 if p["specs"].get(f) is not None][:2]
        out.append({"id": p["id"],
                    "reason": ("Matches your category, budget, and must-haves. Catalog lists "
                               + "; ".join(facts) + ".") if facts
                    else "Matches your category, budget, and must-haves.",
                    "tradeoff": "Basic match: not reviewed by the AI helpers.",
                    "evidence": sorted(set([f for f in weights if p["specs"].get(f) is not None] + ["price_usd"]))})
    return out


def _cards(items, needs):
    cards = []
    for rank_no, it in enumerate(items, 1):
        rec = public_record(PRODUCTS[it["id"]])
        rec.update(rank=rank_no, reason=it["reason"], tradeoff=it["tradeoff"],
                   evidence=it.get("evidence", []))
        cards.append(rec)
    return cards


def run(raw_needs, agents=None, *, one_pass=False, seed_fault=None, case_id=None, clock=time.monotonic):
    """Run one request. `raw_needs` must already be validated by catalog.validate_needs."""
    needs = raw_needs
    agents = agents or SimulatedAgents()
    start = clock()
    state = {"needs": needs, "round": 0, "calls": 0, "tokens": 0, "trace": [],
             "candidate_ids": [], "draft": None, "issues": [], "seen_codes": set()}
    pool = eligible(needs)
    allowed = {p["id"] for p in pool}
    base = {"mode": "one_pass" if one_pass else agents.mode, "needs": needs,
            "catalog_version": None, "seeded_fault": seed_fault}

    def finish(status, items, review_status, notice=None, extra=None, message=None):
        elapsed = int((clock() - start) * 1000)
        codes = sorted(state["seen_codes"])
        log.info("case=%s status=%s mode=%s rounds=%d calls=%d codes=%s ms=%d tokens=%d",
                 case_id or "-", status, base["mode"], state["round"], state["calls"],
                 ",".join(codes) or "none", elapsed, state["tokens"])
        kind = {"approved": "approved", "fallback": "fallback"}.get(status, "no_match")
        msg = (message or "").strip() or assistant_message(
            needs, items, kind, (extra or {}).get("no_match_reasons"))
        out = dict(base, status=status, results=_cards(items, needs), assistant_message=msg,
                   top_pick_id=items[0]["id"] if items else None,
                   rounds=state["round"], calls=state["calls"], tokens=state["tokens"],
                   elapsed_ms=elapsed, review_status=review_status, review_codes=codes,
                   trace=state["trace"], notice=notice, eligible_count=len(pool))
        out.update(extra or {})
        return out

    if not pool:
        state["trace"].append({"agent": "Controller", "round": 0,
                               "summary": "No eligible devices. Stopped before any model call."})
        return finish("no_match", [], "not run", extra={"no_match_reasons": explain_no_match(needs)})

    state["trace"].append({"agent": "Controller", "round": 0,
                           "summary": f"{len(pool)} device(s) pass the category, budget, and must-have filters."})

    def call(agent_name, fn, *args, **kw):
        if state["calls"] >= LIMITS["max_calls"]:
            raise StopLimit("call limit")
        if clock() - start > LIMITS["time_limit_s"]:
            raise StopLimit("time limit")
        if hasattr(agents, "timeout"):
            agents.timeout = max(1.0, LIMITS["time_limit_s"] - (clock() - start))
        state["calls"] += 1
        result, tokens = fn(*args, **kw)
        state["tokens"] += tokens or 0
        if clock() - start > LIMITS["time_limit_s"]:
            raise StopLimit("time limit")
        return result

    try:
        max_rounds = 1 if one_pass else LIMITS["max_rounds"]
        while state["round"] < max_rounds:
            state["round"] += 1
            r = state["round"]
            issues = state["issues"]

            found = call("Finder", agents.finder, needs, pool, issues)
            ids = [i for i in dict.fromkeys(found.get("candidate_ids") or []) if i in allowed]
            if not ids:
                ids = [p["id"] for p in rank(pool, needs)[:LIMITS["max_candidates"]]]
            # Keep enough candidates to fill every slot that eligible devices allow.
            need = min(LIMITS["max_results"], len(pool))
            if len(ids) < need:
                ids += [p["id"] for p in rank(pool, needs) if p["id"] not in ids][:need - len(ids)]
            state["candidate_ids"] = ids
            state["trace"].append({"agent": "Finder", "round": r, "summary": found.get("notes", ""),
                                   "candidate_ids": ids})

            cands = [PRODUCTS[i] for i in ids]
            draft = call("Recommender", agents.recommender, needs, cands, issues,
                         seed_fault=seed_fault if r == 1 else None)
            state["draft"] = draft
            state["trace"].append({"agent": "Recommender", "round": r,
                                   "summary": draft.get("summary", ""),
                                   "draft_ids": [it.get("id") for it in draft.get("items", [])],
                                   "seeded_fault": draft.get("seeded_fault")})

            flags = server_checks(draft, needs, allowed)
            if one_pass:
                # One-pass baseline: no Reviewer, no revision. Server checks still run.
                state["issues"] = flags
                state["seen_codes"].update(i["code"] for i in flags)
                state["trace"].append({"agent": "Server checks", "round": r,
                                       "summary": "Passed." if not flags else f"{len(flags)} problem(s) found.",
                                       "issues": flags})
                if not flags:
                    return finish("approved", draft["items"], "server checks only",
                                  message=draft.get("message"))
                return finish("fallback", fallback_results(needs, pool), "server checks failed",
                              notice="One-pass draft failed server checks. Showing basic matches from verified catalog fields.")

            records = {it.get("id"): PRODUCTS[it["id"]] for it in draft.get("items", [])
                       if it.get("id") in PRODUCTS}
            review = call("Reviewer", agents.reviewer, needs, draft, records, flags,
                          eligible_count=len(pool))
            draft_ids = {it.get("id") for it in draft.get("items", [])}
            # The server is the authority on hard rules (counts, IDs, budget, duplicates), so
            # Reviewer issues of those kinds, or about products not in the draft, are dropped.
            issues = [i for i in (review.get("issues") or [])
                      if i.get("code") not in SERVER_CODES
                      and (i.get("id") is None or i.get("id") in draft_ids)]
            # Server flags always count, whatever the Reviewer says.
            keys = {(i["code"], i.get("id"), i.get("field")) for i in issues}
            issues += [f for f in flags if (f["code"], f.get("id"), f.get("field")) not in keys]
            state["issues"] = issues
            state["seen_codes"].update(i["code"] for i in issues)
            # A "revise" verdict must name at least one valid issue to block approval.
            approved = not flags and not issues
            # Advisory issues (style, e.g. WEAK_REASON) earn one revision but never force a
            # fallback: if only they remain on the last round, approve with the notes shown.
            advisory_only = not flags and issues and all(i.get("code") in ADVISORY_CODES for i in issues)
            last = r >= max_rounds
            verdict = "approve" if approved else ("approve_notes" if advisory_only and last else "revise")
            state["trace"].append({"agent": "Reviewer", "round": r,
                                   "summary": review.get("summary", ""),
                                   "verdict": verdict, "issues": issues})
            if approved:
                return finish("approved", draft["items"],
                              "approved" if r == 1 else "approved after revision",
                              message=draft.get("message"))
            if verdict == "approve_notes":
                return finish("approved", draft["items"], "approved with notes",
                              message=draft.get("message"))
            if r < max_rounds:
                state["trace"].append({"agent": "Controller", "round": r,
                                       "summary": f"Returned {len(issues)} issue(s) to Finder and Recommender for round {r + 1}."})
        reason = "The second review still found problems."
    except StopLimit as e:
        reason = f"Stopped at the {e}."
    except Exception as e:  # API failure, bad JSON, network error
        log.warning("agent error case=%s type=%s detail=%s", case_id or "-", type(e).__name__,
                    str(getattr(e, "code", "")) + " " + str(getattr(e, "status", "") or ""))
        if os.environ.get("DEBUG_AGENT_ERRORS"):
            log.warning("agent error message: %s", str(e)[:500])
        reason = "An AI helper was unavailable."
    state["trace"].append({"agent": "Controller", "round": state["round"],
                           "summary": reason + " Showing basic matches from verified catalog fields."})
    return finish("fallback", fallback_results(needs, pool), "fallback",
                  notice=reason + " These basic matches come straight from the catalog and were not reviewed by the AI helpers.")
