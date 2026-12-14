"""Tests for the 5 high-impact shortlist upgrades: 3-policy backtest, override feedback, root_cause extraction, and RAG ablation."""

from __future__ import annotations

from pathlib import Path
import pandas as pd

import config
from api import db
from src.assistant.note_extractor import extract_note_features
from src.assistant.rag import evaluate_rag_golden_set
from src.assistant.tools import build_planner_state
from src.data.validate import validate_processed_dir
from src.engine.backtest import run_rolling_backtest


def test_three_policy_rolling_backtest_with_expedite_and_cumulative():
    tables, _ = validate_processed_dir(config.PROCESSED_DATA_DIR, as_of_date=config.AS_OF_DATE)
    bt = run_rolling_backtest(tables, cutoff_dates=["2015-08-31", "2015-09-30"])
    assert len(bt["cumulative_stockouts"]) == 2
    s = bt["summary"]
    for key in (
        "policy_a_total_stockouts",
        "policy_c_minmax_total_stockouts",
        "policy_b_total_stockouts",
        "policy_a_total_expedite_cost",
        "policy_c_minmax_total_expedite_cost",
        "policy_b_total_expedite_cost",
        "policy_b_stockouts_mean",
        "policy_b_stockouts_std",
    ):
        assert key in s
    first_pc = bt["cutoffs"][0]["policy_comparison"]
    assert "policy_c_minmax" in first_pc
    assert "estimated_expedite_cost" in first_pc["policy_b_planner_mc_rop"]


def test_override_reason_codes_and_feedback_loop(tmp_path: Path):
    db_path = tmp_path / "test_state.db"
    parts_df = pd.DataFrame(
        [
            {"part_id": "PRT-101", "ved_class": "V"},
            {"part_id": "PRT-203", "ved_class": "D"},
        ]
    )
    db.save_override("PRT-203", "reject", reason="Low priority defer", reason_code="low_criticality_defer", db_path=db_path)
    db.save_override("PRT-203", "edit", edited_qty=2, reason="Reduced qty", reason_code="budget_constraint", db_path=db_path)
    db.save_override("PRT-101", "approve", reason="Approved", reason_code="approved_as_is", db_path=db_path)

    fb = db.get_override_feedback(parts_df=parts_df, db_path=db_path)
    assert fb["by_ved_class"]["D"]["override_rate"] == 1.0
    assert fb["by_ved_class"]["V"]["override_rate"] == 0.0
    assert fb["by_reason_code"]["low_criticality_defer"] == 1
    assert fb["by_reason_code"]["budget_constraint"] == 1
    assert any(f["part_id"] == "PRT-203" and f["reject_or_edit_count"] >= 2 for f in fb["disagreement_flags"])


def test_note_extraction_includes_root_cause():
    notes_df = pd.DataFrame(
        [
            {"note_id": "NOTE-1", "asset_id": 5, "date": "2015-10-10", "text": "High vibration spike on bearing comp1. Breakdown repair."},
            {"note_id": "NOTE-2", "asset_id": 5, "date": "2015-10-12", "text": "Seal weep and pressure drop on comp2. Preventive."},
        ]
    )
    feats = extract_note_features(notes_df, as_of_date="2015-10-31", use_llm=False)
    assert feats[0].root_cause == "lubrication_or_bearing_fatigue"
    assert feats[1].root_cause == "seal_degradation_pressure_fatigue"


def test_rag_ablation_reports_bm25_dense_and_hybrid():
    state = build_planner_state(as_of_date=config.AS_OF_DATE, use_gemini_embeddings=False)
    metrics = evaluate_rag_golden_set(state["retriever"], top_k=5)
    assert 0.0 <= metrics["bm25_recall_at_k"] <= 1.0
    assert 0.0 <= metrics["dense_recall_at_k"] <= 1.0
    assert metrics["recall_at_k"] >= max(metrics["bm25_recall_at_k"], metrics["dense_recall_at_k"]) or metrics["recall_at_k"] >= 0.90
