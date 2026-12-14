"""Tests for src/engine/cleaning.py, classification.py, and forecast.py."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import config
from src.engine.classification import classify_parts
from src.engine.cleaning import match_part_name, resolve_part_aliases
from src.engine.forecast import croston_sba, evaluate_forecast_models, forecast_parts


def test_resolve_part_aliases_exact_and_tfidf():
    parts_df = pd.DataFrame(
        [
            {"part_id": "PRT-101", "part_name": "Bearing 6205-2RS"},
            {"part_id": "PRT-201", "part_name": "Hydraulic Seal Kit HSK-40"},
        ]
    )
    aliases_df = pd.DataFrame(
        [
            {"raw_name": "6205 BRG", "part_id": "PRT-101"},
            {"raw_name": "Hyd Seal Kit 40", "part_id": "PRT-201"},
        ]
    )
    records = pd.DataFrame(
        [
            {"raw_name": "6205 BRG", "qty": 2},
            {"raw_name": "Bearing 6205-2RS", "qty": 1},
            {"raw_name": "Bearng 6205 2RS", "qty": 3},  # typo -> TF-IDF char n-gram match
            {"raw_name": "Completely Unknown XYZ Widget 999", "qty": 1},
        ]
    )
    resolved, report = resolve_part_aliases(records, aliases_df, parts_df, similarity_threshold=0.50)
    assert resolved.loc[0, "part_id"] == "PRT-101"
    assert resolved.loc[0, "alias_match_method"] == "exact_alias"
    assert resolved.loc[1, "part_id"] == "PRT-101"
    assert resolved.loc[1, "alias_match_method"] == "exact_part_name"
    assert resolved.loc[2, "part_id"] == "PRT-101"
    assert resolved.loc[2, "alias_match_method"] == "tfidf_cosine"
    assert resolved.loc[2, "alias_similarity"] >= 0.50
    assert pd.isna(resolved.loc[3, "part_id"])
    assert resolved.loc[3, "alias_match_method"] == "unresolved"
    assert len(report) == 4

    single = match_part_name("Hyd Seal HSK 40", aliases_df, parts_df, similarity_threshold=0.50)
    assert single["part_id"] == "PRT-201"


def test_classify_parts_abc_ved_fsn_and_edge_cases():
    parts_df = pd.DataFrame(
        [
            {"part_id": "P_HIGH", "part_name": "High Val", "unit_cost": 1000.0, "ved_class": "V"},
            {"part_id": "P_MED", "part_name": "Med Val", "unit_cost": 100.0, "ved_class": "E"},
            {"part_id": "P_ZERO", "part_name": "Zero Demand", "unit_cost": 50.0, "ved_class": "V"},
            {"part_id": "P_SHORT", "part_name": "Short Hist", "unit_cost": 200.0, "ved_class": "BAD"},
        ]
    )
    months = pd.date_range("2014-11-01", "2015-10-01", freq="MS").strftime("%Y-%m-%d").tolist()
    rows = []
    for m in months:
        rows.append({"part_id": "P_HIGH", "month": m, "qty": 10})  # 120 * 1000 = 120,000
        rows.append({"part_id": "P_MED", "month": m, "qty": 2 if m in months[-2:] else 0})  # 4 * 100 = 400
        rows.append({"part_id": "P_ZERO", "month": m, "qty": 0})
    # P_SHORT has only 2 months
    rows.append({"part_id": "P_SHORT", "month": "2015-09-01", "qty": 1})
    rows.append({"part_id": "P_SHORT", "month": "2015-10-01", "qty": 1})
    # Future month that must be ignored
    rows.append({"part_id": "P_ZERO", "month": "2015-11-01", "qty": 999})

    cons_df = pd.DataFrame(rows)
    cls = classify_parts(parts_df, cons_df, as_of_date="2015-10-31").set_index("part_id")

    assert cls.loc["P_HIGH", "abc_class"] == "A"
    assert cls.loc["P_HIGH", "fsn_class"] == "F"
    assert cls.loc["P_HIGH", "ved_weight"] == 1.0

    assert cls.loc["P_MED", "abc_class"] in ("B", "C")
    assert cls.loc["P_MED", "fsn_class"] == "S"

    assert cls.loc["P_ZERO", "abc_class"] == "C"
    assert cls.loc["P_ZERO", "fsn_class"] == "N"
    assert bool(cls.loc["P_ZERO", "is_slow_vital"]) is True

    assert cls.loc["P_SHORT", "abc_class"] == "B"
    assert "abc_insufficient_history" in cls.loc["P_SHORT", "data_quality_warnings"]
    assert cls.loc["P_SHORT", "ved_class"] == "E"
    assert "invalid_or_missing_ved_defaulted_E" in cls.loc["P_SHORT", "data_quality_warnings"]


def test_croston_sba_variants():
    assert croston_sba([])["method"] == "no_history"
    assert croston_sba([])["monthly_forecast"] is None

    z = croston_sba([0, 0, 0, 0])
    assert z["method"] == "zero_demand"
    assert z["monthly_forecast"] == 0.0
    assert z["zero_demand"] is True

    fb = croston_sba([0, 0, 3, 0])
    assert fb["method"] == "mean_fallback"
    assert fb["monthly_forecast"] == pytest.approx(0.75)

    short = croston_sba([2, 0])
    assert "low_confidence_history" in short["warnings"]

    sba = croston_sba([0, 4, 0, 4, 0, 4, 0, 4])
    assert sba["method"] == "croston_sba"
    assert sba["monthly_forecast"] > 0.0
    assert sba["monthly_forecast"] < 4.0


def test_forecast_parts_load_clip_risk_uplift_and_spike():
    parts_df = pd.DataFrame(
        [
            {"part_id": "P1", "part_name": "Bearing", "unit_cost": 50.0, "repair_qty": 2},
            {"part_id": "P_NONE", "part_name": "New Part", "unit_cost": 20.0, "repair_qty": 1},
        ]
    )
    months = pd.date_range("2015-01-01", "2015-10-01", freq="MS").strftime("%Y-%m-%d").tolist()
    cons_rows = [{"part_id": "P1", "month": m, "qty": 2 if i < 9 else 15} for i, m in enumerate(months)]
    cons_df = pd.DataFrame(cons_rows)

    assets_df = pd.DataFrame([{"asset_id": 1, "line_id": "L1"}, {"asset_id": 2, "line_id": "L1"}])
    pam_df = pd.DataFrame([{"part_id": "P1", "asset_id": 1}, {"part_id": "P1", "asset_id": 2}])
    # Extreme schedule -> load_factor must clip at 1.5
    sched_df = pd.DataFrame(
        [
            {"line_id": "L1", "week_start": "2015-09-07", "load_pct": 50.0},
            {"line_id": "L1", "week_start": "2015-11-09", "load_pct": 140.0},
        ]
    )
    ah_df = pd.DataFrame(
        [
            {"asset_id": 1, "failure_risk_index": 0.8},
            {"asset_id": 2, "failure_risk_index": 0.2},
        ]
    )

    fc = forecast_parts(parts_df, cons_df, sched_df, pam_df, assets_df, ah_df, as_of_date="2015-10-31").set_index("part_id")
    assert fc.loc["P1", "load_factor"] == pytest.approx(config.LOAD_FACTOR_MAX)
    assert fc.loc["P1", "d_risk_uplift"] == pytest.approx(0.8 * 2 / 30.0, rel=1e-4)
    assert fc.loc["P1", "d_adj"] == pytest.approx(
        fc.loc["P1", "d_base"] * 1.5 + fc.loc["P1", "d_risk_uplift"], abs=1e-4
    )
    assert fc.loc["P1", "p90_demand"] >= fc.loc["P1", "p50_demand"]
    assert bool(fc.loc["P1", "spike_flag"]) is True

    assert pd.isna(fc.loc["P_NONE", "d_adj"])
    assert "no_history" in fc.loc["P_NONE", "data_quality_warnings"]

    bench = evaluate_forecast_models(parts_df, cons_df, as_of_date="2015-10-31")
    assert bench["croston_sba_wape"] is not None
    assert bench["naive_mean_wape"] is not None
