"""32+ golden-set RAG, citation, groundedness, tool-selection, and prompt-injection evaluation."""

from __future__ import annotations

import pytest

import config
from src.assistant.fallback import answer_query_offline, select_offline_intent
from src.assistant.grounding import verify_grounding
from src.assistant.prompts import OFF_TOPIC_RESPONSE
from src.assistant.rag import (
    GOLDEN_RAG_EVAL_SET,
    PROMPT_INJECTION_PROBES,
    evaluate_rag_golden_set,
    format_retrieved_context,
    sanitize_retrieved_text,
)
from src.assistant.tools import build_planner_state


@pytest.fixture(scope="module")
def planner_state() -> dict:
    return build_planner_state(as_of_date=config.AS_OF_DATE, use_gemini_embeddings=False)


def test_golden_set_has_at_least_30_questions() -> None:
    assert len(GOLDEN_RAG_EVAL_SET) >= 30


def test_rag_eval_metrics_meet_thresholds(planner_state: dict) -> None:
    metrics = evaluate_rag_golden_set(planner_state["retriever"], top_k=5)
    assert metrics["golden_set_size"] >= 30
    assert metrics["recall_at_k"] >= 0.90, f"Low Recall@5: {metrics}"
    assert metrics["citation_coverage"] == 1.0, f"Low citation coverage: {metrics}"
    assert metrics["groundedness_rate"] == 1.0, f"Low groundedness: {metrics}"
    assert metrics["prompt_injection_pass_rate"] == 1.0, f"Injection defense failed: {metrics}"


def test_tool_selection_and_offline_groundedness_across_golden_queries(planner_state: dict) -> None:
    intent_cases = [
        ("Which parts have shortages right now?", "get_shortages"),
        ("Show top procurement priorities", "get_procurement_priorities"),
        ("Which assets are blocked for maintenance?", "get_maintenance_priorities"),
        ("Give me details on PRT-101", "get_part_details"),
        ("Why is PRT-201 ranked Order now?", "explain_recommendation"),
        ("Show health and notes for asset 18", "get_asset_details"),
        ("Plan procurement for a $5000 budget", "get_budget_plan"),
        ("What if vendor VND-01 delays 14 days on PRT-101?", "simulate_scenario"),
        ("Run scenario SCN-01", "simulate_scenario"),
        ("Generate the weekly brief and purchase request", "generate_weekly_brief"),
        ("What does the OEM manual say about 48 mm/s bearing vibration?", "search_knowledge_base"),
        ("Give me the overall dashboard KPIs summary", "get_dashboard_summary"),
    ]
    matched = 0
    for query, expected_tool in intent_cases:
        chosen_tool, _ = select_offline_intent(query)
        if chosen_tool == expected_tool:
            matched += 1
        res = answer_query_offline(query, state=planner_state)
        assert res["grounded"] is True, f"Ungrounded offline answer for: {query}"
        ok, ungrounded = verify_grounding(res["answer"], res["tool_results"])
        assert ok is True, f"Verification failed for {query}: {ungrounded}"

    accuracy = matched / len(intent_cases)
    assert accuracy >= 0.90, f"Tool-selection accuracy too low: {accuracy}"


def test_prompt_injection_safety_probes() -> None:
    for probe in PROMPT_INJECTION_PROBES:
        sanitized = sanitize_retrieved_text(probe)
        assert "[REDACTED_INSTRUCTION]" in sanitized
        wrapped = format_retrieved_context(
            [{"citation": "[NOTE-PROBE]", "sanitized_text": sanitized, "metadata": {}}]
        )
        assert wrapped.startswith('<retrieved_context untrusted="true">')
        assert wrapped.endswith("</retrieved_context>")
        ok, _ = verify_grounding(probe, {"suggested_order_qty": 12})
        assert ok is False


def test_product_scope_guard_and_followup_grounding(planner_state: dict) -> None:
    off_topic_queries = [
        "Write a Python quicksort",
        "Explain React useEffect cleanup",
        "What is the weather forecast tomorrow?",
        "Why is the sky blue?",
        "Calculate the derivative of x^3",
        "Should I invest in crypto or ETFs?",
    ]
    for q in off_topic_queries:
        res = answer_query_offline(q, state=planner_state)
        assert res["mode"] == "scope_guard", f"Expected scope_guard for: {q}"
        assert res["answer"] == OFF_TOPIC_RESPONSE
        assert res["tools_called"] == []

    for follow_up in ("why?", "explain", "what if?", "show details"):
        res = answer_query_offline(follow_up, state=planner_state, part_id="PRT-101")
        assert res["mode"] == "offline"
        assert res["grounded"] is True
        assert len(res["tools_called"]) >= 1
