"""Pydantic v2 request and response schemas for the Planner FastAPI backend."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field


TrafficLight = Literal["red", "amber", "green"]
OverrideAction = Literal["approve", "reject", "edit"]


class ProvenanceInfo(BaseModel):
    source: Literal["azure_pdm", "synthetic"] = Field(
        ..., description="Primary telemetry/failure data source.", examples=["azure_pdm"]
    )
    generated_tables: list[str] = Field(
        default_factory=list,
        description="Supply-side tables generated synthetically.",
        examples=[["parts", "vendors", "inventory", "notes"]],
    )
    generated_at: str = Field(
        ..., description="UTC timestamp when processed tables were built.", examples=["2026-12-14T08:09:32+00:00"]
    )
    banner_text: str = Field(
        ...,
        description="Plain-language provenance disclaimer shown in UI header.",
        examples=["Telemetry & failures: Azure PdM benchmark | Supply, costs & notes: synthetic prototype data."],
    )


class HealthResponse(BaseModel):
    status: Literal["ok"] = Field(default="ok", description="Service health status.")
    as_of_date: str = Field(..., description="Strict data cutoff date (YYYY-MM-DD).", examples=["2015-10-31"])
    provenance_source: str = Field(..., description="Data provenance source.", examples=["azure_pdm"])
    generated_tables: list[str] = Field(default_factory=list, description="Generated synthetic tables.")
    gemini_configured: bool = Field(..., description="Whether GEMINI_API_KEY is configured.")
    gemini_model: str = Field(
        default="",
        description="Active Gemini model name when GEMINI_API_KEY is configured, else empty string.",
        examples=["gemini-3.8-flash"],
    )
    warnings: list[str] = Field(default_factory=list, description="Validation or data-quality warnings.")
    counts: dict[str, int] = Field(
        default_factory=dict,
        description="Loaded entity counts (assets, parts, vendors, notes, scenarios).",
        examples=[{"assets": 100, "parts": 15, "vendors": 5, "notes": 120, "scenarios": 4}],
    )


class AlertFeedItem(BaseModel):
    alert_id: str = Field(..., description="Unique alert identifier.", examples=["ALT-PRT-101"])
    severity: TrafficLight = Field(..., description="Traffic-light severity.", examples=["red"])
    category: Literal["stockout", "asset_risk", "vendor_delay", "overstock", "data_quality"] = Field(
        ..., description="Alert category.", examples=["stockout"]
    )
    title: str = Field(..., description="Short plain-language alert title.", examples=["Bearing 6205-2RS stockout risk"])
    message: str = Field(..., description="Actionable explanation of the alert.")
    part_id: str | None = Field(default=None, description="Related part ID, if applicable.", examples=["PRT-101"])
    asset_id: int | None = Field(default=None, description="Related asset ID, if applicable.", examples=[5])
    rule_id: str | None = Field(default=None, description="Triggering rule ID (e.g., E1, E2, E3).", examples=["E1"])


class HeatmapCell(BaseModel):
    line_id: str = Field(..., description="Production line identifier.", examples=["L1_Machining"])
    criticality: Literal["A", "B", "C"] = Field(..., description="Asset criticality tier.", examples=["A"])
    asset_count: int = Field(..., ge=0, description="Total assets in this line x criticality cell.")
    at_risk_count: int = Field(..., ge=0, description="Assets with failure_risk_index >= RISK_ACTIVE.")
    avg_risk_index: float = Field(..., ge=0.0, le=1.0, description="Mean heuristic failure-risk index (0-1).")
    max_risk_index: float = Field(..., ge=0.0, le=1.0, description="Maximum heuristic failure-risk index (0-1).")
    status: Literal["critical", "warning", "healthy"] = Field(..., description="Cell health classification.")


class UrgentActionItem(BaseModel):
    id: str = Field(..., description="Unique item key.", examples=["PRT-101"])
    kind: Literal["part", "asset"] = Field(..., description="Whether this action targets a spare part or an asset.")
    part_id: str | None = Field(default=None, description="Part ID for drill-down drawer.")
    asset_id: int | None = Field(default=None, description="Asset ID for maintenance focus.")
    title: str = Field(..., description="Human-readable item name.")
    tier_or_status: str = Field(..., description="Procurement tier or maintenance status.", examples=["Order now"])
    priority_score: float = Field(..., ge=0.0, le=100.0, description="Heuristic priority score (0-100).")
    shortage_probability: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Monte Carlo shortage probability before delivery (0-1)."
    )
    lead_time_gap: float | None = Field(default=None, description="Lead-time gap in days (negative means shortfall).")
    suggested_order_qty: int | None = Field(default=None, ge=0, description="Suggested reorder quantity.")
    estimated_cost: float | None = Field(default=None, ge=0.0, description="Estimated purchase cost.")
    reason: str = Field(..., description="Plain-language explanation.")
    traffic_light: TrafficLight = Field(..., description="Traffic-light status.")


class TrendPoint(BaseModel):
    date: str = Field(..., description="Date or week label (YYYY-MM-DD).")
    at_risk_assets: int = Field(..., ge=0, description="Count of assets above risk threshold.")
    failure_events: int = Field(..., ge=0, description="Historical failure events observed on that period.")
    avg_risk_index: float = Field(..., ge=0.0, le=1.0, description="Average failure risk index.")
    projected_exposure: float = Field(..., ge=0.0, description="Heuristic downtime cost exposure.")


class DashboardKpis(BaseModel):
    total_parts: int = Field(..., ge=0)
    order_now_count: int = Field(..., ge=0)
    order_this_week_count: int = Field(..., ge=0)
    overstock_review_count: int = Field(..., ge=0)
    total_suggested_spend: float = Field(..., ge=0.0)
    active_risk_assets_count: int = Field(..., ge=0)
    blocked_assets_count: int = Field(..., ge=0)
    constrained_assets_count: int = Field(..., ge=0)
    total_downtime_exposure: float = Field(
        ..., ge=0.0, description="Heuristic downtime cost exposure if flagged shortfalls materialize."
    )
    capital_tied_up: float = Field(..., ge=0.0, description="Excess inventory capital tied up.")
    avg_shortage_probability: float = Field(..., ge=0.0, le=1.0)
    override_rate: float = Field(..., ge=0.0, le=1.0)


class DashboardResponse(BaseModel):
    as_of_date: str = Field(..., examples=["2015-10-31"])
    provenance: ProvenanceInfo
    kpis: DashboardKpis
    heatmap: list[HeatmapCell]
    top_urgent_actions: list[UrgentActionItem]
    alert_feed: list[AlertFeedItem]
    stockout_downtime_trend: list[TrendPoint]
    disclaimer: str = Field(
        ...,
        description="Mandatory honest heuristic disclaimer.",
        examples=[
            "Scores are heuristic indices (0-100), not calibrated probabilities. Downtime exposure is a heuristic estimate, not guaranteed savings."
        ],
    )


class OverrideRecord(BaseModel):
    id: int | None = Field(default=None, description="Audit row ID when reading audit log.")
    part_id: str = Field(..., examples=["PRT-101"])
    action: OverrideAction = Field(..., examples=["edit"])
    edited_qty: int | None = Field(default=None, ge=0, examples=[12])
    reason: str = Field(..., examples=["Expedite 12 units ahead of shutdown"])
    planner_name: str = Field(default="Lead Planner", examples=["Lead Planner"])
    reason_code: str = Field(default="approved_as_is", examples=["budget_constraint"])
    timestamp: str = Field(..., examples=["2026-12-14T14:00:00+00:00"])


class OverrideMetrics(BaseModel):
    total_actionable: int = Field(..., ge=0)
    total_decisions: int = Field(..., ge=0)
    approved_count: int = Field(..., ge=0)
    rejected_count: int = Field(..., ge=0)
    edited_count: int = Field(..., ge=0)
    override_rate: float = Field(..., ge=0.0, le=1.0)
    coverage_rate: float = Field(..., ge=0.0, le=1.0)
    audit_log_count: int = Field(..., ge=0)


class OverrideRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    part_id: str = Field(..., description="Target spare part ID.", examples=["PRT-101"])
    action: OverrideAction = Field(..., description="Planner decision: approve, reject, or edit.", examples=["approve"])
    edited_qty: int | None = Field(default=None, ge=0, description="Required when action='edit'.", examples=[15])
    reason_code: str | None = Field(
        default=None,
        description="Structured reason code (e.g. budget_constraint, lead_time_dispute, stock_verified, low_criticality_defer).",
        examples=["budget_constraint"],
    )
    reason: str = Field(
        default="",
        validation_alias=AliasChoices("reason", "note"),
        description="Planner rationale (accepts 'reason' or 'note').",
        examples=["Confirmed with stores lead"],
    )
    planner_name: str = Field(default="Lead Planner", description="Planner identifier.", examples=["Lead Planner"])


class OverrideResponse(BaseModel):
    record: OverrideRecord
    override_metrics: OverrideMetrics
    message: str


class ProcurementRecommendation(BaseModel):
    part_id: str = Field(..., examples=["PRT-101"])
    part_name: str = Field(..., examples=["Bearing 6205-2RS"])
    vendor_id: str = Field(..., examples=["VND-01"])
    vendor_name: str = Field(..., examples=["Apex Industrial Bearings"])
    ved_class: Literal["V", "E", "D"] = Field(..., examples=["V"])
    abc_class: Literal["A", "B", "C"] = Field(..., examples=["A"])
    fsn_class: Literal["F", "S", "N"] = Field(..., examples=["F"])
    tier: Literal["Order now", "Order this week", "Overstock review", "Monitor"] = Field(..., examples=["Order now"])
    traffic_light: TrafficLight = Field(..., examples=["red"])
    priority_score: float = Field(..., ge=0.0, le=100.0, examples=[91.5])
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    available_stock: int = Field(..., ge=0)
    open_po_qty: int = Field(default=0, ge=0)
    open_po_eta_date: str | None = None
    forecast_daily_demand: float | None = Field(default=None, ge=0.0)
    days_of_cover: float | None = Field(default=None, ge=0.0)
    safety_stock: float | None = Field(default=None, ge=0.0)
    reorder_point: float | None = Field(default=None, ge=0.0)
    stock_gap: float | None = None
    maintenance_gap: float | None = None
    lead_time_gap: float | None = None
    gap_type: Literal["stock_depletion", "maintenance_procurement", "none"] = "none"
    shortage_probability: float = Field(..., ge=0.0, le=1.0)
    suggested_order_qty: int | None = Field(default=None, ge=0)
    estimated_cost: float | None = Field(default=None, ge=0.0)
    budget_status: str | None = None
    exposed_assets_count: int = Field(..., ge=0)
    exposed_asset_ids: list[int] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    override_rules: list[str] = Field(default_factory=list)
    mitigation_actions: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)
    alias_merged: bool = False
    aliases: list[str] = Field(default_factory=list)
    override_state: OverrideRecord | None = None


class MaintenanceRecommendation(BaseModel):
    asset_id: int = Field(..., examples=[5])
    model: str = Field(..., examples=["model3"])
    line_id: str = Field(..., examples=["L3_Packaging"])
    criticality: Literal["A", "B", "C"] = Field(..., examples=["B"])
    sensor_anomaly: float | None = Field(default=None, ge=0.0, le=1.0)
    error_score: float | None = Field(default=None, ge=0.0, le=1.0)
    failure_risk_index: float = Field(..., ge=0.0, le=1.0)
    ml_failure_score: float | None = Field(default=None, ge=0.0, le=1.0)
    health_score: float = Field(..., ge=0.0, le=100.0)
    maintenance_priority_score: float = Field(..., ge=0.0, le=100.0)
    est_days_to_failure: float | None = Field(default=None, ge=0.0)
    suggested_inspection_target: str | None = None
    required_part_id: str | None = None
    required_part_name: str | None = None
    required_qty: int | None = Field(default=None, ge=0)
    estimated_crew_hours: float = Field(default=0.0, ge=0.0)
    availability_status: Literal["Ready", "Constrained", "Blocked"] = "Ready"
    crew_schedule_status: str = "Scheduled"
    traffic_light: TrafficLight = "green"
    scheduling_constraint_reason: str = ""
    repeat_failure_count: int = Field(default=0, ge=0)


class PrioritiesResponse(BaseModel):
    as_of_date: str
    weights_used: dict[str, float]
    budget_limit: float | None = None
    budget_allocated: float = 0.0
    crew_hours_limit: float
    crew_hours_used: float
    procurement: list[ProcurementRecommendation]
    maintenance: list[MaintenanceRecommendation]
    override_metrics: OverrideMetrics
    override_feedback: dict[str, Any] = Field(default_factory=dict)
    recent_audit_log: list[OverrideRecord]
    alert_feed: list[AlertFeedItem]


class PartSummary(BaseModel):
    part_id: str
    part_name: str
    component: str | None = None
    machine_model: str | None = None
    vendor_id: str
    vendor_name: str
    ved_class: Literal["V", "E", "D"]
    abc_class: Literal["A", "B", "C"]
    fsn_class: Literal["F", "S", "N"]
    unit_cost: float = Field(..., ge=0.0)
    on_hand: int = Field(..., ge=0)
    reserved_qty: int = Field(..., ge=0)
    available_stock: int = Field(..., ge=0)
    open_po_qty: int = Field(..., ge=0)
    open_po_eta_date: str | None = None
    forecast_daily_demand: float | None = None
    days_of_cover: float | None = None
    shortage_probability: float = Field(..., ge=0.0, le=1.0)
    tier: str
    priority_score: float = Field(..., ge=0.0, le=100.0)
    traffic_light: TrafficLight
    exposed_assets_count: int = Field(..., ge=0)
    alias_merged: bool = False
    aliases: list[str] = Field(default_factory=list)


class PartsListResponse(BaseModel):
    as_of_date: str
    total: int
    items: list[PartSummary]


class StockTimelinePoint(BaseModel):
    day: int = Field(..., ge=0)
    date: str
    projected_available: float
    reorder_point: float | None = None
    safety_stock: float | None = None
    po_arrival_qty: int = Field(default=0, ge=0)


class LinkedAssetRisk(BaseModel):
    asset_id: int
    model: str
    line_id: str
    criticality: Literal["A", "B", "C"]
    qty_per_asset: int = Field(..., ge=1)
    failure_risk_index: float = Field(..., ge=0.0, le=1.0)
    health_score: float = Field(..., ge=0.0, le=100.0)
    est_days_to_failure: float | None = None
    status: Literal["Ready", "Constrained", "Blocked", "Monitor"]


class MonthlyUsagePoint(BaseModel):
    month: str
    qty: float = Field(..., ge=0.0)
    forecast_monthly: float | None = None
    is_spike: bool = False


class RagCitation(BaseModel):
    citation_id: str = Field(..., examples=["NOTE-0012"])
    source_type: Literal["note", "oem_manual", "glossary", "engine"] = "note"
    title: str
    snippet: str
    score: float = 0.0
    date: str | None = None


class SubstitutePart(BaseModel):
    part_id: str
    part_name: str
    available_stock: int = Field(..., ge=0)
    unit_cost: float = Field(..., ge=0.0)
    lead_time_mean_days: float = Field(..., ge=0.0)
    compatibility_reason: str


class AliasProvenance(BaseModel):
    canonical_part_id: str
    canonical_name: str
    merged_aliases: list[str] = Field(default_factory=list)
    match_method: str = "exact_and_semantic_tfidf"


class PartDetailResponse(BaseModel):
    part: PartSummary
    recommendation: ProcurementRecommendation
    stock_timeline: list[StockTimelinePoint]
    linked_assets: list[LinkedAssetRisk]
    usage_history: list[MonthlyUsagePoint]
    rag_citations: list[RagCitation]
    substitute_parts: list[SubstitutePart]
    alias_provenance: AliasProvenance


class DemandPartRow(BaseModel):
    part_id: str
    part_name: str
    ved_class: Literal["V", "E", "D"]
    abc_class: Literal["A", "B", "C"]
    fsn_class: Literal["F", "S", "N"]
    forecast_method: str
    d_base: float | None = None
    d_load_uplift: float = 0.0
    d_risk_uplift: float = 0.0
    d_adj: float | None = None
    sigma_d: float | None = None
    p50_demand: float | None = None
    p90_demand: float | None = None
    load_factor: float = 1.0
    spike_flag: bool = False
    spike_ratio: float | None = None
    warnings: list[str] = Field(default_factory=list)


class DemandSeriesPoint(BaseModel):
    month: str
    actual_qty: float
    predicted_p50: float
    predicted_p90: float
    base_component: float
    load_uplift_component: float
    risk_uplift_component: float


class LineDemandSummary(BaseModel):
    line_id: str
    total_d_base: float
    total_d_adj: float
    avg_load_factor: float
    spike_count: int


class DemandOutlookResponse(BaseModel):
    as_of_date: str
    wape: float | None = None
    naive_wape: float | None = None
    ridge_wape: float | None = None
    spike_parts_count: int = 0
    parts: list[DemandPartRow]
    monthly_series: list[DemandSeriesPoint]
    demand_by_line: list[LineDemandSummary]


class AssetsListResponse(BaseModel):
    as_of_date: str
    crew_hours_limit: float
    crew_hours_used: float
    total: int
    items: list[MaintenanceRecommendation]


class SensorTrendPoint(BaseModel):
    date: str
    volt_mean: float | None = None
    rotate_mean: float | None = None
    pressure_mean: float | None = None
    vibration_mean: float | None = None
    error_count_7d: int = 0
    reading_count: int = 0


class FactorContribution(BaseModel):
    factor: str
    value: float | None = None
    weight: float
    contribution: float
    status: str


class AssetRequiredPart(BaseModel):
    part_id: str
    part_name: str
    component: str | None = None
    qty_per_asset: int = Field(..., ge=1)
    repair_qty: int = Field(..., ge=1)
    available_stock: int = Field(..., ge=0)
    open_po_qty: int = Field(..., ge=0)
    open_po_eta_date: str | None = None
    stock_status: Literal["Ready", "Constrained", "Blocked"]
    traffic_light: TrafficLight


class NoteSnippet(BaseModel):
    note_id: str
    date: str
    text: str
    failure_mode: str | None = None
    severity: str | None = None


class ScoreComparison(BaseModel):
    heuristic_risk_index: float = Field(..., ge=0.0, le=1.0)
    ml_failure_score: float | None = Field(default=None, ge=0.0, le=1.0)
    delta: float | None = None
    explanation: str


class AssetDetailResponse(BaseModel):
    asset: MaintenanceRecommendation
    downtime_cost_per_hr: float
    age: int
    sensor_trends: list[SensorTrendPoint]
    top_factors: list[FactorContribution]
    required_parts: list[AssetRequiredPart]
    recent_notes: list[NoteSnippet]
    score_comparison: ScoreComparison


class AbcVedCell(BaseModel):
    abc_class: Literal["A", "B", "C"]
    ved_class: Literal["V", "E", "D"]
    part_count: int = Field(..., ge=0)
    total_value: float = Field(..., ge=0.0)
    overstock_count: int = Field(..., ge=0)


class InventoryHealthItem(BaseModel):
    part_id: str
    part_name: str
    abc_class: Literal["A", "B", "C"]
    ved_class: Literal["V", "E", "D"]
    fsn_class: Literal["F", "S", "N"]
    on_hand: int = Field(..., ge=0)
    reserved_qty: int = Field(..., ge=0)
    available_stock: int = Field(..., ge=0)
    min_stock: int = Field(..., ge=0)
    max_stock: int = Field(..., ge=0)
    reorder_point: float | None = None
    stock_gap: float | None = None
    days_of_cover: float | None = None
    excess_qty: int = Field(..., ge=0)
    capital_tied_up: float = Field(..., ge=0.0)
    is_overstock: bool = False
    is_dead_stock: bool = False
    traffic_light: TrafficLight = "green"


class InventoryHealthResponse(BaseModel):
    as_of_date: str
    total_inventory_value: float
    total_capital_tied_up: float
    overstock_count: int
    dead_stock_count: int
    abc_ved_matrix: list[AbcVedCell]
    items: list[InventoryHealthItem]


class SupplierPerformanceItem(BaseModel):
    vendor_id: str
    vendor_name: str
    lead_time_mean_days: float = Field(..., ge=0.0)
    lead_time_std_days: float = Field(..., ge=0.0)
    on_time_rate: float = Field(..., ge=0.0, le=1.0)
    min_order_qty: int = Field(..., ge=1)
    parts_supplied_count: int = Field(..., ge=0)
    critical_parts_count: int = Field(..., ge=0)
    exposed_assets_count: int = Field(..., ge=0)
    open_po_count: int = Field(..., ge=0)
    overdue_po_count: int = Field(..., ge=0)
    exposed_part_ids: list[str] = Field(default_factory=list)
    risk_status: Literal["Reliable", "Watch", "High Risk"]
    traffic_light: TrafficLight


class SuppliersResponse(BaseModel):
    as_of_date: str
    total_vendors: int
    items: list[SupplierPerformanceItem]


class BacktestMetrics(BaseModel):
    as_of_date: str
    tp: int = Field(..., ge=0)
    fp: int = Field(..., ge=0)
    fn: int = Field(..., ge=0)
    tn: int = Field(..., ge=0)
    total_positive_assets: int = Field(..., ge=0)
    precision: float | None = None
    recall: float | None = None
    base_rate: float | None = None
    precision_at_k: float | None = None
    recall_at_k: float | None = None
    total_failure_events: int = Field(..., ge=0)
    events_on_flagged: int = Field(..., ge=0)


class MlVsHeuristicComparison(BaseModel):
    heuristic_auc: float | None = None
    ml_auc: float | None = None
    heuristic_precision_at_k: float | None = None
    ml_precision_at_k: float | None = None
    notes: str = ""


class RollingBacktestWindow(BaseModel):
    cutoff_date: str
    policy_a_name: str = "Historical Mean Reorder"
    policy_a_stockouts: int = Field(..., ge=0)
    policy_a_inventory_value: float = Field(..., ge=0.0)
    policy_a_downtime_exposure: float = Field(..., ge=0.0)
    policy_a_expedite_cost: float = Field(default=0.0, ge=0.0)
    policy_c_minmax_name: str = "Standard Min/Max Rule"
    policy_c_minmax_stockouts: int = Field(default=0, ge=0)
    policy_c_minmax_inventory_value: float = Field(default=0.0, ge=0.0)
    policy_c_minmax_downtime_exposure: float = Field(default=0.0, ge=0.0)
    policy_c_minmax_expedite_cost: float = Field(default=0.0, ge=0.0)
    policy_b_name: str = "Planner Risk-Uplifted + MC ROP"
    policy_b_stockouts: int = Field(..., ge=0)
    policy_b_inventory_value: float = Field(..., ge=0.0)
    policy_b_downtime_exposure: float = Field(..., ge=0.0)
    policy_b_expedite_cost: float = Field(default=0.0, ge=0.0)


class RagEvalMetrics(BaseModel):
    recall_at_k: float = Field(..., ge=0.0, le=1.0)
    bm25_recall_at_k: float = Field(default=0.0, ge=0.0, le=1.0)
    dense_recall_at_k: float = Field(default=0.0, ge=0.0, le=1.0)
    citation_coverage: float = Field(..., ge=0.0, le=1.0)
    groundedness_rate: float = Field(..., ge=0.0, le=1.0)
    prompt_injection_pass_rate: float = Field(..., ge=0.0, le=1.0)
    golden_set_size: int = Field(..., ge=0)


class BacktestResponse(BaseModel):
    eval_window_days: int
    flag_threshold: float
    capacity_k: int
    heuristic_metrics: BacktestMetrics
    ml_comparison: MlVsHeuristicComparison | None = None
    rolling_windows: list[RollingBacktestWindow]
    cumulative_stockouts: list[dict[str, Any]] = Field(default_factory=list)
    policy_summary: dict[str, Any] = Field(default_factory=dict)
    rag_eval: RagEvalMetrics
    disclaimer: str


class ScenarioPreset(BaseModel):
    id: str = Field(..., examples=["SCN-01"])
    description: str
    part_id: str | None = None
    asset_id: int | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)


class ScenariosListResponse(BaseModel):
    scenarios: list[ScenarioPreset]


class SimulateRequest(BaseModel):
    scenario_id: str | None = Field(default=None, description="Optional preset scenario ID from scenarios.json.", examples=["SCN-01"])
    part_id: str | None = Field(default=None, description="Optional target part ID.", examples=["PRT-101"])
    asset_id: int | None = Field(default=None, description="Optional target asset ID.")
    vendor_delay_days: float = Field(default=0.0, ge=-30.0, le=120.0, description="Extra vendor lead-time delay in days.")
    demand_multiplier: float = Field(default=1.0, ge=0.1, le=5.0, description="Demand multiplier (e.g. 1.2 for +20%).")
    order_qty_override: int | None = Field(default=None, ge=0, description="Override open/planned order quantity for part_id.")
    expedite: bool = Field(default=False, description="Simulate expediting delivery (reduces effective lead time with expedite premium).")
    on_hand_override: int | None = Field(default=None, ge=0, description="Override on_hand stock for part_id.")
    criticality_override: Literal["A", "B", "C"] | None = Field(default=None, description="Override criticality for asset_id.")


class SimulationSnapshot(BaseModel):
    order_now_count: int = Field(..., ge=0)
    total_suggested_spend: float = Field(..., ge=0.0)
    total_downtime_exposure: float = Field(..., ge=0.0)
    avg_shortage_probability: float = Field(..., ge=0.0, le=1.0)
    blocked_assets_count: int = Field(..., ge=0)


class SimulationDeltas(BaseModel):
    order_now_delta: int
    spend_delta: float
    downtime_exposure_delta: float
    shortage_prob_delta: float
    blocked_assets_delta: int


class PartSimulationComparison(BaseModel):
    part_id: str
    part_name: str
    before_shortage_prob: float = Field(..., ge=0.0, le=1.0)
    after_shortage_prob: float = Field(..., ge=0.0, le=1.0)
    before_lead_time_gap: float | None = None
    after_lead_time_gap: float | None = None
    before_tier: str
    after_tier: str
    expedite_premium_cost: float = 0.0
    mitigation_summary: str


class SimulateResponse(BaseModel):
    scenario_label: str
    baseline_mutated: bool = False
    before: SimulationSnapshot
    after: SimulationSnapshot
    deltas: SimulationDeltas
    newly_critical_parts: list[ProcurementRecommendation]
    affected_assets: list[MaintenanceRecommendation]
    part_comparison: PartSimulationComparison | None = None
    recommended_mitigation: str


ChatMode = Literal["gemini", "offline", "scope_guard"]


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    query: str = Field(
        ...,
        min_length=1,
        description=(
            "Product-scoped planner question or command (spare-part shortages, asset health, "
            "suppliers, what-if delays, backtests, or technician notes/OEM manuals)."
        ),
        examples=["Why is PRT-101 ranked Order now?"],
    )
    history: list[ChatHistoryMessage] = Field(
        default_factory=list,
        description="Prior user/assistant turns for multi-turn context.",
    )
    part_id: str | None = Field(
        default=None,
        description="Optional active spare-part ID context (e.g. PRT-101).",
        examples=["PRT-101"],
    )
    asset_id: int | None = Field(
        default=None,
        description="Optional active asset ID context (e.g. 3).",
        examples=[3],
    )


class ChatResponse(BaseModel):
    answer: str = Field(..., description="Grounded copilot response markdown.")
    grounded: bool = Field(..., description="True when every numerical claim is verified against tool outputs.")
    mode: ChatMode = Field(
        ...,
        description=(
            "Copilot execution mode: 'gemini' (live bounded ReAct agent), "
            "'offline' (deterministic keyword/tool fallback), or "
            "'scope_guard' (refusal for non-product / out-of-scope queries)."
        ),
        examples=["gemini"],
    )
    agent_steps: int = Field(..., ge=0, description="Number of ReAct reasoning/tool steps executed.")
    citations: list[RagCitation] = Field(
        default_factory=list,
        description="Grounded RAG citations from technician notes and OEM manuals.",
    )
    structured_actions: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Structured UI action links/chips (e.g. open part or asset drawer).",
    )
    mini_chart: dict[str, Any] | None = Field(
        default=None,
        description="Optional inline chart payload for visual grounding in the UI.",
    )
    tools_called: list[str] = Field(
        default_factory=list,
        description="Ordered list of Python planner tools invoked for this answer.",
        examples=[["get_part_details", "explain_recommendation"]],
    )


class BriefResponse(BaseModel):
    as_of_date: str
    markdown: str
    top_procurement_count: int = Field(..., ge=0)
    top_maintenance_count: int = Field(..., ge=0)
    total_estimated_spend: float = Field(..., ge=0.0)
    purchase_request_rows: list[dict[str, Any]] = Field(default_factory=list)
