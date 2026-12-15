"""Acceptance tests from the proposal's test table. Run: python -m pytest -q"""
import os
import sys
from pathlib import Path

import pytest

os.environ["AGENT_MODE"] = "simulated"  # tests never call the paid API
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import controller  # noqa: E402
from agents import SEEDED_FAULTS, SimulatedAgents  # noqa: E402
from app import app  # noqa: E402
from catalog import CATALOG, FormError, PRODUCTS, validate_needs  # noqa: E402

SCHOOL = {"category": "laptops", "budget": 700, "use": "school", "must_haves": ["ram_16"]}


def run(raw, **kw):
    return controller.run(validate_needs(raw), SimulatedAgents(), **kw)


def test_catalog_has_30_entries_across_three_categories():
    cats = [p["category"] for p in CATALOG["products"]]
    assert len(cats) == 30
    assert {c: cats.count(c) for c in set(cats)} == {"laptops": 10, "tablets": 10, "headphones": 10}


def test_school_laptop_16gb_under_700():
    r = run(SCHOOL)
    assert r["status"] == "approved"
    assert 1 <= len(r["results"]) <= 3
    for c in r["results"]:
        assert c["price_usd"] <= 700
        assert c["specs"]["ram_gb"] >= 16
        assert c["retailer_url"] and c["price_date"]
    assert r["top_pick_id"] == r["results"][0]["id"]
    assert r["results"][0]["reason"]


def test_assistant_talks_about_its_picks():
    r = run(SCHOOL)
    msg = r["assistant_message"]
    assert r["results"][0]["name"] in msg and "$" in msg
    nm = run({"category": "laptops", "budget": 300, "use": "school", "must_haves": []})
    assert nm["assistant_message"].startswith("I couldn't find")


def test_message_naming_a_product_that_is_not_a_pick_is_flagged():
    draft = {"items": [{"id": "lap-002", "reason": "Good for school work here.", "tradeoff": "Heavy.",
                        "evidence": ["ram_gb"]}], "top_pick": "lap-002",
             "message": "Get the Acer Aspire 5 15, or the Apple MacBook Air 13 (M4)."}
    flags = controller.server_checks(draft, validate_needs(SCHOOL), {"lap-002"})
    assert any(f["field"] == "message" and f["id"] == "lap-001" for f in flags)


def test_no_match_makes_zero_model_calls_and_explains():
    r = run({"category": "laptops", "budget": 700, "use": "gaming", "must_haves": ["gpu"]})
    assert r["status"] == "no_match"
    assert r["calls"] == 0
    assert r["no_match_reasons"]


def test_unknown_must_have_value_does_not_qualify():
    # lap-006 has no recorded weight, so it can never satisfy "Under 3.5 lb".
    r = run({"category": "laptops", "budget": 2000, "use": "travel", "must_haves": ["light"]})
    assert "lap-006" not in [c["id"] for c in r["results"]]


def test_one_or_two_eligible_shows_only_that_many():
    r = run({"category": "laptops", "budget": 900, "use": "gaming", "must_haves": ["gpu"]})
    assert r["eligible_count"] == 1
    assert len(r["results"]) == 1


@pytest.mark.parametrize("fault", SEEDED_FAULTS)
def test_seeded_fault_is_returned_revised_and_stops(fault):
    r = run(SCHOOL, seed_fault=fault)
    assert r["rounds"] == 2, r["trace"]
    assert r["status"] == "approved"
    reviewers = [t for t in r["trace"] if t["agent"] == "Reviewer"]
    assert [t["verdict"] for t in reviewers] == ["revise", "approve"]
    assert any(t["agent"] == "Controller" and "Returned" in t["summary"] for t in r["trace"])
    assert r["calls"] <= 6


def test_weight_claim_without_evidence_is_flagged():
    r = run(SCHOOL, seed_fault="unsupported_weight")
    first_review = next(t for t in r["trace"] if t["agent"] == "Reviewer")
    assert any(i["code"] == "MISSING_EVIDENCE" for i in first_review["issues"])


def test_fabricated_id_rejected_and_final_uses_eligible_ids():
    r = run(SCHOOL, seed_fault="fabricated_id")
    assert all(c["id"] in PRODUCTS and c["price_usd"] <= 700 for c in r["results"])


class FailingAgents(SimulatedAgents):
    def reviewer(self, *a, **k):
        raise TimeoutError("simulated API timeout")


class AlwaysRejects(SimulatedAgents):
    def reviewer(self, needs, draft, records, flags, eligible_count=None):
        return {"verdict": "revise", "summary": "No.", "issues": [
            {"code": "UNSUPPORTED_CLAIM", "id": draft["items"][0]["id"], "field": None,
             "message": "Claim not in record.", "suggestion": "Remove it."}]}, 0


class OverStrictReviewer(SimulatedAgents):
    """Mimics the live failure: AI Reviewer objects that one result is too few."""
    def reviewer(self, needs, draft, records, flags, eligible_count=None):
        return {"verdict": "revise", "summary": "Too few.", "issues": [
            {"code": "TOO_FEW", "id": None, "field": None, "message": "Only one option.",
             "suggestion": "Add more."}]}, 0


def test_reviewer_cannot_override_server_on_hard_rules():
    r = controller.run(validate_needs({"category": "laptops", "budget": 900, "use": "gaming",
                                       "must_haves": ["gpu"]}), OverStrictReviewer())
    assert r["status"] == "approved" and len(r["results"]) == 1


class PickyReviewer(SimulatedAgents):
    """Always calls the first reason weak, the live failure seen on the demo site."""
    def reviewer(self, needs, draft, records, flags, eligible_count=None):
        return {"verdict": "revise", "summary": "Reason could be stronger.", "issues": [
            {"code": "WEAK_REASON", "id": draft["items"][0]["id"], "field": None,
             "message": "Could say more about school use.", "suggestion": "Mention battery."}]}, 0


def test_weak_reason_alone_revises_once_then_approves_with_notes():
    r = controller.run(validate_needs(SCHOOL), PickyReviewer())
    assert r["rounds"] == 2 and r["status"] == "approved"
    assert r["review_status"] == "approved with notes"
    assert r["trace"][-1]["verdict"] == "approve_notes"


def test_api_failure_renders_labeled_fallback():
    r = controller.run(validate_needs(SCHOOL), FailingAgents())
    assert r["status"] == "fallback" and r["notice"]
    assert all(c["price_usd"] <= 700 for c in r["results"])


def test_second_failed_review_falls_back_within_limits():
    r = controller.run(validate_needs(SCHOOL), AlwaysRejects())
    assert r["status"] == "fallback" and r["rounds"] == 2 and r["calls"] == 6


def test_time_limit_stops_the_loop():
    ticks = iter(range(0, 1000, 20))  # every clock read jumps 20 s
    r = controller.run(validate_needs(SCHOOL), SimulatedAgents(), clock=lambda: next(ticks))
    assert r["status"] == "fallback"
    assert r["calls"] < 6


def test_one_pass_baseline_skips_reviewer():
    r = run(SCHOOL, one_pass=True)
    assert r["calls"] == 2 and r["mode"] == "one_pass"
    assert not any(t["agent"] == "Reviewer" for t in r["trace"])


@pytest.mark.parametrize("bad", [
    {"category": "phones", "budget": 500},
    {"category": "laptops", "budget": "abc"},
    {"category": "laptops", "budget": 0},
    {"category": "laptops", "budget": 500, "must_haves": ["jetpack"]},
    "not an object",
])
def test_form_validation(bad):
    with pytest.raises(FormError):
        validate_needs(bad)


def test_chat_validation_and_simulated_handoff():
    from chat import ChatError, validate_chat
    with pytest.raises(ChatError):
        validate_chat({"messages": []})
    with pytest.raises(ChatError):
        validate_chat({"messages": [{"role": "assistant", "text": "hi"}]})
    req = validate_chat({"messages": [{"role": "user", "text": "x" * 5000}],
                         "pick_ids": ["lap-001", "fake-1"]})
    assert len(req["messages"][0]["text"]) == 600 and req["pick_ids"] == ["lap-001"]
    c = app.test_client()
    r = c.post("/api/chat", json={"messages": [{"role": "user", "text": "Which is lightest?"}]})
    assert r.get_json() == {"simulated": True}  # tests run without a model


class FakeChatAgents(SimulatedAgents):
    mode = "live"

    def chat(self, prompt, payload, schema):
        assert len(payload["catalog"]) == 30
        return {"reply": "Try the Acer Aspire 5 15 at $599.", "product_ids": ["nope"]}, 0


def test_chat_products_come_from_catalog():
    from chat import run_chat, validate_chat
    out = run_chat(validate_chat({"messages": [{"role": "user", "text": "cheap laptop?"}]}),
                   FakeChatAgents())
    assert [p["id"] for p in out["products"]] == ["lap-002"]
    assert out["products"][0]["price_usd"] == 599


def test_api_endpoint_and_seed_guard():
    c = app.test_client()
    assert c.get("/api/health").get_json()["ok"]
    assert c.post("/api/recommend", json={"category": "x"}).status_code == 400
    assert c.post("/api/recommend", json=dict(SCHOOL, seed_fault="nope")).status_code == 400
    r = c.post("/api/recommend", json=SCHOOL).get_json()
    assert r["status"] in ("approved", "fallback")
    assert c.post("/api/recommend", data="x" * 10000, content_type="application/json").status_code == 413
