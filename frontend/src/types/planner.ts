export type TrafficLight = 'red' | 'amber' | 'green';
export type OverrideAction = 'approve' | 'reject' | 'edit';

export interface ProvenanceInfo {
  source: 'azure_pdm' | 'synthetic';
  generated_tables: string[];
  generated_at: string;
  banner_text: string;
}

export interface HealthResponse {
  status: 'ok';
  as_of_date: string;
  provenance_source: string;
  generated_tables: string[];
  gemini_configured: boolean;
  gemini_model?: string;
  warnings: string[];
  counts: Record<string, number>;
}

export interface AlertFeedItem {
  alert_id: string;
  severity: TrafficLight;
  category: 'stockout' | 'asset_risk' | 'vendor_delay' | 'overstock' | 'data_quality';
  title: string;
  message: string;
  part_id: string | null;
  asset_id: number | null;
  rule_id: string | null;
}

export interface HeatmapCell {
  line_id: string;
  criticality: 'A' | 'B' | 'C';
  asset_count: number;
  at_risk_count: number;
  avg_risk_index: number;
  max_risk_index: number;
  status: 'critical' | 'warning' | 'healthy';
}

export interface UrgentActionItem {
  id: string;
  kind: 'part' | 'asset';
  part_id: string | null;
  asset_id: number | null;
  title: string;
  tier_or_status: string;
  priority_score: number;
  shortage_probability: number | null;
  lead_time_gap: number | null;
  suggested_order_qty: number | null;
  estimated_cost: number | null;
  reason: string;
  traffic_light: TrafficLight;
}

export interface TrendPoint {
  date: string;
  at_risk_assets: number;
  failure_events: number;
  avg_risk_index: number;
  projected_exposure: number;
}

export interface DashboardKpis {
  total_parts: number;
  order_now_count: number;
  order_this_week_count: number;
  overstock_review_count: number;
  total_suggested_spend: number;
  active_risk_assets_count: number;
  blocked_assets_count: number;
  constrained_assets_count: number;
  total_downtime_exposure: number;
  capital_tied_up: number;
  avg_shortage_probability: number;
  override_rate: number;
}

export interface DashboardResponse {
  as_of_date: string;
  provenance: ProvenanceInfo;
  kpis: DashboardKpis;
  heatmap: HeatmapCell[];
  top_urgent_actions: UrgentActionItem[];
  alert_feed: AlertFeedItem[];
  stockout_downtime_trend: TrendPoint[];
  disclaimer: string;
}

export interface OverrideRecord {
  id?: number | null;
  part_id: string;
  action: OverrideAction;
  edited_qty: number | null;
  reason_code?: string;
  reason: string;
  planner_name: string;
  timestamp: string;
}

export interface OverrideFeedback {
  by_ved_class?: Record<string, { total: number; overridden: number; override_rate: number }>;
  by_reason_code?: Record<string, number>;
  disagreement_flags?: Array<{
    part_id: string;
    reject_or_edit_count: number;
    suggested_priority_delta: number;
    note: string;
  }>;
}

export interface OverrideMetrics {
  total_actionable: number;
  total_decisions: number;
  approved_count: number;
  rejected_count: number;
  edited_count: number;
  override_rate: number;
  coverage_rate: number;
  audit_log_count: number;
}

export interface OverrideRequest {
  part_id: string;
  action: OverrideAction;
  edited_qty?: number | null;
  reason_code?: string;
  reason?: string;
  planner_name?: string;
}

export interface OverrideResponse {
  record: OverrideRecord;
  override_metrics: OverrideMetrics;
  message: string;
}

export interface ProcurementRecommendation {
  part_id: string;
  part_name: string;
  vendor_id: string;
  vendor_name: string;
  ved_class: 'V' | 'E' | 'D';
  abc_class: 'A' | 'B' | 'C';
  fsn_class: 'F' | 'S' | 'N';
  tier: 'Order now' | 'Order this week' | 'Overstock review' | 'Monitor';
  traffic_light: TrafficLight;
  priority_score: number;
  score_breakdown: Record<string, number>;
  available_stock: number;
  open_po_qty: number;
  open_po_eta_date: string | null;
  forecast_daily_demand: number | null;
  days_of_cover: number | null;
  safety_stock: number | null;
  reorder_point: number | null;
  stock_gap: number | null;
  maintenance_gap: number | null;
  lead_time_gap: number | null;
  gap_type: 'stock_depletion' | 'maintenance_procurement' | 'none';
  shortage_probability: number;
  suggested_order_qty: number | null;
  estimated_cost: number | null;
  budget_status: string | null;
  exposed_assets_count: number;
  exposed_asset_ids: number[];
  lines: string[];
  reasons: string[];
  override_rules: string[];
  mitigation_actions: string[];
  data_quality_warnings: string[];
  alias_merged: boolean;
  aliases: string[];
  override_state: OverrideRecord | null;
}

export interface MaintenanceRecommendation {
  asset_id: number;
  model: string;
  line_id: string;
  criticality: 'A' | 'B' | 'C';
  sensor_anomaly: number | null;
  error_score: number | null;
  failure_risk_index: number;
  ml_failure_score: number | null;
  health_score: number;
  maintenance_priority_score: number;
  est_days_to_failure: number | null;
  suggested_inspection_target: string | null;
  required_part_id: string | null;
  required_part_name: string | null;
  required_qty: number | null;
  estimated_crew_hours: number;
  availability_status: 'Ready' | 'Constrained' | 'Blocked';
  crew_schedule_status: string;
  traffic_light: TrafficLight;
  scheduling_constraint_reason: string;
  repeat_failure_count: number;
}

export interface PrioritiesResponse {
  as_of_date: string;
  weights_used: Record<string, number>;
  budget_limit: number | null;
  budget_allocated: number;
  crew_hours_limit: number;
  crew_hours_used: number;
  procurement: ProcurementRecommendation[];
  maintenance: MaintenanceRecommendation[];
  override_metrics: OverrideMetrics;
  override_feedback?: OverrideFeedback;
  recent_audit_log: OverrideRecord[];
  alert_feed: AlertFeedItem[];
}

export interface PartSummary {
  part_id: string;
  part_name: string;
  component: string | null;
  machine_model: string | null;
  vendor_id: string;
  vendor_name: string;
  ved_class: 'V' | 'E' | 'D';
  abc_class: 'A' | 'B' | 'C';
  fsn_class: 'F' | 'S' | 'N';
  unit_cost: number;
  on_hand: number;
  reserved_qty: number;
  available_stock: number;
  open_po_qty: number;
  open_po_eta_date: string | null;
  forecast_daily_demand: number | null;
  days_of_cover: number | null;
  shortage_probability: number;
  tier: string;
  priority_score: number;
  traffic_light: TrafficLight;
  exposed_assets_count: number;
  alias_merged: boolean;
  aliases: string[];
}

export interface PartsListResponse {
  as_of_date: string;
  total: number;
  items: PartSummary[];
}

export interface StockTimelinePoint {
  day: number;
  date: string;
  projected_available: number;
  reorder_point: number | null;
  safety_stock: number | null;
  po_arrival_qty: number;
}

export interface LinkedAssetRisk {
  asset_id: number;
  model: string;
  line_id: string;
  criticality: 'A' | 'B' | 'C';
  qty_per_asset: number;
  failure_risk_index: number;
  health_score: number;
  est_days_to_failure: number | null;
  status: 'Ready' | 'Constrained' | 'Blocked' | 'Monitor';
}

export interface MonthlyUsagePoint {
  month: string;
  qty: number;
  forecast_monthly: number | null;
  is_spike: boolean;
}

export interface RagCitation {
  citation_id: string;
  source_type: 'note' | 'oem_manual' | 'glossary' | 'engine';
  title: string;
  snippet: string;
  score: number;
  date: string | null;
}

export interface SubstitutePart {
  part_id: string;
  part_name: string;
  available_stock: number;
  unit_cost: number;
  lead_time_mean_days: number;
  compatibility_reason: string;
}

export interface AliasProvenance {
  canonical_part_id: string;
  canonical_name: string;
  merged_aliases: string[];
  match_method: string;
}

export interface PartDetailResponse {
  part: PartSummary;
  recommendation: ProcurementRecommendation;
  stock_timeline: StockTimelinePoint[];
  linked_assets: LinkedAssetRisk[];
  usage_history: MonthlyUsagePoint[];
  rag_citations: RagCitation[];
  substitute_parts: SubstitutePart[];
  alias_provenance: AliasProvenance;
}

export interface DemandPartRow {
  part_id: string;
  part_name: string;
  ved_class: 'V' | 'E' | 'D';
  abc_class: 'A' | 'B' | 'C';
  fsn_class: 'F' | 'S' | 'N';
  forecast_method: string;
  d_base: number | null;
  d_load_uplift: number;
  d_risk_uplift: number;
  d_adj: number | null;
  sigma_d: number | null;
  p50_demand: number | null;
  p90_demand: number | null;
  load_factor: number;
  spike_flag: boolean;
  spike_ratio: number | null;
  warnings: string[];
}

export interface DemandSeriesPoint {
  month: string;
  actual_qty: number;
  predicted_p50: number;
  predicted_p90: number;
  base_component: number;
  load_uplift_component: number;
  risk_uplift_component: number;
}

export interface LineDemandSummary {
  line_id: string;
  total_d_base: number;
  total_d_adj: number;
  avg_load_factor: number;
  spike_count: number;
}

export interface DemandOutlookResponse {
  as_of_date: string;
  wape: number | null;
  naive_wape: number | null;
  ridge_wape: number | null;
  spike_parts_count: number;
  parts: DemandPartRow[];
  monthly_series: DemandSeriesPoint[];
  demand_by_line: LineDemandSummary[];
}

export interface AssetsListResponse {
  as_of_date: string;
  crew_hours_limit: number;
  crew_hours_used: number;
  total: number;
  items: MaintenanceRecommendation[];
}

export interface SensorTrendPoint {
  date: string;
  volt_mean: number | null;
  rotate_mean: number | null;
  pressure_mean: number | null;
  vibration_mean: number | null;
  error_count_7d: number;
  reading_count: number;
}

export interface FactorContribution {
  factor: string;
  value: number | null;
  weight: number;
  contribution: number;
  status: string;
}

export interface AssetRequiredPart {
  part_id: string;
  part_name: string;
  component: string | null;
  qty_per_asset: number;
  repair_qty: number;
  available_stock: number;
  open_po_qty: number;
  open_po_eta_date: string | null;
  stock_status: 'Ready' | 'Constrained' | 'Blocked';
  traffic_light: TrafficLight;
}

export interface NoteSnippet {
  note_id: string;
  date: string;
  text: string;
  failure_mode: string | null;
  severity: string | null;
}

export interface ScoreComparison {
  heuristic_risk_index: number;
  ml_failure_score: number | null;
  delta: number | null;
  explanation: string;
}

export interface AssetDetailResponse {
  asset: MaintenanceRecommendation;
  downtime_cost_per_hr: number;
  age: number;
  sensor_trends: SensorTrendPoint[];
  top_factors: FactorContribution[];
  required_parts: AssetRequiredPart[];
  recent_notes: NoteSnippet[];
  score_comparison: ScoreComparison;
}

export interface AbcVedCell {
  abc_class: 'A' | 'B' | 'C';
  ved_class: 'V' | 'E' | 'D';
  part_count: number;
  total_value: number;
  overstock_count: number;
}

export interface InventoryHealthItem {
  part_id: string;
  part_name: string;
  abc_class: 'A' | 'B' | 'C';
  ved_class: 'V' | 'E' | 'D';
  fsn_class: 'F' | 'S' | 'N';
  on_hand: number;
  reserved_qty: number;
  available_stock: number;
  min_stock: number;
  max_stock: number;
  reorder_point: number | null;
  stock_gap: number | null;
  days_of_cover: number | null;
  excess_qty: number;
  capital_tied_up: number;
  is_overstock: boolean;
  is_dead_stock: boolean;
  traffic_light: TrafficLight;
}

export interface InventoryHealthResponse {
  as_of_date: string;
  total_inventory_value: number;
  total_capital_tied_up: number;
  overstock_count: number;
  dead_stock_count: number;
  abc_ved_matrix: AbcVedCell[];
  items: InventoryHealthItem[];
}

export interface SupplierPerformanceItem {
  vendor_id: string;
  vendor_name: string;
  lead_time_mean_days: number;
  lead_time_std_days: number;
  on_time_rate: number;
  min_order_qty: number;
  parts_supplied_count: number;
  critical_parts_count: number;
  exposed_assets_count: number;
  open_po_count: number;
  overdue_po_count: number;
  exposed_part_ids: string[];
  risk_status: 'Reliable' | 'Watch' | 'High Risk';
  traffic_light: TrafficLight;
}

export interface SuppliersResponse {
  as_of_date: string;
  total_vendors: number;
  items: SupplierPerformanceItem[];
}

export interface BacktestMetrics {
  as_of_date: string;
  tp: number;
  fp: number;
  fn: number;
  tn: number;
  total_positive_assets: number;
  precision: number | null;
  recall: number | null;
  base_rate: number | null;
  precision_at_k: number | null;
  recall_at_k: number | null;
  total_failure_events: number;
  events_on_flagged: number;
}

export interface MlVsHeuristicComparison {
  heuristic_auc: number | null;
  ml_auc: number | null;
  heuristic_precision_at_k: number | null;
  ml_precision_at_k: number | null;
  notes: string;
}

export interface RollingBacktestWindow {
  cutoff_date: string;
  policy_a_name: string;
  policy_a_stockouts: number;
  policy_a_inventory_value: number;
  policy_a_downtime_exposure: number;
  policy_a_expedite_cost?: number;
  policy_c_minmax_name?: string;
  policy_c_minmax_stockouts?: number;
  policy_c_minmax_inventory_value?: number;
  policy_c_minmax_downtime_exposure?: number;
  policy_c_minmax_expedite_cost?: number;
  policy_b_name: string;
  policy_b_stockouts: number;
  policy_b_inventory_value: number;
  policy_b_downtime_exposure: number;
  policy_b_expedite_cost?: number;
}

export interface RagEvalMetrics {
  recall_at_k: number;
  bm25_recall_at_k?: number;
  dense_recall_at_k?: number;
  citation_coverage: number;
  groundedness_rate: number;
  prompt_injection_pass_rate: number;
  golden_set_size: number;
}

export interface BacktestResponse {
  eval_window_days: number;
  flag_threshold: number;
  capacity_k: number;
  heuristic_metrics: BacktestMetrics;
  ml_comparison: MlVsHeuristicComparison | null;
  rolling_windows: RollingBacktestWindow[];
  cumulative_stockouts?: Array<{
    cutoff_date: string;
    policy_a_cum_stockouts: number;
    policy_c_minmax_cum_stockouts: number;
    policy_b_cum_stockouts: number;
  }>;
  policy_summary?: Record<string, number | string | string[] | null>;
  rag_eval: RagEvalMetrics;
  disclaimer: string;
}

export interface ScenarioPreset {
  id: string;
  description: string;
  part_id: string | null;
  asset_id: number | null;
  overrides: Record<string, unknown>;
}

export interface ScenariosListResponse {
  scenarios: ScenarioPreset[];
}

export interface SimulateRequest {
  scenario_id?: string | null;
  part_id?: string | null;
  asset_id?: number | null;
  vendor_delay_days?: number;
  demand_multiplier?: number;
  order_qty_override?: number | null;
  expedite?: boolean;
  on_hand_override?: number | null;
  criticality_override?: 'A' | 'B' | 'C' | null;
}

export interface SimulationSnapshot {
  order_now_count: number;
  total_suggested_spend: number;
  total_downtime_exposure: number;
  avg_shortage_probability: number;
  blocked_assets_count: number;
}

export interface SimulationDeltas {
  order_now_delta: number;
  spend_delta: number;
  downtime_exposure_delta: number;
  shortage_prob_delta: number;
  blocked_assets_delta: number;
}

export interface PartSimulationComparison {
  part_id: string;
  part_name: string;
  before_shortage_prob: number;
  after_shortage_prob: number;
  before_lead_time_gap: number | null;
  after_lead_time_gap: number | null;
  before_tier: string;
  after_tier: string;
  expedite_premium_cost: number;
  mitigation_summary: string;
}

export interface SimulateResponse {
  scenario_label: string;
  baseline_mutated: boolean;
  before: SimulationSnapshot;
  after: SimulationSnapshot;
  deltas: SimulationDeltas;
  newly_critical_parts: ProcurementRecommendation[];
  affected_assets: MaintenanceRecommendation[];
  part_comparison: PartSimulationComparison | null;
  recommended_mitigation: string;
}

export interface ChatHistoryMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatRequest {
  query: string;
  history: ChatHistoryMessage[];
  part_id?: string | null;
  asset_id?: number | null;
}

export type ChatMode = 'gemini' | 'offline' | 'scope_guard' | (string & {});

export interface ChatResponse {
  answer: string;
  grounded: boolean;
  mode: ChatMode;
  agent_steps: number;
  citations: RagCitation[];
  structured_actions: Array<Record<string, unknown>>;
  mini_chart: Record<string, unknown> | null;
  tools_called: string[];
}

export interface BriefResponse {
  as_of_date: string;
  markdown: string;
  top_procurement_count: number;
  top_maintenance_count: number;
  total_estimated_spend: number;
  purchase_request_rows: Array<Record<string, unknown>>;
}

export type WorkspaceRoute =
  | '/'
  | '/reorder'
  | '/assets'
  | '/demand'
  | '/what-if'
  | '/impact'
  | '/inventory'
  | '/suppliers';
