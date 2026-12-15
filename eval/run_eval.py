"""Paired evaluation: one-pass (Finder + Recommender) vs the full review loop.

Runs every frozen case in cases.json both ways on the same catalog snapshot and
writes results.csv plus a summary. The automatic audit scores each displayed
outcome pass/fail on: hard constraints obeyed, every cited spec documented,
and an appropriate result or empty state. Fallbacks are recorded separately;
the team should also hand-audit the reason text for accuracy.

    python eval/run_eval.py              # uses live agents if GEMINI_API_KEY is set
    AGENT_MODE=simulated python eval/run_eval.py
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import controller  # noqa: E402
from agents import make_agents  # noqa: E402
from catalog import CATALOG, PRODUCTS, RULES, eligible, feature_ok, validate_needs  # noqa: E402


def audit(result, needs, expect):
    pool = {p["id"] for p in eligible(needs)}
    if expect == "no_match":
        return result["status"] == "no_match", "expected empty state"
    if result["status"] == "no_match":
        return False, "empty state when matches exist"
    if result["status"] == "fallback":
        return False, "fallback: no reviewed recommendation"
    cards = result["results"]
    if len(cards) != min(3, len(pool)):
        return False, f"{len(cards)} cards for {len(pool)} eligible"
    if len({c["id"] for c in cards}) != len(cards):
        return False, "duplicate card"
    feats = [RULES["categories"][needs["category"]]["features"][k] for k in needs["must_haves"]]
    for c in cards:
        p = PRODUCTS.get(c["id"])
        if p is None or c["id"] not in pool:
            return False, f"ineligible {c['id']}"
        if p["price_usd"] > needs["budget"] or not all(feature_ok(p, f) for f in feats):
            return False, f"constraint broken by {c['id']}"
        for f in c.get("evidence", []):
            if f not in ("price_usd", "price_date") and p["specs"].get(f) is None:
                return False, f"undocumented {f} cited for {c['id']}"
        if not c.get("reason") or not c.get("tradeoff"):
            return False, f"missing reason or trade-off for {c['id']}"
    return True, ""


def main():
    all_cases = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    cases = [c for c in all_cases if not c.get("seed_fault")]
    seeded = [c for c in all_cases if c.get("seed_fault")]
    rows, wins = [], {"one_pass": 0, "full": 0}
    for case in cases:
        needs = validate_needs(case["needs"])
        for label, one_pass in (("one_pass", True), ("full", False)):
            r = controller.run(needs, make_agents(), one_pass=one_pass,
                               seed_fault=case.get("seed_fault"), case_id=case["id"])
            ok, why = audit(r, needs, case.get("expect", "results"))
            wins[label] += ok
            rows.append({"case": case["id"], "variant": label, "pass": int(ok), "why": why,
                         "status": r["status"], "fallback": int(r["status"] == "fallback"),
                         "rounds": r["rounds"], "calls": r["calls"], "ms": r["elapsed_ms"],
                         "tokens": r["tokens"], "codes": " ".join(r["review_codes"])})
    out = Path(__file__).parent / "results.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    n = len(cases)
    full = [r for r in rows if r["variant"] == "full"]
    print(f"Catalog {CATALOG['version']}, {n} cases, agents: {make_agents().mode}")
    print(f"One-pass audited pass rate: {wins['one_pass']}/{n} = {100 * wins['one_pass'] / n:.0f}%")
    print(f"Full loop audited pass rate: {wins['full']}/{n} = {100 * wins['full'] / n:.0f}%")
    print(f"Difference: {100 * (wins['full'] - wins['one_pass']) / n:+.0f} percentage points (target: +15)")
    print(f"Full loop revision rate: {sum(r['rounds'] == 2 for r in full)}/{n}, "
          f"fallback use: {sum(r['fallback'] for r in full)}/{n}")
    print("Seeded faults (full loop):")
    for case in seeded:
        r = controller.run(validate_needs(case["needs"]), make_agents(),
                           seed_fault=case["seed_fault"], case_id=case["id"])
        reviews = [t.get("verdict") for t in r["trace"] if t["agent"] == "Reviewer"]
        ok = reviews[:1] == ["revise"] and len(reviews) == 2 and r["status"] in ("approved", "fallback")
        print(f"  {case['id']} {case['seed_fault']}: reviews={reviews} status={r['status']} "
              f"-> {'PASS' if ok else 'FAIL'} (return handoff, second review, valid stop)")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
