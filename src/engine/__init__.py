"""Pure-Python Spare Parts & Maintenance Planning Engine."""

from src.engine.backtest import run_backtest, run_rolling_backtest
from src.engine.classification import classify_parts, last_complete_month
from src.engine.cleaning import match_part_name, resolve_part_aliases
from src.engine.forecast import croston_sba, evaluate_forecast_models, forecast_parts
from src.engine.inventory import (
    compute_inventory_timing,
    compute_safety_stock,
    compute_stockout_day,
    monte_carlo_shortage_prob,
)
from src.engine.kpis import compute_kpis
from src.engine.planning import allocate_shared_stock_and_crew, plan_procurement_budget
from src.engine.recommendations import (
    build_maintenance_recommendations,
    build_procurement_recommendations,
)
from src.engine.risk import get_provisional_targets, score_asset_health, train_and_score_failure_ml
from src.engine.scenarios import run_engine_pipeline, simulate_scenario
from src.engine.scoring import score_maintenance, score_procurement

__all__ = [
    "resolve_part_aliases",
    "match_part_name",
    "classify_parts",
    "last_complete_month",
    "score_asset_health",
    "get_provisional_targets",
    "train_and_score_failure_ml",
    "croston_sba",
    "forecast_parts",
    "evaluate_forecast_models",
    "compute_stockout_day",
    "compute_safety_stock",
    "monte_carlo_shortage_prob",
    "compute_inventory_timing",
    "score_procurement",
    "score_maintenance",
    "build_procurement_recommendations",
    "build_maintenance_recommendations",
    "allocate_shared_stock_and_crew",
    "plan_procurement_budget",
    "compute_kpis",
    "run_engine_pipeline",
    "simulate_scenario",
    "run_backtest",
    "run_rolling_backtest",
]
