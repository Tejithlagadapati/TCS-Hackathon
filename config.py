"""Centralized configuration, weights, thresholds, and paths for the Maintenance Planner."""

from __future__ import annotations

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
RAW_DATA_DIR = ROOT_DIR
PROCESSED_DATA_DIR = ROOT_DIR / "data" / "processed"

AS_OF_DATE = "2015-10-31"
RNG_SEED = 42
DAYS_PER_MONTH = 30
UNKNOWN_RISK = 0.3

# Classification (Section 1)
ABC_THRESHOLDS = (0.80, 0.95, 1.00)
VED_WEIGHTS = {"V": 1.0, "E": 0.6, "D": 0.2}
ASSET_CRITICALITY_WEIGHTS = {"A": 1.0, "B": 0.6, "C": 0.3}

# Demand forecasting (Section 2)
CROSTON_ALPHA = 0.1
DEFAULT_BASELINE_LOAD = 70.0
DEFAULT_CV = 0.5
LOAD_FACTOR_MIN = 0.5
LOAD_FACTOR_MAX = 1.5

# Asset health (Section 3)
RECENT_DAYS = 7
BASELINE_START_DAYS = 90
BASELINE_END_DAYS = 14
MIN_READINGS = 12
MIN_BASELINE_DAYS = 30
Z_FULL = 4.0
ERR_FULL = 5
EPSILON = 1e-6
HEALTH_WEIGHT_SENSOR = 0.70
HEALTH_WEIGHT_ERROR = 0.30

# Failure horizon & active risk (Sections 4, 9)
RISK_ACTIVE = 0.5
MIN_EVENTS = 10
EVIDENCE_RATE = 0.25

# Inventory & lead-time gaps (Sections 5, 6)
OVERDUE_PO_DELAY_DAYS = 7
DEFAULT_LEAD_TIME_DAYS = 45.0
DEFAULT_ON_TIME_RATE = 0.8
DEFAULT_LEAD_TIME_STD_RATIO = 0.25
SERVICE_LEVEL_Z = {"V": 2.33, "E": 1.645, "D": 1.28}
REVIEW_DAYS = 14
OVERSTOCK_COVER_DAYS = 180

# Scoring & emergency overrides (Sections 7, 8)
S_SAFE = 30.0
L_REF = 60.0
PROCUREMENT_WEIGHTS = {
    "criticality": 0.40,
    "stockout": 0.25,
    "failure": 0.20,
    "lead_time": 0.15,
}
MAINTENANCE_WEIGHTS = {
    "sensor_anomaly": 0.50,
    "asset_criticality": 0.30,
    "error_score": 0.20,
}
OVERRIDE_FLOORS = {"E1": 90.0, "E2": 85.0, "E3": 80.0}
PO_COVER_DAYS = 7
IMMINENT_DAYS = 14

# Planning, exposure & backtest (Sections 9, 10, 12)
OPERATING_HOURS_PER_DAY = 16
EVAL_WINDOW_DAYS = 30
FLAG_THRESHOLD = 0.5
CAPACITY_K = 10
CREW_HOURS_LIMIT = 40.0

# Simulation, persistence, vector store & cost parameters
MC_SIMULATIONS = 2000
MAX_AGENT_STEPS = 4
SQLITE_DB_PATH = ROOT_DIR / "data" / "planner_state.db"
VECTOR_STORE_DIR = ROOT_DIR / "data" / "vector_store"
HOLDING_COST_RATE = 0.20
ORDER_FIXED_COST = 50.0
EXPEDITE_PREMIUM_RATE = 0.35
RISK_UPLIFT_HORIZON_DAYS = 30
SPIKE_RATIO_THRESHOLD = 2.0
