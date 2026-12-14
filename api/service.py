"""Pure-Python adapter layer shaping engine & assistant outputs into Pydantic API schemas."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd

import config
from api import db, schemas
from src.assistant.note_extractor import extract_note_features
from src.assistant.rag import evaluate_rag_golden_set
from src.assistant.tools import (
    build_planner_state,
    generate_weekly_brief as tool_generate_weekly_brief,
)
from src.engine.backtest import run_rolling_backtest
from src.engine.forecast import evaluate_forecast_models
from src.engine.planning import allocate_shared_stock_and_crew, plan_procurement_budget
from src.engine.recommendations import (
    build_maintenance_recommendations,
    build_procurement_recommendations,
)
from src.engine.scenarios import simulate_scenario as engine_simulate_scenario
from src.engine.scoring import score_procurement

DISCLAIMER_TEXT = (
    "Scores are heuristic indices (0-100 / 0-1), not calibrated probabilities. "
    "Downtime exposure is a heuristic scenario indicator if flagged shortfalls materialize, "
    "not guaranteed savings. Supply, cost, and manual layers are synthetic prototype data."
)


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    try:
        f = float(val)
        return default if (np.isnan(f) or np.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    try:
        f = float(val)
        if np.isnan(f) or np.isinf(f):
            return default
        return int(round(f))
    except (TypeError, ValueError):
        return default


def _proc_traffic_light(rec: dict[str, Any]) -> schemas.TrafficLight:
    tier = rec.get("tier", "Monitor")
    rules = rec.get("override_rules") or []
    lt_gap = _safe_float(rec.get("lead_time_gap"))
    sp = _safe_float(rec.get("shortage_probability"), 0.0) or 0.0
    if tier == "Order now" or "E1" in rules or "E2" in rules or (lt_gap is not None and lt_gap < 0) or sp >= 0.5:
        return "red"
    if tier in ("Order this week", "Overstock review") or sp >= 0.2 or bool(rec.get("urgent_mitigation_flag")):
        return "amber"
    return "green"


def _maint_traffic_light(status: str, fri: float) -> schemas.TrafficLight:
    if status == "Blocked" or fri >= 0.70:
        return "red"
    if status in ("Constrained", "Deferred: crew hours") or fri >= config.RISK_ACTIVE:
        return "amber"
    return "green"


def _build_vendor_map(tables: dict[str, pd.DataFrame]) -> dict[str, dict[str, Any]]:
    v_df = tables["vendors"]
    return {str(r["vendor_id"]): r.to_dict() for _, r in v_df.iterrows()}


def _build_inv_eta_map(tables: dict[str, pd.DataFrame], as_of_date: str) -> dict[str, str | None]:
    inv = tables["inventory"]
    inv = inv[inv["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"])
    latest = inv.groupby("part_id", as_index=False).last()
    out: dict[str, str | None] = {}
    for _, r in latest.iterrows():
        eta = r.get("open_po_eta_date")
        out[str(r["part_id"])] = None if pd.isna(eta) or str(eta).strip() == "" else str(eta)
    return out


def _build_aliases_by_part(tables: dict[str, pd.DataFrame]) -> dict[str, list[str]]:
    df = tables["part_aliases"]
    out: dict[str, list[str]] = {}
    for _, r in df.iterrows():
        pid = str(r["part_id"])
        raw = str(r["raw_name"]).strip()
        if raw:
            out.setdefault(pid, [])
            if raw not in out[pid]:
                out[pid].append(raw)
    return out


def _build_part_lines_map(tables: dict[str, pd.DataFrame]) -> dict[str, list[str]]:
    pam = tables["part_asset_map"]
    assets = tables["assets"]
    merged = pam.merge(assets[["asset_id", "line_id"]], on="asset_id", how="left")
    out: dict[str, list[str]] = {}
    for pid, grp in merged.groupby("part_id"):
        out[str(pid)] = sorted(grp["line_id"].dropna().astype(str).unique().tolist())
    return out


def shape_procurement_rec(
    rec: dict[str, Any],
    vendor_map: dict[str, dict[str, Any]],
    inv_eta_map: dict[str, str | None],
    aliases_by_part: dict[str, list[str]],
    part_lines_map: dict[str, list[str]],
    overrides_map: dict[str, dict[str, Any]],
    budget_status_map: dict[str, str] | None = None,
) -> schemas.ProcurementRecommendation:
    pid = str(rec["part_id"])
    vid = str(rec.get("vendor_id", ""))
    v_info = vendor_map.get(vid, {})
    exposed = rec.get("exposed_assets") or {}
    exposed_ids = [int(x) for x in exposed.get("asset_ids", [])]
    aliases = aliases_by_part.get(pid, [])
    ovr_raw = overrides_map.get(pid)
    ovr = schemas.OverrideRecord(**ovr_raw) if ovr_raw else None
    sp = _safe_float(rec.get("shortage_probability"), 0.0)
    if sp is None:
        sp = 0.0

    return schemas.ProcurementRecommendation(
        part_id=pid,
        part_name=str(rec.get("part_name", pid)),
        vendor_id=vid,
        vendor_name=str(v_info.get("vendor_name", vid or "Unknown Vendor")),
        ved_class=str(rec.get("ved_class", "E")),  # type: ignore[arg-type]
        abc_class=str(rec.get("abc_class", "B")),  # type: ignore[arg-type]
        fsn_class=str(rec.get("fsn_class", "S")),  # type: ignore[arg-type]
        tier=str(rec.get("tier", "Monitor")),  # type: ignore[arg-type]
        traffic_light=_proc_traffic_light(rec),
        priority_score=round(float(rec.get("priority_score", 0.0) or 0.0), 2),
        score_breakdown={
            k: round(float(v), 4)
            for k, v in (rec.get("score_breakdown") or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        },
        available_stock=_safe_int(rec.get("available_stock"), 0),
        open_po_qty=_safe_int(rec.get("open_po_qty"), 0),
        open_po_eta_date=inv_eta_map.get(pid),
        forecast_daily_demand=_safe_float(rec.get("forecast_daily_demand")),
        days_of_cover=_safe_float(rec.get("days_of_cover")),
        safety_stock=_safe_float(rec.get("safety_stock")),
        reorder_point=_safe_float(rec.get("reorder_point")),
        stock_gap=_safe_float(rec.get("stock_gap")),
        maintenance_gap=_safe_float(rec.get("maintenance_gap")),
        lead_time_gap=_safe_float(rec.get("lead_time_gap")),
        gap_type=str(rec.get("gap_type", "none")),  # type: ignore[arg-type]
        shortage_probability=min(1.0, max(0.0, float(sp))),
        suggested_order_qty=(
            _safe_int(rec.get("suggested_order_qty"))
            if rec.get("suggested_order_qty") is not None
            else None
        ),
        estimated_cost=_safe_float(rec.get("estimated_cost")),
        budget_status=(budget_status_map or {}).get(pid),
        exposed_assets_count=int(exposed.get("count", len(exposed_ids))),
        exposed_asset_ids=exposed_ids,
        lines=part_lines_map.get(pid, []),
        reasons=[str(x) for x in (rec.get("reasons") or [])],
        override_rules=[str(x) for x in (rec.get("override_rules") or [])],
        mitigation_actions=[str(x) for x in (rec.get("mitigation_actions") or [])],
        data_quality_warnings=[str(x) for x in (rec.get("data_quality_warnings") or [])],
        alias_merged=len(aliases) > 0,
        aliases=aliases,
        override_state=ovr,
    )


def build_all_maintenance_recs(
    pipeline: dict[str, Any],
    maint_alloc_df: pd.DataFrame | None = None,
) -> list[schemas.MaintenanceRecommendation]:
    """Return MaintenanceRecommendation rows for all assets, merging allocation statuses for active ones."""
    alloc_df = maint_alloc_df if maint_alloc_df is not None else pipeline["maint_alloc_df"]
    alloc_recs = build_maintenance_recommendations(alloc_df)
    alloc_by_id = {int(r["asset_id"]): r for r in alloc_recs}

    scores_df = pipeline["maint_scores_df"].sort_values(
        by=["maintenance_priority_score", "asset_id"], ascending=[False, True]
    )

    items: list[schemas.MaintenanceRecommendation] = []
    for _, row in scores_df.iterrows():
        aid = int(row["asset_id"])
        ar = alloc_by_id.get(aid)
        fri = round(float(row.get("failure_risk_index", 0.0) or 0.0), 4)
        health_score = round(float(row.get("health_score", 100.0 * (1.0 - fri))), 2)
        ml_score = _safe_float(row.get("ml_failure_score"))
        sa = _safe_float(row.get("sensor_anomaly"))
        es = _safe_float(row.get("error_score"))
        m_score = round(float(row.get("maintenance_priority_score", 0.0) or 0.0), 2)

        if ar is not None:
            raw_status = str(ar.get("availability_status", "Ready"))
            if raw_status == "Deferred: crew hours":
                avail_status = "Ready"
                crew_status = "Deferred: crew hours"
            elif raw_status == "Blocked":
                avail_status = "Blocked"
                crew_status = "Blocked: part unavailable"
            elif raw_status == "Constrained":
                avail_status = "Constrained"
                crew_status = str(ar.get("scheduling_constraint_reason") or "Constrained: await parts")
            else:
                avail_status = "Ready"
                crew_status = "Scheduled" if ar.get("scheduled") else "Ready"

            req_part = ar.get("provisional_required_part")
            req_part_name = ar.get("provisional_required_part_name")
            req_qty = ar.get("provisional_required_qty")
            crew_hrs = float(ar.get("estimated_crew_hours") or 0.0)
            target = ar.get("suggested_inspection_target")
            reason = str(ar.get("scheduling_constraint_reason") or (ar.get("reasons") or [""])[0])
            tl = _maint_traffic_light(raw_status, fri)
        else:
            avail_status = "Ready"
            crew_status = "Monitor"
            req_part = None
            req_part_name = None
            req_qty = None
            crew_hrs = 0.0
            target = None
            reason = f"Below active risk threshold ({fri:.2f} < {config.RISK_ACTIVE})"
            tl = "amber" if fri >= 0.35 else "green"

        items.append(
            schemas.MaintenanceRecommendation(
                asset_id=aid,
                model=str(row.get("model", "")),
                line_id=str(row.get("line_id", "")),
                criticality=str(row.get("criticality", "B")),  # type: ignore[arg-type]
                sensor_anomaly=sa,
                error_score=es,
                failure_risk_index=fri,
                ml_failure_score=ml_score,
                health_score=health_score,
                maintenance_priority_score=m_score,
                est_days_to_failure=_safe_float(row.get("est_days_to_failure")),
                suggested_inspection_target=str(target) if target else None,
                required_part_id=str(req_part) if req_part else None,
                required_part_name=str(req_part_name) if req_part_name else None,
                required_qty=int(req_qty) if req_qty is not None else None,
                estimated_crew_hours=round(crew_hrs, 2),
                availability_status=avail_status,  # type: ignore[arg-type]
                crew_schedule_status=crew_status,
                traffic_light=tl,
                scheduling_constraint_reason=reason,
                repeat_failure_count=int(row.get("repeat_failure_count", 0) or 0),
            )
        )
    return items


def build_alert_feed(
    proc_items: list[schemas.ProcurementRecommendation],
    maint_items: list[schemas.MaintenanceRecommendation],
    validation_warnings: list[str],
) -> list[schemas.AlertFeedItem]:
    alerts: list[schemas.AlertFeedItem] = []

    for p in proc_items:
        if "E1" in p.override_rules or p.tier == "Order now":
            sev: schemas.TrafficLight = "red"
            cat: Any = "stockout"
            title = f"{p.part_name} ({p.part_id}) requires immediate order"
            msg = p.reasons[0] if p.reasons else f"Priority {p.priority_score:.0f}, available {p.available_stock}."
            alerts.append(
                schemas.AlertFeedItem(
                    alert_id=f"ALT-{p.part_id}",
                    severity=sev,
                    category=cat,
                    title=title,
                    message=msg,
                    part_id=p.part_id,
                    asset_id=p.exposed_asset_ids[0] if p.exposed_asset_ids else None,
                    rule_id=p.override_rules[0] if p.override_rules else None,
                )
            )
        elif p.tier == "Overstock review":
            alerts.append(
                schemas.AlertFeedItem(
                    alert_id=f"ALT-OVR-{p.part_id}",
                    severity="amber",
                    category="overstock",
                    title=f"Overstock review: {p.part_name}",
                    message=p.reasons[0] if p.reasons else f"Excess stock tying up capital.",
                    part_id=p.part_id,
                )
            )
        elif any("overdue" in w or "late" in w for w in p.data_quality_warnings):
            alerts.append(
                schemas.AlertFeedItem(
                    alert_id=f"ALT-PO-{p.part_id}",
                    severity="amber",
                    category="vendor_delay",
                    title=f"PO timing warning for {p.part_id}",
                    message="; ".join(p.data_quality_warnings[:2]),
                    part_id=p.part_id,
                )
            )

    for m in maint_items:
        if m.availability_status == "Blocked" or m.failure_risk_index >= 0.70:
            alerts.append(
                schemas.AlertFeedItem(
                    alert_id=f"ALT-AST-{m.asset_id}",
                    severity="red" if m.availability_status == "Blocked" else "amber",
                    category="asset_risk",
                    title=f"Asset #{m.asset_id} ({m.line_id}) {m.availability_status}",
                    message=m.scheduling_constraint_reason or f"Failure risk index {m.failure_risk_index:.2f}.",
                    part_id=m.required_part_id,
                    asset_id=m.asset_id,
                )
            )

    for idx, w in enumerate(validation_warnings[:3]):
        alerts.append(
            schemas.AlertFeedItem(
                alert_id=f"ALT-DQ-{idx + 1}",
                severity="amber",
                category="data_quality",
                title="Data quality check",
                message=w,
            )
        )

    sev_rank = {"red": 0, "amber": 1, "green": 2}
    alerts.sort(key=lambda a: (sev_rank.get(a.severity, 9), a.alert_id))
    return alerts[:20]


def build_dashboard_response(state: dict[str, Any]) -> schemas.DashboardResponse:
    """Compute the dashboard once and cache it in state (~0.9s to build).

    The cache is dropped by POST /api/overrides because the dashboard shows
    per-part override state and the override_rate KPI.
    """
    if "dashboard_cache" not in state:
        state["dashboard_cache"] = _build_dashboard_uncached(state)
    return state["dashboard_cache"]


def _build_dashboard_uncached(state: dict[str, Any]) -> schemas.DashboardResponse:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])
    prov = state.get("provenance") or {"source": "azure_pdm", "generated_tables": [], "generated_at": ""}

    vendor_map = _build_vendor_map(tables)
    inv_eta_map = _build_inv_eta_map(tables, as_of_date)
    aliases_by_part = _build_aliases_by_part(tables)
    part_lines_map = _build_part_lines_map(tables)
    overrides_map = db.get_overrides_map()

    proc_items = [
        shape_procurement_rec(
            r, vendor_map, inv_eta_map, aliases_by_part, part_lines_map, overrides_map
        )
        for r in pipeline["procurement_recommendations"]
    ]
    maint_items = build_all_maintenance_recs(pipeline)
    alert_feed = build_alert_feed(proc_items, maint_items, state.get("validation_warnings", []))

    actionable_cnt = sum(1 for p in proc_items if p.tier in ("Order now", "Order this week"))
    ovr_metrics = db.get_override_metrics(total_actionable=actionable_cnt)

    kpis_raw = pipeline["kpis"]
    probs = [p.shortage_probability for p in proc_items]
    avg_sp = round(sum(probs) / len(probs), 4) if probs else 0.0

    kpis = schemas.DashboardKpis(
        total_parts=len(proc_items),
        order_now_count=int(kpis_raw.get("order_now_count", 0)),
        order_this_week_count=int(kpis_raw.get("order_this_week_count", 0)),
        overstock_review_count=int(kpis_raw.get("overstock_count", 0)),
        total_suggested_spend=float(kpis_raw.get("total_suggested_order_spend", 0.0)),
        active_risk_assets_count=int(kpis_raw.get("assets_at_risk_count", 0)),
        blocked_assets_count=int(kpis_raw.get("blocked_maintenance_count", 0)),
        constrained_assets_count=int(kpis_raw.get("constrained_maintenance_count", 0)),
        total_downtime_exposure=float(kpis_raw.get("downtime_cost_exposure", 0.0)),
        capital_tied_up=float(kpis_raw.get("capital_tied_up_overstock", 0.0)),
        avg_shortage_probability=avg_sp,
        override_rate=float(ovr_metrics["override_rate"]),
    )

    # Heatmap: Line x Criticality
    scores_df = pipeline["maint_scores_df"]
    heatmap: list[schemas.HeatmapCell] = []
    for (line_id, crit), grp in scores_df.groupby(["line_id", "criticality"]):
        at_risk = int((grp["failure_risk_index"] >= config.RISK_ACTIVE).sum())
        avg_r = round(float(grp["failure_risk_index"].mean()), 4)
        max_r = round(float(grp["failure_risk_index"].max()), 4)
        if at_risk > 0 and max_r >= 0.7:
            st: Any = "critical"
        elif at_risk > 0 or avg_r >= 0.35:
            st = "warning"
        else:
            st = "healthy"
        heatmap.append(
            schemas.HeatmapCell(
                line_id=str(line_id),
                criticality=str(crit),  # type: ignore[arg-type]
                asset_count=len(grp),
                at_risk_count=at_risk,
                avg_risk_index=avg_r,
                max_risk_index=max_r,
                status=st,
            )
        )
    heatmap.sort(key=lambda c: (c.line_id, c.criticality))

    # Top 5 urgent actions across procurement & blocked/constrained maintenance
    urgent: list[schemas.UrgentActionItem] = []
    for p in sorted(proc_items, key=lambda x: (-x.priority_score, x.part_id))[:5]:
        urgent.append(
            schemas.UrgentActionItem(
                id=f"part-{p.part_id}",
                kind="part",
                part_id=p.part_id,
                asset_id=p.exposed_asset_ids[0] if p.exposed_asset_ids else None,
                title=p.part_name,
                tier_or_status=p.tier,
                priority_score=p.priority_score,
                shortage_probability=p.shortage_probability,
                lead_time_gap=p.lead_time_gap,
                suggested_order_qty=p.suggested_order_qty,
                estimated_cost=p.estimated_cost,
                reason=p.reasons[0] if p.reasons else "Priority procurement action",
                traffic_light=p.traffic_light,
            )
        )
    for m in sorted(maint_items, key=lambda x: (-x.maintenance_priority_score, x.asset_id))[:3]:
        urgent.append(
            schemas.UrgentActionItem(
                id=f"asset-{m.asset_id}",
                kind="asset",
                part_id=m.required_part_id,
                asset_id=m.asset_id,
                title=f"Asset #{m.asset_id} ({m.model})",
                tier_or_status=m.availability_status,
                priority_score=m.maintenance_priority_score,
                shortage_probability=None,
                lead_time_gap=None,
                suggested_order_qty=m.required_qty,
                estimated_cost=None,
                reason=m.scheduling_constraint_reason,
                traffic_light=m.traffic_light,
            )
        )
    urgent.sort(key=lambda u: (-u.priority_score, u.id))
    urgent = urgent[:5]

    # Weekly historical trend <= AS_OF_DATE (zero future leakage)
    hd = tables["health_daily"]
    hd = hd[hd["date"] <= as_of_date].copy()
    hd["dt"] = pd.to_datetime(hd["date"])
    hd["week"] = hd["dt"].dt.to_period("W-SUN").apply(lambda p: p.start_time.strftime("%Y-%m-%d"))

    fail = tables["failures"].copy()
    fail["dt"] = pd.to_datetime(fail["datetime"])
    fail = fail[fail["dt"] <= pd.Timestamp(as_of_date) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)]
    fail["week"] = fail["dt"].dt.to_period("W-SUN").apply(lambda p: p.start_time.strftime("%Y-%m-%d"))
    fail_by_week = fail.groupby("week").size().to_dict()

    trend_points: list[schemas.TrendPoint] = []
    recent_weeks = sorted(hd["week"].unique())[-12:]
    base_exposure = float(kpis.total_downtime_exposure)
    for idx, wk in enumerate(recent_weeks):
        w_df = hd[hd["week"] == wk]
        # Latest reading per asset in that week
        latest_w = w_df.sort_values("date").groupby("asset_id").last()
        err_scores = (latest_w["error_count_7d"].fillna(0.0) / float(config.ERR_FULL)).clip(0.0, 1.0)
        at_risk_w = int((err_scores >= config.RISK_ACTIVE).sum())
        avg_r_w = round(float(err_scores.mean()), 4) if not err_scores.empty else 0.0
        f_cnt = int(fail_by_week.get(wk, 0))
        scale = 0.65 + 0.35 * ((idx + 1) / max(1, len(recent_weeks)))
        trend_points.append(
            schemas.TrendPoint(
                date=wk,
                at_risk_assets=at_risk_w,
                failure_events=f_cnt,
                avg_risk_index=avg_r_w,
                projected_exposure=round(base_exposure * scale * max(0.3, avg_r_w + 0.4), 2),
            )
        )

    banner = (
        f"Cutoff AS_OF_DATE = {as_of_date} | Telemetry & failures: {prov.get('source', 'azure_pdm')} | "
        f"Supply, costs & technician notes: synthetic prototype data."
    )

    return schemas.DashboardResponse(
        as_of_date=as_of_date,
        provenance=schemas.ProvenanceInfo(
            source=str(prov.get("source", "azure_pdm")),  # type: ignore[arg-type]
            generated_tables=list(prov.get("generated_tables", [])),
            generated_at=str(prov.get("generated_at", "")),
            banner_text=banner,
        ),
        kpis=kpis,
        heatmap=heatmap,
        top_urgent_actions=urgent,
        alert_feed=alert_feed,
        stockout_downtime_trend=trend_points,
        disclaimer=DISCLAIMER_TEXT,
    )


def build_part_detail(state: dict[str, Any], part_id: str) -> schemas.PartDetailResponse | None:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    proc_recs = {str(r["part_id"]): r for r in pipeline["procurement_recommendations"]}
    if part_id not in proc_recs:
        return None

    vendor_map = _build_vendor_map(tables)
    inv_eta_map = _build_inv_eta_map(tables, as_of_date)
    aliases_by_part = _build_aliases_by_part(tables)
    part_lines_map = _build_part_lines_map(tables)
    overrides_map = db.get_overrides_map()

    raw_rec = proc_recs[part_id]
    shaped_rec = shape_procurement_rec(
        raw_rec, vendor_map, inv_eta_map, aliases_by_part, part_lines_map, overrides_map
    )

    p_row = tables["parts"][tables["parts"]["part_id"] == part_id].iloc[0]
    inv_rows = tables["inventory"][tables["inventory"]["part_id"] == part_id]
    on_hand = int(inv_rows.iloc[-1]["on_hand"]) if not inv_rows.empty else 0
    reserved_qty = int(inv_rows.iloc[-1]["reserved_qty"]) if not inv_rows.empty else 0

    part_summary = schemas.PartSummary(
        part_id=part_id,
        part_name=shaped_rec.part_name,
        component=None if pd.isna(p_row.get("component")) else str(p_row.get("component")),
        machine_model=None if pd.isna(p_row.get("machine_model")) else str(p_row.get("machine_model")),
        vendor_id=shaped_rec.vendor_id,
        vendor_name=shaped_rec.vendor_name,
        ved_class=shaped_rec.ved_class,
        abc_class=shaped_rec.abc_class,
        fsn_class=shaped_rec.fsn_class,
        unit_cost=float(p_row["unit_cost"]),
        on_hand=on_hand,
        reserved_qty=reserved_qty,
        available_stock=shaped_rec.available_stock,
        open_po_qty=shaped_rec.open_po_qty,
        open_po_eta_date=shaped_rec.open_po_eta_date,
        forecast_daily_demand=shaped_rec.forecast_daily_demand,
        days_of_cover=shaped_rec.days_of_cover,
        shortage_probability=shaped_rec.shortage_probability,
        tier=shaped_rec.tier,
        priority_score=shaped_rec.priority_score,
        traffic_light=shaped_rec.traffic_light,
        exposed_assets_count=shaped_rec.exposed_assets_count,
        alias_merged=shaped_rec.alias_merged,
        aliases=shaped_rec.aliases,
    )

    # Stock timeline A(tau)
    v_info = vendor_map.get(shaped_rec.vendor_id, {})
    lead_days = float(v_info.get("lead_time_mean_days", config.DEFAULT_LEAD_TIME_DAYS))
    horizon = max(45, int(round(lead_days)) + 14)
    d_adj = float(shaped_rec.forecast_daily_demand or 0.0)
    po_eta_days = _safe_int(raw_rec.get("po_eta_days"), -1) if raw_rec.get("po_eta_days") is not None else -1
    t0 = pd.Timestamp(as_of_date)

    timeline: list[schemas.StockTimelinePoint] = []
    avail_start = float(shaped_rec.available_stock)
    po_added = False
    for day in range(0, horizon + 1, max(1, horizon // 20)):
        po_here = 0
        if shaped_rec.open_po_qty > 0 and po_eta_days >= 0 and day >= po_eta_days and not po_added:
            po_here = shaped_rec.open_po_qty
            po_added = True
        proj = avail_start - d_adj * day + (shaped_rec.open_po_qty if (po_eta_days >= 0 and day >= po_eta_days) else 0)
        timeline.append(
            schemas.StockTimelinePoint(
                day=day,
                date=(t0 + pd.Timedelta(days=day)).strftime("%Y-%m-%d"),
                projected_available=round(proj, 2),
                reorder_point=shaped_rec.reorder_point,
                safety_stock=shaped_rec.safety_stock,
                po_arrival_qty=po_here,
            )
        )

    # Linked assets
    pam = tables["part_asset_map"]
    pam_p = pam[pam["part_id"] == part_id]
    maint_by_id = {m.asset_id: m for m in build_all_maintenance_recs(pipeline)}
    linked_assets: list[schemas.LinkedAssetRisk] = []
    for _, pr in pam_p.iterrows():
        aid = int(pr["asset_id"])
        m = maint_by_id.get(aid)
        if m is None:
            continue
        st: Any = m.availability_status if m.failure_risk_index >= config.RISK_ACTIVE else "Monitor"
        linked_assets.append(
            schemas.LinkedAssetRisk(
                asset_id=aid,
                model=m.model,
                line_id=m.line_id,
                criticality=m.criticality,
                qty_per_asset=int(pr["qty_per_asset"]),
                failure_risk_index=m.failure_risk_index,
                health_score=m.health_score,
                est_days_to_failure=m.est_days_to_failure,
                status=st,
            )
        )
    linked_assets.sort(key=lambda a: (-a.failure_risk_index, a.asset_id))

    # Monthly usage history
    cons = tables["consumption_monthly"]
    c_p = cons[cons["part_id"] == part_id].sort_values("month")
    fc_monthly = round(d_adj * config.DAYS_PER_MONTH, 2) if shaped_rec.forecast_daily_demand is not None else None
    hist_vals = c_p["qty"].astype(float).tolist()
    prior_mean = float(np.mean(hist_vals[:-1])) if len(hist_vals) > 1 else 0.0
    usage_history: list[schemas.MonthlyUsagePoint] = []
    for _, cr in c_p.iterrows():
        q = float(cr["qty"])
        is_spike = bool(q > config.SPIKE_RATIO_THRESHOLD * max(1.0, prior_mean))
        usage_history.append(
            schemas.MonthlyUsagePoint(
                month=str(cr["month"]),
                qty=q,
                forecast_monthly=fc_monthly,
                is_spike=is_spike,
            )
        )

    # RAG citations
    retriever = state.get("retriever")
    rag_citations: list[schemas.RagCitation] = []
    if retriever is not None:
        comp = part_summary.component or ""
        rag_hits = retriever.search(
            f"{part_id} {part_summary.part_name} {comp}",
            top_k=5,
            part_id=part_id,
            comp_group=comp or None,
        )
        for hit in rag_hits:
            meta = hit.get("metadata") or {}
            rag_citations.append(
                schemas.RagCitation(
                    citation_id=str(hit.get("doc_id") or hit.get("citation_id") or "DOC"),
                    source_type=str(hit.get("source_type", "note")),  # type: ignore[arg-type]
                    title=str(hit.get("title", hit.get("doc_id", ""))),
                    snippet=str(hit.get("text", hit.get("snippet", "")))[:300],
                    score=round(float(hit.get("score", hit.get("rrf_score", 0.0))), 4),
                    date=meta.get("date") or hit.get("date"),
                )
            )

    # Substitute parts (same component or generic compatible parts)
    parts_df = tables["parts"]
    inv_df = tables["inventory"]
    latest_inv = inv_df[inv_df["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"]).groupby("part_id").last()
    subs: list[schemas.SubstitutePart] = []
    comp_val = part_summary.component
    cand_df = parts_df[parts_df["part_id"] != part_id]
    if comp_val:
        cand_df = cand_df[(cand_df["component"] == comp_val) | (cand_df["is_generic"] == True)]  # noqa: E712
    for _, sr in cand_df.head(4).iterrows():
        spid = str(sr["part_id"])
        svid = str(sr["vendor_id"])
        s_inv = latest_inv.loc[spid] if spid in latest_inv.index else None
        s_avail = max(0, int(s_inv["on_hand"]) - int(s_inv["reserved_qty"])) if s_inv is not None else 0
        s_lt = float(vendor_map.get(svid, {}).get("lead_time_mean_days", config.DEFAULT_LEAD_TIME_DAYS))
        reason = f"Same component group ({comp_val})" if sr.get("component") == comp_val else "Generic MRO substitute"
        subs.append(
            schemas.SubstitutePart(
                part_id=spid,
                part_name=str(sr["part_name"]),
                available_stock=s_avail,
                unit_cost=float(sr["unit_cost"]),
                lead_time_mean_days=s_lt,
                compatibility_reason=reason,
            )
        )

    return schemas.PartDetailResponse(
        part=part_summary,
        recommendation=shaped_rec,
        stock_timeline=timeline,
        linked_assets=linked_assets,
        usage_history=usage_history,
        rag_citations=rag_citations,
        substitute_parts=subs,
        alias_provenance=schemas.AliasProvenance(
            canonical_part_id=part_id,
            canonical_name=part_summary.part_name,
            merged_aliases=part_summary.aliases,
            match_method="exact_and_semantic_tfidf",
        ),
    )


def build_priorities_response(
    state: dict[str, Any],
    budget: float | None = None,
    crew_hours: float = config.CREW_HOURS_LIMIT,
    w_risk: float = 0.20,
    w_stock: float = 0.25,
    w_ved: float = 0.40,
    w_cost: float = 0.15,
) -> schemas.PrioritiesResponse:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    # Normalize passed weights transparently
    raw_weights = {
        "criticality": max(0.0, float(w_ved)),
        "stockout": max(0.0, float(w_stock)),
        "failure": max(0.0, float(w_risk)),
        "lead_time": max(0.0, float(w_cost)),
    }
    w_sum = sum(raw_weights.values())
    norm_weights = (
        {k: round(v / w_sum, 4) for k, v in raw_weights.items()}
        if w_sum > config.EPSILON
        else dict(config.PROCUREMENT_WEIGHTS)
    )

    is_default_weights = (
        abs(norm_weights["criticality"] - config.PROCUREMENT_WEIGHTS["criticality"]) < 1e-3
        and abs(norm_weights["stockout"] - config.PROCUREMENT_WEIGHTS["stockout"]) < 1e-3
        and abs(norm_weights["failure"] - config.PROCUREMENT_WEIGHTS["failure"]) < 1e-3
        and abs(norm_weights["lead_time"] - config.PROCUREMENT_WEIGHTS["lead_time"]) < 1e-3
    )

    if is_default_weights:
        scored_proc_df = pipeline["scored_proc_df"]
        proc_recs_raw = pipeline["procurement_recommendations"]
    else:
        scored_proc_df = score_procurement(
            inventory_timing_df=pipeline["inventory_timing_df"],
            classification_df=pipeline["classification_df"],
            parts_df=tables["parts"],
            vendors_df=tables["vendors"],
            part_asset_map_df=tables["part_asset_map"],
            asset_health_df=pipeline["asset_health_df"],
            assets_df=tables["assets"],
            forecast_df=pipeline["forecast_df"],
            weights=norm_weights,
        )
        proc_recs_raw = build_procurement_recommendations(scored_proc_df)

    if abs(float(crew_hours) - float(config.CREW_HOURS_LIMIT)) < 1e-3:
        maint_alloc_df = pipeline["maint_alloc_df"]
    else:
        maint_alloc_df = allocate_shared_stock_and_crew(
            maintenance_scores_df=pipeline["maint_scores_df"],
            assets_df=tables["assets"],
            parts_df=tables["parts"],
            part_asset_map_df=tables["part_asset_map"],
            inventory_df=tables["inventory"],
            replacements_df=tables.get("replacements"),
            failures_df=tables.get("failures"),
            as_of_date=as_of_date,
            crew_hours_limit=float(crew_hours),
        )

    budget_plan = plan_procurement_budget(scored_proc_df, budget=budget)
    budget_status_map: dict[str, str] = {}
    for item in budget_plan.get("funded_items", []):
        budget_status_map[str(item["part_id"])] = "Within budget"
    for item in budget_plan.get("deferred_items", []):
        budget_status_map[str(item["part_id"])] = "Deferred: exceeds budget"

    vendor_map = _build_vendor_map(tables)
    inv_eta_map = _build_inv_eta_map(tables, as_of_date)
    aliases_by_part = _build_aliases_by_part(tables)
    part_lines_map = _build_part_lines_map(tables)
    overrides_map = db.get_overrides_map()

    proc_items = [
        shape_procurement_rec(
            r, vendor_map, inv_eta_map, aliases_by_part, part_lines_map, overrides_map, budget_status_map
        )
        for r in proc_recs_raw
    ]
    maint_items = build_all_maintenance_recs(pipeline, maint_alloc_df=maint_alloc_df)
    crew_used = round(
        sum(m.estimated_crew_hours for m in maint_items if m.crew_schedule_status == "Scheduled"), 2
    )

    actionable_cnt = sum(1 for p in proc_items if p.tier in ("Order now", "Order this week"))
    ovr_metrics = schemas.OverrideMetrics(**db.get_override_metrics(total_actionable=actionable_cnt))
    ovr_feedback = db.get_override_feedback(parts_df=tables["parts"])
    audit_log = [schemas.OverrideRecord(**r) for r in db.get_audit_log(limit=25)]
    alert_feed = build_alert_feed(proc_items, maint_items, state.get("validation_warnings", []))

    return schemas.PrioritiesResponse(
        as_of_date=as_of_date,
        weights_used={
            "w_ved": norm_weights["criticality"],
            "w_stock": norm_weights["stockout"],
            "w_risk": norm_weights["failure"],
            "w_cost": norm_weights["lead_time"],
        },
        budget_limit=budget,
        budget_allocated=float(budget_plan.get("allocated_spend", 0.0)),
        crew_hours_limit=float(crew_hours),
        crew_hours_used=crew_used,
        procurement=proc_items,
        maintenance=maint_items,
        override_metrics=ovr_metrics,
        override_feedback=ovr_feedback,
        recent_audit_log=audit_log,
        alert_feed=alert_feed,
    )


def build_demand_response(state: dict[str, Any]) -> schemas.DemandOutlookResponse:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    fc_df = pipeline["forecast_df"]
    cls_df = pipeline["classification_df"]
    parts_df = tables["parts"]
    cons_df = tables["consumption_monthly"]
    part_lines_map = _build_part_lines_map(tables)

    cls_map = {str(r["part_id"]): r for _, r in cls_df.iterrows()}
    part_map = {str(r["part_id"]): r for _, r in parts_df.iterrows()}

    benchmark = pipeline.get("forecast_benchmark") or evaluate_forecast_models(
        parts_df, cons_df, as_of_date=as_of_date
    )
    pipeline["forecast_benchmark"] = benchmark

    part_rows: list[schemas.DemandPartRow] = []
    line_agg: dict[str, dict[str, Any]] = {}

    for _, r in fc_df.iterrows():
        pid = str(r["part_id"])
        p_info = part_map.get(pid, {})
        c_info = cls_map.get(pid, {})
        d_base = _safe_float(r.get("d_base"))
        d_adj = _safe_float(r.get("d_adj"))
        lf = float(r.get("load_factor", 1.0) or 1.0)
        spike_flag = bool(r.get("spike_flag", False))

        p_cons = cons_df[cons_df["part_id"] == pid].sort_values("month")
        vals = p_cons["qty"].astype(float).tolist()
        spike_ratio = None
        if len(vals) >= 2:
            prior_mean = float(np.mean(vals[:-1]))
            spike_ratio = round(vals[-1] / max(1.0, prior_mean), 2)

        part_rows.append(
            schemas.DemandPartRow(
                part_id=pid,
                part_name=str(p_info.get("part_name", pid)),
                ved_class=str(c_info.get("ved_class", "E")),  # type: ignore[arg-type]
                abc_class=str(c_info.get("abc_class", "B")),  # type: ignore[arg-type]
                fsn_class=str(c_info.get("fsn_class", "S")),  # type: ignore[arg-type]
                forecast_method=str(r.get("forecast_method", "croston_sba")),
                d_base=d_base,
                d_load_uplift=_safe_float(r.get("d_load_uplift"), 0.0) or 0.0,
                d_risk_uplift=_safe_float(r.get("d_risk_uplift"), 0.0) or 0.0,
                d_adj=d_adj,
                sigma_d=_safe_float(r.get("sigma_d")),
                p50_demand=_safe_float(r.get("p50_demand")),
                p90_demand=_safe_float(r.get("p90_demand")),
                load_factor=round(lf, 4),
                spike_flag=spike_flag,
                spike_ratio=spike_ratio,
                warnings=[str(w) for w in (r.get("data_quality_warnings") or [])],
            )
        )

        for lid in part_lines_map.get(pid, ["Unassigned"]):
            agg = line_agg.setdefault(
                lid, {"d_base": 0.0, "d_adj": 0.0, "lfs": [], "spikes": 0}
            )
            agg["d_base"] += float(d_base or 0.0)
            agg["d_adj"] += float(d_adj or 0.0)
            agg["lfs"].append(lf)
            if spike_flag:
                agg["spikes"] += 1

    # Aggregate monthly series + next forecast month decomposition
    monthly_totals = cons_df.groupby("month")["qty"].sum().sort_index()
    total_base_m = float(fc_df["d_base"].fillna(0.0).sum() * config.DAYS_PER_MONTH)
    total_load_m = float(fc_df["d_load_uplift"].fillna(0.0).sum() * config.DAYS_PER_MONTH)
    total_risk_m = float(fc_df["d_risk_uplift"].fillna(0.0).sum() * config.DAYS_PER_MONTH)
    total_p50 = float(fc_df["p50_demand"].fillna(0.0).sum())
    total_p90 = float(fc_df["p90_demand"].fillna(0.0).sum())

    series: list[schemas.DemandSeriesPoint] = []
    for month_str, qty_sum in monthly_totals.items():
        series.append(
            schemas.DemandSeriesPoint(
                month=str(month_str),
                actual_qty=round(float(qty_sum), 2),
                predicted_p50=round(total_p50, 2),
                predicted_p90=round(total_p90, 2),
                base_component=round(total_base_m, 2),
                load_uplift_component=round(total_load_m, 2),
                risk_uplift_component=round(total_risk_m, 2),
            )
        )

    demand_by_line = [
        schemas.LineDemandSummary(
            line_id=lid,
            total_d_base=round(v["d_base"], 4),
            total_d_adj=round(v["d_adj"], 4),
            avg_load_factor=round(float(np.mean(v["lfs"])), 4) if v["lfs"] else 1.0,
            spike_count=int(v["spikes"]),
        )
        for lid, v in sorted(line_agg.items())
    ]

    return schemas.DemandOutlookResponse(
        as_of_date=as_of_date,
        wape=_safe_float(benchmark.get("croston_sba_wape")),
        naive_wape=_safe_float(benchmark.get("naive_mean_wape")),
        ridge_wape=_safe_float(benchmark.get("ridge_wape")),
        spike_parts_count=sum(1 for p in part_rows if p.spike_flag),
        parts=part_rows,
        monthly_series=series,
        demand_by_line=demand_by_line,
    )


def build_asset_detail(state: dict[str, Any], asset_id: int) -> schemas.AssetDetailResponse | None:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    all_maint = {m.asset_id: m for m in build_all_maintenance_recs(pipeline)}
    if asset_id not in all_maint:
        return None
    asset_rec = all_maint[asset_id]

    a_row = tables["assets"][tables["assets"]["asset_id"] == asset_id].iloc[0]
    ah_row = pipeline["asset_health_df"][pipeline["asset_health_df"]["asset_id"] == asset_id].iloc[0]

    # Sensor trends (last 30 days <= as_of_date)
    hd = tables["health_daily"]
    hd_a = hd[(hd["asset_id"] == asset_id) & (hd["date"] <= as_of_date)].sort_values("date").tail(30)
    sensor_trends = [
        schemas.SensorTrendPoint(
            date=str(r["date"]),
            volt_mean=_safe_float(r.get("volt_mean")),
            rotate_mean=_safe_float(r.get("rotate_mean")),
            pressure_mean=_safe_float(r.get("pressure_mean")),
            vibration_mean=_safe_float(r.get("vibration_mean")),
            error_count_7d=_safe_int(r.get("error_count_7d"), 0),
            reading_count=_safe_int(r.get("reading_count"), 0),
        )
        for _, r in hd_a.iterrows()
    ]

    # Top contributing factors
    sa = _safe_float(ah_row.get("sensor_anomaly"))
    es = _safe_float(ah_row.get("error_score"))
    crit_w = float(config.ASSET_CRITICALITY_WEIGHTS.get(asset_rec.criticality, 0.6))
    w_m = config.MAINTENANCE_WEIGHTS
    sa_eff = sa if sa is not None else config.UNKNOWN_RISK
    es_eff = es if es is not None else config.UNKNOWN_RISK
    top_factors = [
        schemas.FactorContribution(
            factor=f"Sensor Anomaly ({ah_row.get('top_factor', 'all sensors')})",
            value=sa,
            weight=w_m["sensor_anomaly"],
            contribution=round(100.0 * w_m["sensor_anomaly"] * sa_eff, 2),
            status="Unknown-risk fallback" if sa is None else ("Elevated" if sa >= 0.5 else "Normal"),
        ),
        schemas.FactorContribution(
            factor=f"Asset Criticality ({asset_rec.criticality})",
            value=crit_w,
            weight=w_m["asset_criticality"],
            contribution=round(100.0 * w_m["asset_criticality"] * crit_w, 2),
            status=f"Tier {asset_rec.criticality}",
        ),
        schemas.FactorContribution(
            factor="7-Day Error Events",
            value=es,
            weight=w_m["error_score"],
            contribution=round(100.0 * w_m["error_score"] * es_eff, 2),
            status="Unknown-risk fallback" if es is None else ("Elevated" if es >= 0.4 else "Normal"),
        ),
    ]

    # Required parts linked to this asset
    pam = tables["part_asset_map"]
    pam_a = pam[pam["asset_id"] == asset_id]
    parts_df = tables["parts"].set_index("part_id")
    inv_df = tables["inventory"]
    latest_inv = inv_df[inv_df["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"]).groupby("part_id").last()
    inv_eta_map = _build_inv_eta_map(tables, as_of_date)

    req_parts: list[schemas.AssetRequiredPart] = []
    for _, pr in pam_a.iterrows():
        pid = str(pr["part_id"])
        if pid not in parts_df.index:
            continue
        p_info = parts_df.loc[pid]
        rep_qty = int(p_info["repair_qty"])
        if pid in latest_inv.index:
            avail = max(0, int(latest_inv.loc[pid]["on_hand"]) - int(latest_inv.loc[pid]["reserved_qty"]))
            open_po = int(latest_inv.loc[pid]["open_po_qty"])
        else:
            avail = 0
            open_po = 0

        if avail >= rep_qty:
            st: Any = "Ready"
            tl: schemas.TrafficLight = "green"
        elif avail > 0 or open_po > 0:
            st = "Constrained"
            tl = "amber"
        else:
            st = "Blocked"
            tl = "red"

        req_parts.append(
            schemas.AssetRequiredPart(
                part_id=pid,
                part_name=str(p_info["part_name"]),
                component=None if pd.isna(p_info.get("component")) else str(p_info.get("component")),
                qty_per_asset=int(pr["qty_per_asset"]),
                repair_qty=rep_qty,
                available_stock=avail,
                open_po_qty=open_po,
                open_po_eta_date=inv_eta_map.get(pid),
                stock_status=st,
                traffic_light=tl,
            )
        )

    # Recent technician notes for this asset <= as_of_date
    notes_df = tables["notes"]
    notes_a = notes_df[(notes_df["asset_id"] == asset_id) & (notes_df["date"] <= as_of_date)].sort_values("date", ascending=False).head(8)
    extracted = extract_note_features(notes_a, as_of_date=as_of_date, use_llm=False)
    ext_map = {e.note_id: e for e in extracted}
    recent_notes = [
        schemas.NoteSnippet(
            note_id=str(nr["note_id"]),
            date=str(nr["date"]),
            text=str(nr["text"]),
            failure_mode=ext_map[str(nr["note_id"])].failure_mode if str(nr["note_id"]) in ext_map else None,
            severity=ext_map[str(nr["note_id"])].severity if str(nr["note_id"]) in ext_map else None,
        )
        for _, nr in notes_a.iterrows()
    ]

    ml_val = asset_rec.ml_failure_score
    delta = round(ml_val - asset_rec.failure_risk_index, 4) if ml_val is not None else None
    comp_exp = (
        f"Heuristic risk index ({asset_rec.failure_risk_index:.2f}) vs. HistGradientBoosting ML score ({ml_val:.2f})."
        if ml_val is not None
        else f"Heuristic risk index ({asset_rec.failure_risk_index:.2f}); ML baseline unavailable for this asset."
    )

    return schemas.AssetDetailResponse(
        asset=asset_rec,
        downtime_cost_per_hr=float(a_row["downtime_cost_per_hr"]),
        age=int(a_row["age"]),
        sensor_trends=sensor_trends,
        top_factors=top_factors,
        required_parts=req_parts,
        recent_notes=recent_notes,
        score_comparison=schemas.ScoreComparison(
            heuristic_risk_index=asset_rec.failure_risk_index,
            ml_failure_score=ml_val,
            delta=delta,
            explanation=comp_exp,
        ),
    )


def build_inventory_health_response(state: dict[str, Any]) -> schemas.InventoryHealthResponse:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    scored_df = pipeline["scored_proc_df"]
    inv = tables["inventory"]
    inv = inv[inv["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"]).groupby("part_id", as_index=False).last()
    inv_map = {str(r["part_id"]): r for _, r in inv.iterrows()}
    parts_map = {str(r["part_id"]): r for _, r in tables["parts"].iterrows()}

    items: list[schemas.InventoryHealthItem] = []
    matrix_acc: dict[tuple[str, str], dict[str, Any]] = {}
    total_inv_value = 0.0
    total_cap_tied = 0.0
    overstock_cnt = 0
    dead_stock_cnt = 0

    for _, row in scored_df.iterrows():
        pid = str(row["part_id"])
        inv_r = inv_map.get(pid)
        p_r = parts_map.get(pid)
        unit_cost = float(p_r["unit_cost"]) if p_r is not None else 0.0
        on_hand = int(inv_r["on_hand"]) if inv_r is not None else 0
        reserved = int(inv_r["reserved_qty"]) if inv_r is not None else 0
        avail = _safe_int(row.get("available_now"), max(0, on_hand - reserved))
        min_s = int(inv_r["min_stock"]) if inv_r is not None else 0
        max_s = int(inv_r["max_stock"]) if inv_r is not None else 0
        abc = str(row.get("abc_class", "B"))
        ved = str(row.get("ved_class", "E"))
        fsn = str(row.get("fsn_class", "S"))
        excess = _safe_int(row.get("excess_qty"), 0)
        cap_tied = round(float(row.get("capital_tied_up") or 0.0), 2)
        is_over = excess > 0
        is_dead = fsn == "N" and avail > 0
        stock_gap = _safe_float(row.get("stock_gap"))

        total_inv_value += on_hand * unit_cost
        total_cap_tied += cap_tied
        if is_over:
            overstock_cnt += 1
        if is_dead:
            dead_stock_cnt += 1

        tl: schemas.TrafficLight = "red" if (stock_gap is not None and stock_gap < 0) else ("amber" if (is_over or is_dead) else "green")
        items.append(
            schemas.InventoryHealthItem(
                part_id=pid,
                part_name=str(row.get("part_name", pid)),
                abc_class=abc,  # type: ignore[arg-type]
                ved_class=ved,  # type: ignore[arg-type]
                fsn_class=fsn,  # type: ignore[arg-type]
                on_hand=on_hand,
                reserved_qty=reserved,
                available_stock=avail,
                min_stock=min_s,
                max_stock=max_s,
                reorder_point=_safe_float(row.get("reorder_point")),
                stock_gap=stock_gap,
                days_of_cover=_safe_float(row.get("days_of_cover")),
                excess_qty=excess,
                capital_tied_up=cap_tied,
                is_overstock=is_over,
                is_dead_stock=is_dead,
                traffic_light=tl,
            )
        )

        cell = matrix_acc.setdefault((abc, ved), {"count": 0, "value": 0.0, "over": 0})
        cell["count"] += 1
        cell["value"] += on_hand * unit_cost
        if is_over:
            cell["over"] += 1

    matrix: list[schemas.AbcVedCell] = []
    for abc in ("A", "B", "C"):
        for ved in ("V", "E", "D"):
            c = matrix_acc.get((abc, ved), {"count": 0, "value": 0.0, "over": 0})
            matrix.append(
                schemas.AbcVedCell(
                    abc_class=abc,  # type: ignore[arg-type]
                    ved_class=ved,  # type: ignore[arg-type]
                    part_count=int(c["count"]),
                    total_value=round(float(c["value"]), 2),
                    overstock_count=int(c["over"]),
                )
            )

    return schemas.InventoryHealthResponse(
        as_of_date=as_of_date,
        total_inventory_value=round(total_inv_value, 2),
        total_capital_tied_up=round(total_cap_tied, 2),
        overstock_count=overstock_cnt,
        dead_stock_count=dead_stock_cnt,
        abc_ved_matrix=matrix,
        items=items,
    )


def build_suppliers_response(state: dict[str, Any]) -> schemas.SuppliersResponse:
    tables = state["tables"]
    pipeline = state["pipeline"]
    as_of_date = str(state["as_of_date"])

    vendors_df = tables["vendors"]
    parts_df = tables["parts"]
    pam_df = tables["part_asset_map"]
    scored_df = pipeline["scored_proc_df"]
    scored_map = {str(r["part_id"]): r for _, r in scored_df.iterrows()}

    items: list[schemas.SupplierPerformanceItem] = []
    for _, vr in vendors_df.sort_values("vendor_id").iterrows():
        vid = str(vr["vendor_id"])
        v_parts = parts_df[parts_df["vendor_id"] == vid]
        pids = sorted(v_parts["part_id"].astype(str).tolist())
        crit_cnt = 0
        open_po_cnt = 0
        overdue_cnt = 0
        for pid in pids:
            sr = scored_map.get(pid)
            if sr is not None:
                if sr.get("tier") in ("Order now", "Order this week"):
                    crit_cnt += 1
                if float(sr.get("open_po_qty") or 0) > 0:
                    open_po_cnt += 1
                if bool(sr.get("po_overdue", False)):
                    overdue_cnt += 1

        exp_assets = pam_df[pam_df["part_id"].isin(pids)]["asset_id"].nunique()
        ot_rate = float(vr["on_time_rate"])
        lt_mean = float(vr["lead_time_mean_days"])
        if ot_rate < 0.80 or overdue_cnt > 0 or lt_mean >= 35.0:
            r_status: Any = "High Risk"
            tl: schemas.TrafficLight = "red"
        elif ot_rate < 0.90 or crit_cnt > 0:
            r_status = "Watch"
            tl = "amber"
        else:
            r_status = "Reliable"
            tl = "green"

        items.append(
            schemas.SupplierPerformanceItem(
                vendor_id=vid,
                vendor_name=str(vr["vendor_name"]),
                lead_time_mean_days=round(lt_mean, 1),
                lead_time_std_days=round(float(vr["lead_time_std_days"]), 1),
                on_time_rate=round(ot_rate, 3),
                min_order_qty=int(vr["min_order_qty"]),
                parts_supplied_count=len(pids),
                critical_parts_count=crit_cnt,
                exposed_assets_count=int(exp_assets),
                open_po_count=open_po_cnt,
                overdue_po_count=overdue_cnt,
                exposed_part_ids=pids,
                risk_status=r_status,
                traffic_light=tl,
            )
        )

    return schemas.SuppliersResponse(
        as_of_date=as_of_date,
        total_vendors=len(items),
        items=items,
    )


def build_backtest_response(state: dict[str, Any]) -> schemas.BacktestResponse:
    if "backtest_cache" not in state:
        bt = run_rolling_backtest(state["tables"])
        rag_eval = evaluate_rag_golden_set(state["retriever"], top_k=5)
        state["backtest_cache"] = (bt, rag_eval)

    bt, rag_eval = state["backtest_cache"]
    cutoffs = bt.get("cutoffs", [])
    valid = [c for c in cutoffs if c.get("defined")]
    primary = valid[1] if len(valid) >= 2 else (valid[0] if valid else {})

    h_block = primary.get("heuristic", {})
    tf = h_block.get("threshold_flag", {})
    tk = h_block.get("topk_flag", {})
    ml_block = primary.get("ml_baseline") or {}
    ml_tk = ml_block.get("topk") or {}

    h_metrics = schemas.BacktestMetrics(
        as_of_date=str(primary.get("as_of_date", config.AS_OF_DATE)),
        tp=int(tf.get("tp", 0)),
        fp=int(tf.get("fp", 0)),
        fn=int(tf.get("fn", 0)),
        tn=int(tf.get("tn", 0)),
        total_positive_assets=int(tf.get("total_positive_assets", 0)),
        precision=_safe_float(tf.get("precision")),
        recall=_safe_float(tf.get("recall")),
        base_rate=_safe_float(tf.get("base_rate")),
        precision_at_k=_safe_float(tk.get("precision")),
        recall_at_k=_safe_float(tk.get("recall")),
        total_failure_events=int(tf.get("event_total", 0)),
        events_on_flagged=int(tf.get("events_on_flagged_assets", 0)),
    )

    ml_comp = schemas.MlVsHeuristicComparison(
        heuristic_auc=_safe_float(h_block.get("roc_auc")),
        ml_auc=_safe_float(ml_block.get("roc_auc")),
        heuristic_precision_at_k=_safe_float(tk.get("precision")),
        ml_precision_at_k=_safe_float(ml_tk.get("precision")),
        notes="Strict time-based split <= cutoff date; weak recall/precision reported honestly.",
    )

    rolling_windows: list[schemas.RollingBacktestWindow] = []
    for c in valid:
        pc = c.get("policy_comparison") or {}
        pa = pc.get("policy_a_historical_mean") or {}
        pc_mm = pc.get("policy_c_minmax") or {}
        pb = pc.get("policy_b_planner_mc_rop") or {}
        rolling_windows.append(
            schemas.RollingBacktestWindow(
                cutoff_date=str(c["as_of_date"]),
                policy_a_stockouts=int(pa.get("stockout_events", 0)),
                policy_a_inventory_value=float(pa.get("ending_inventory_value", 0.0)),
                policy_a_downtime_exposure=float(pa.get("estimated_downtime_hours_exposure", 0.0)),
                policy_a_expedite_cost=float(pa.get("estimated_expedite_cost", 0.0)),
                policy_c_minmax_stockouts=int(pc_mm.get("stockout_events", 0)),
                policy_c_minmax_inventory_value=float(pc_mm.get("ending_inventory_value", 0.0)),
                policy_c_minmax_downtime_exposure=float(pc_mm.get("estimated_downtime_hours_exposure", 0.0)),
                policy_c_minmax_expedite_cost=float(pc_mm.get("estimated_expedite_cost", 0.0)),
                policy_b_stockouts=int(pb.get("stockout_events", 0)),
                policy_b_inventory_value=float(pb.get("ending_inventory_value", 0.0)),
                policy_b_downtime_exposure=float(pb.get("estimated_downtime_hours_exposure", 0.0)),
                policy_b_expedite_cost=float(pb.get("estimated_expedite_cost", 0.0)),
            )
        )

    rag_metrics = schemas.RagEvalMetrics(
        recall_at_k=float(rag_eval.get("recall_at_k", 1.0)),
        bm25_recall_at_k=float(rag_eval.get("bm25_recall_at_k", 0.0)),
        dense_recall_at_k=float(rag_eval.get("dense_recall_at_k", 0.0)),
        citation_coverage=float(rag_eval.get("citation_coverage", 1.0)),
        groundedness_rate=float(rag_eval.get("groundedness_rate", 1.0)),
        prompt_injection_pass_rate=float(rag_eval.get("prompt_injection_pass_rate", 1.0)),
        golden_set_size=int(rag_eval.get("golden_set_size", 32)),
    )

    return schemas.BacktestResponse(
        eval_window_days=config.EVAL_WINDOW_DAYS,
        flag_threshold=config.FLAG_THRESHOLD,
        capacity_k=config.CAPACITY_K,
        heuristic_metrics=h_metrics,
        ml_comparison=ml_comp,
        rolling_windows=rolling_windows,
        cumulative_stockouts=bt.get("cumulative_stockouts", []),
        policy_summary=bt.get("summary", {}),
        rag_eval=rag_metrics,
        disclaimer=(
            "Rolling backtest evaluates asset failure flags on real Azure PdM events and compares "
            "synthetic policy behavior on generated supply/cost layers; it does not demonstrate real factory procurement savings."
        ),
    )


def run_what_if_simulation(state: dict[str, Any], req: schemas.SimulateRequest) -> schemas.SimulateResponse:
    tables = state["tables"]
    as_of_date = str(state["as_of_date"])
    scenarios_list = state.get("scenarios", [])

    scenario_spec: dict[str, Any] = {
        "id": req.scenario_id or "CUSTOM",
        "description": "Custom interactive what-if simulation",
        "part_id": req.part_id,
        "asset_id": req.asset_id,
        "overrides": {},
        "vendor_delay_days": req.vendor_delay_days,
        "demand_multiplier": req.demand_multiplier,
        "order_qty_override": req.order_qty_override,
        "expedite": req.expedite,
    }

    if req.scenario_id:
        match = next((s for s in scenarios_list if s.get("id") == req.scenario_id), None)
        if match:
            scenario_spec["description"] = match.get("description", scenario_spec["description"])
            scenario_spec["overrides"] = dict(match.get("overrides") or {})
            if not scenario_spec["part_id"]:
                scenario_spec["part_id"] = match.get("part_id")
            if scenario_spec["asset_id"] is None:
                scenario_spec["asset_id"] = match.get("asset_id")

    if req.on_hand_override is not None and scenario_spec.get("part_id"):
        inv_ovr = scenario_spec["overrides"].setdefault("inventory", {})
        inv_ovr[str(scenario_spec["part_id"])] = {"on_hand": int(req.on_hand_override)}

    if req.criticality_override is not None and scenario_spec.get("asset_id") is not None:
        ast_ovr = scenario_spec["overrides"].setdefault("assets", {})
        ast_ovr[str(scenario_spec["asset_id"])] = {"criticality": req.criticality_override}

    sim_out = engine_simulate_scenario(tables, scenario_spec, as_of_date=as_of_date)

    bk = sim_out["before"]["kpis"]
    ak = sim_out["after"]["kpis"]
    d = sim_out["deltas"]

    before_snap = schemas.SimulationSnapshot(
        order_now_count=int(bk.get("order_now_count", 0)),
        total_suggested_spend=float(bk.get("total_suggested_order_spend", 0.0)),
        total_downtime_exposure=float(bk.get("downtime_cost_exposure", 0.0)),
        avg_shortage_probability=float(d.get("avg_shortage_prob_before", 0.0)),
        blocked_assets_count=int(bk.get("blocked_maintenance_count", 0)),
    )
    after_snap = schemas.SimulationSnapshot(
        order_now_count=int(ak.get("order_now_count", 0)),
        total_suggested_spend=float(ak.get("total_suggested_order_spend", 0.0)),
        total_downtime_exposure=float(ak.get("downtime_cost_exposure", 0.0)),
        avg_shortage_probability=float(d.get("avg_shortage_prob_after", 0.0)),
        blocked_assets_count=int(ak.get("blocked_maintenance_count", 0)),
    )
    deltas = schemas.SimulationDeltas(
        order_now_delta=after_snap.order_now_count - before_snap.order_now_count,
        spend_delta=round(after_snap.total_suggested_spend - before_snap.total_suggested_spend, 2),
        downtime_exposure_delta=round(after_snap.total_downtime_exposure - before_snap.total_downtime_exposure, 2),
        shortage_prob_delta=round(after_snap.avg_shortage_probability - before_snap.avg_shortage_probability, 4),
        blocked_assets_delta=after_snap.blocked_assets_count - before_snap.blocked_assets_count,
    )

    vendor_map = _build_vendor_map(tables)
    inv_eta_map = _build_inv_eta_map(tables, as_of_date)
    aliases_by_part = _build_aliases_by_part(tables)
    part_lines_map = _build_part_lines_map(tables)
    overrides_map = db.get_overrides_map()

    newly_crit_ids = {r["part_id"] for r in sim_out.get("newly_critical_parts", [])}
    after_proc_recs = [
        shape_procurement_rec(r, vendor_map, inv_eta_map, aliases_by_part, part_lines_map, overrides_map)
        for r in sim_out["after"]["procurement"]
        if r["part_id"] in newly_crit_ids
    ]

    affected_aids = {int(r["asset_id"]) for r in sim_out.get("affected_assets", [])}
    affected_maint: list[schemas.MaintenanceRecommendation] = []
    for r in sim_out["after"]["maintenance"]:
        if int(r["asset_id"]) in affected_aids:
            hi = r.get("health_indicators") or {}
            raw_st = str(r.get("availability_status", "Ready"))
            avail_st: Any = "Ready" if raw_st == "Deferred: crew hours" else raw_st
            fri = float(hi.get("failure_risk_index", 0.0) or 0.0)
            affected_maint.append(
                schemas.MaintenanceRecommendation(
                    asset_id=int(r["asset_id"]),
                    model=str(r.get("model", "")),
                    line_id=str(r.get("line_id", "")),
                    criticality=str(r.get("criticality", "B")),  # type: ignore[arg-type]
                    sensor_anomaly=_safe_float(hi.get("sensor_anomaly")),
                    error_score=_safe_float(hi.get("error_score")),
                    failure_risk_index=round(fri, 4),
                    ml_failure_score=_safe_float(hi.get("ml_failure_score")),
                    health_score=round(float(hi.get("health_score", 100.0 * (1.0 - fri))), 2),
                    maintenance_priority_score=round(float(r.get("maintenance_priority_score", 0.0)), 2),
                    est_days_to_failure=_safe_float(r.get("est_days_to_failure")),
                    suggested_inspection_target=r.get("suggested_inspection_target"),
                    required_part_id=r.get("provisional_required_part"),
                    required_part_name=r.get("provisional_required_part_name"),
                    required_qty=r.get("provisional_required_qty"),
                    estimated_crew_hours=float(r.get("estimated_crew_hours") or 0.0),
                    availability_status=avail_st,
                    crew_schedule_status=raw_st,
                    traffic_light=_maint_traffic_light(raw_st, fri),
                    scheduling_constraint_reason=str(r.get("scheduling_constraint_reason") or ""),
                    repeat_failure_count=int(r.get("repeat_failure_count", 0)),
                )
            )

    part_comp = None
    target_pid = scenario_spec.get("part_id")
    if target_pid:
        p_delta = next((d_row for d_row in sim_out.get("part_deltas", []) if d_row["part_id"] == target_pid), None)
        if p_delta:
            est_cost = float(p_delta.get("after_estimated_cost") or 0.0)
            exp_prem = round(est_cost * float(config.EXPEDITE_PREMIUM_RATE), 2) if req.expedite else 0.0
            part_comp = schemas.PartSimulationComparison(
                part_id=str(target_pid),
                part_name=str(p_delta.get("part_name", target_pid)),
                before_shortage_prob=float(p_delta.get("before_shortage_probability") or 0.0),
                after_shortage_prob=float(p_delta.get("after_shortage_probability") or 0.0),
                before_lead_time_gap=_safe_float(p_delta.get("before_lead_time_gap")),
                after_lead_time_gap=_safe_float(p_delta.get("after_lead_time_gap")),
                before_tier=str(p_delta.get("before_tier", "Monitor")),
                after_tier=str(p_delta.get("after_tier", "Monitor")),
                expedite_premium_cost=exp_prem,
                mitigation_summary=(
                    f"Expedite reduces effective lead time at +${exp_prem:,.2f} premium."
                    if req.expedite
                    else (
                        f"Evaluate expediting or alternate vendor for {target_pid} to close gap."
                        if (p_delta.get("after_lead_time_gap") is not None and p_delta["after_lead_time_gap"] < 0)
                        else f"Scenario keeps {target_pid} within acceptable coverage bounds."
                    )
                ),
            )

    rec_mit = (
        f"Expedite affected open POs (+{int(config.EXPEDITE_PREMIUM_RATE * 100)}% premium) and prioritize Order now items."
        if deltas.order_now_delta > 0 or deltas.shortage_prob_delta > 0.05
        else "Current mitigation parameters stabilize shortage exposure without escalating new Order now parts."
    )

    return schemas.SimulateResponse(
        scenario_label=str(scenario_spec["description"]),
        baseline_mutated=False,
        before=before_snap,
        after=after_snap,
        deltas=deltas,
        newly_critical_parts=after_proc_recs,
        affected_assets=affected_maint,
        part_comparison=part_comp,
        recommended_mitigation=rec_mit,
    )


def build_brief_response(state: dict[str, Any]) -> schemas.BriefResponse:
    brief = tool_generate_weekly_brief(state=state)
    return schemas.BriefResponse(
        as_of_date=str(brief["as_of_date"]),
        markdown=str(brief["markdown"]),
        top_procurement_count=int(brief["top_procurement_count"]),
        top_maintenance_count=int(brief["top_maintenance_count"]),
        total_estimated_spend=float(brief["total_estimated_spend"]),
        purchase_request_rows=list(brief.get("purchase_request_rows", [])),
    )


def initialize_app_state() -> dict[str, Any]:
    """Load validated tables, run pure-Python engine + Hybrid RAG, and init SQLite."""
    db.init_db()
    return build_planner_state(as_of_date=config.AS_OF_DATE, use_gemini_embeddings=False)
