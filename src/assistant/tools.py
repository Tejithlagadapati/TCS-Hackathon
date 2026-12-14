"""11 read-only deterministic tools exposing Python engine and Hybrid RAG outputs."""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pandas as pd

import config
from src.assistant.brief import generate_weekly_brief_data
from src.assistant.note_extractor import compute_repeat_failure_counts, extract_note_features
from src.assistant.rag import HybridRetriever, evaluate_rag_golden_set, format_retrieved_context
from src.data.validate import validate_processed_dir
from src.engine.backtest import run_rolling_backtest
from src.engine.planning import plan_procurement_budget
from src.engine.scenarios import run_engine_pipeline, simulate_scenario as engine_simulate_scenario

TOOL_NAMES: list[str] = [
    "get_dashboard_summary",
    "get_shortages",
    "get_procurement_priorities",
    "get_maintenance_priorities",
    "get_part_details",
    "get_asset_details",
    "explain_recommendation",
    "get_budget_plan",
    "simulate_scenario",
    "search_knowledge_base",
    "generate_weekly_brief",
]

_DEFAULT_STATE_CACHE: dict[str, dict[str, Any]] = {}


def _to_json_safe(obj: Any) -> Any:
    """Recursively convert pandas/numpy objects and NaNs into JSON-safe Python types."""
    if obj is None:
        return None
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else round(v, 4)
    if isinstance(obj, (str,)):
        return obj
    if isinstance(obj, pd.Timestamp):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_to_json_safe(x) for x in obj]
    if hasattr(obj, "to_dict"):
        return _to_json_safe(obj.to_dict(orient="records"))
    if hasattr(obj, "model_dump"):
        return _to_json_safe(obj.model_dump())
    return str(obj)


def build_planner_state(
    as_of_date: str = config.AS_OF_DATE,
    use_gemini_embeddings: bool = False,
) -> dict[str, Any]:
    """Load validated tables, run engine pipeline, extract notes, and build HybridRetriever."""
    tables, warnings = validate_processed_dir(config.PROCESSED_DATA_DIR, as_of_date=as_of_date)

    oem_path = config.ROOT_DIR / "data" / "oem_manuals.json"
    oem_manuals = json.loads(oem_path.read_text(encoding="utf-8")) if oem_path.exists() else []

    scn_path = config.PROCESSED_DATA_DIR / "scenarios.json"
    scenarios = json.loads(scn_path.read_text(encoding="utf-8")) if scn_path.exists() else []

    prov_path = config.PROCESSED_DATA_DIR / "provenance.json"
    provenance = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {"source": "azure_pdm"}

    note_features = extract_note_features(tables["notes"], as_of_date=as_of_date, use_llm=False)
    repeat_failures = compute_repeat_failure_counts(
        note_features,
        parts_df=tables["parts"],
        part_asset_map_df=tables["part_asset_map"],
    )
    notes_features_df = pd.DataFrame(repeat_failures["extracted_features"])

    pipeline = run_engine_pipeline(
        tables,
        as_of_date=as_of_date,
        include_ml=True,
        notes_features_df=notes_features_df if not notes_features_df.empty else None,
    )

    retriever = HybridRetriever(as_of_date=as_of_date, use_gemini=use_gemini_embeddings)
    retriever.index(
        notes_df=tables["notes"],
        oem_manuals=oem_manuals,
        parts_df=tables["parts"],
        part_asset_map_df=tables["part_asset_map"],
    )

    return {
        "as_of_date": as_of_date,
        "tables": tables,
        "validation_warnings": warnings,
        "provenance": provenance,
        "scenarios": scenarios,
        "oem_manuals": oem_manuals,
        "repeat_failures": repeat_failures,
        "pipeline": pipeline,
        "retriever": retriever,
    }


def _resolve_state(state: dict[str, Any] | None) -> dict[str, Any]:
    """Return provided state or cached baseline planner state."""
    if state is not None:
        return state
    key = config.AS_OF_DATE
    if key not in _DEFAULT_STATE_CACHE:
        _DEFAULT_STATE_CACHE[key] = build_planner_state(as_of_date=key)
    return _DEFAULT_STATE_CACHE[key]


def _get_pipeline(s: dict[str, Any]) -> dict[str, Any]:
    if "pipeline" in s and isinstance(s["pipeline"], dict):
        return s["pipeline"]
    return s


def _get_proc_recs(s: dict[str, Any]) -> list[dict[str, Any]]:
    p = _get_pipeline(s)
    if "procurement_recommendations" in p:
        return list(p["procurement_recommendations"])
    return []


def _get_maint_recs(s: dict[str, Any]) -> list[dict[str, Any]]:
    p = _get_pipeline(s)
    if "maintenance_recommendations" in p:
        return list(p["maintenance_recommendations"])
    return []


def get_dashboard_summary(
    state: dict[str, Any] | None = None,
    include_backtest: bool = False,
) -> dict[str, Any]:
    """Return plant KPIs, provenance source, top urgent parts/assets, domain summaries, and optional backtest."""
    s = _resolve_state(state)
    p = _get_pipeline(s)
    kpis = dict(p.get("kpis", {}))
    proc_recs = _get_proc_recs(s)
    maint_recs = _get_maint_recs(s)
    tables = s.get("tables") or {}

    top_parts = sorted(
        [r for r in proc_recs if r.get("tier") in ("Order now", "Order this week")],
        key=lambda r: (-float(r.get("priority_score", 0.0) or 0.0), str(r.get("part_id", ""))),
    )[:5]
    top_assets = sorted(
        maint_recs,
        key=lambda r: (-float(r.get("maintenance_priority_score", 0.0) or 0.0), int(r.get("asset_id", 0))),
    )[:5]

    # Supplier summary
    vendor_summary: list[dict[str, Any]] = []
    vendors_df = tables.get("vendors")
    parts_df = tables.get("parts")
    scored_df = p.get("scored_proc_df")
    scored_map = (
        {str(r["part_id"]): r.to_dict() for _, r in scored_df.iterrows()}
        if isinstance(scored_df, pd.DataFrame) and not scored_df.empty
        else {}
    )
    if isinstance(vendors_df, pd.DataFrame) and not vendors_df.empty:
        for _, vr in vendors_df.sort_values("vendor_id").iterrows():
            vid = str(vr["vendor_id"])
            v_pids = (
                parts_df[parts_df["vendor_id"].astype(str) == vid]["part_id"].astype(str).tolist()
                if isinstance(parts_df, pd.DataFrame) and not parts_df.empty
                else []
            )
            crit_cnt = sum(
                1 for pid in v_pids if (scored_map.get(pid) or {}).get("tier") in ("Order now", "Order this week")
            )
            overdue_cnt = sum(
                1 for pid in v_pids if bool((scored_map.get(pid) or {}).get("po_overdue", False))
            )
            vendor_summary.append(
                {
                    "vendor_id": vid,
                    "vendor_name": str(vr["vendor_name"]),
                    "lead_time_mean_days": float(vr["lead_time_mean_days"]),
                    "lead_time_std_days": float(vr["lead_time_std_days"]),
                    "on_time_rate": float(vr["on_time_rate"]),
                    "min_order_qty": int(vr["min_order_qty"]),
                    "parts_count": len(v_pids),
                    "critical_parts_count": crit_cnt,
                    "overdue_po_count": overdue_cnt,
                }
            )

    # Overstock & dead stock summary
    overstock_items = [
        {
            "part_id": r.get("part_id"),
            "part_name": r.get("part_name"),
            "ved_class": r.get("ved_class"),
            "fsn_class": r.get("fsn_class"),
            "available_stock": r.get("available_stock"),
            "excess_qty": r.get("excess_qty"),
            "capital_tied_up": r.get("capital_tied_up"),
            "days_of_cover": r.get("days_of_cover"),
            "is_dead_stock": (r.get("fsn_class") == "N" and (r.get("available_stock") or 0) > 0),
        }
        for r in proc_recs
        if (r.get("excess_qty") or 0) > 0
        or r.get("tier") == "Overstock review"
        or (r.get("fsn_class") == "N" and (r.get("available_stock") or 0) > 0)
    ]
    overstock_items.sort(key=lambda x: (-float(x.get("capital_tied_up") or 0.0), str(x.get("part_id", ""))))
    dead_stock_count = sum(1 for it in overstock_items if it["is_dead_stock"])

    # Demand spikes & uplift summary
    spike_items = [
        {
            "part_id": r.get("part_id"),
            "part_name": r.get("part_name"),
            "d_base": r.get("d_base"),
            "d_load_uplift": r.get("d_load_uplift"),
            "d_risk_uplift": r.get("d_risk_uplift"),
            "forecast_daily_demand": r.get("forecast_daily_demand"),
            "p50_demand": r.get("p50_demand"),
            "p90_demand": r.get("p90_demand"),
            "load_factor": r.get("load_factor"),
            "spike_flag": bool(r.get("spike_flag", False)),
        }
        for r in proc_recs
        if bool(r.get("spike_flag", False))
        or float(r.get("d_risk_uplift") or 0.0) > 0.0
        or float(r.get("d_load_uplift") or 0.0) > 0.0
    ]
    spike_items.sort(
        key=lambda x: (
            not x["spike_flag"],
            -float((x.get("d_risk_uplift") or 0.0) + (x.get("d_load_uplift") or 0.0)),
            str(x.get("part_id", "")),
        )
    )

    # Slow-moving vital parts (VED=V, FSN in S/N)
    slow_vital = [
        {
            "part_id": r.get("part_id"),
            "part_name": r.get("part_name"),
            "ved_class": r.get("ved_class"),
            "fsn_class": r.get("fsn_class"),
            "tier": r.get("tier"),
            "available_stock": r.get("available_stock"),
            "reorder_point": r.get("reorder_point"),
            "safety_stock": r.get("safety_stock"),
            "days_of_cover": r.get("days_of_cover"),
        }
        for r in proc_recs
        if r.get("ved_class") == "V" and r.get("fsn_class") in ("S", "N")
    ]

    # Crew capacity summary
    scheduled_hrs = round(
        sum(
            float(r.get("estimated_crew_hours") or 0.0)
            for r in maint_recs
            if bool(r.get("scheduled", False))
        ),
        2,
    )
    crew_summary = {
        "crew_hours_limit": float(config.CREW_HOURS_LIMIT),
        "crew_hours_scheduled": scheduled_hrs,
        "ready_count": int(kpis.get("ready_maintenance_count", 0)),
        "constrained_count": int(kpis.get("constrained_maintenance_count", 0)),
        "blocked_count": int(kpis.get("blocked_maintenance_count", 0)),
        "deferred_count": int(kpis.get("deferred_maintenance_count", 0)),
    }

    # Alias merge summary
    alias_df = tables.get("part_aliases")
    part_name_map = (
        dict(zip(parts_df["part_id"].astype(str), parts_df["part_name"].astype(str)))
        if isinstance(parts_df, pd.DataFrame) and not parts_df.empty
        else {}
    )
    alias_groups: dict[str, list[str]] = {}
    total_aliases = 0
    if isinstance(alias_df, pd.DataFrame) and not alias_df.empty:
        total_aliases = len(alias_df)
        for _, ar in alias_df.iterrows():
            pid = str(ar["part_id"]).upper()
            raw = str(ar["raw_name"]).strip()
            if raw:
                alias_groups.setdefault(pid, []).append(raw)
    alias_mappings = [
        {"part_id": pid, "part_name": part_name_map.get(pid, pid), "aliases": aliases}
        for pid, aliases in sorted(alias_groups.items())
    ]

    # Repeat failures summary
    rf = s.get("repeat_failures") or {}
    rf_parts = sorted((rf.get("by_part") or {}).items(), key=lambda kv: (-int(kv[1]), str(kv[0])))[:5]
    rf_assets = sorted((rf.get("by_asset") or {}).items(), key=lambda kv: (-int(kv[1]), int(kv[0])))[:5]
    repeat_failure_summary = {
        "total_notes_analyzed": int(rf.get("total_notes_analyzed", 0)),
        "top_parts": [{"part_id": k, "repeat_note_count": int(v)} for k, v in rf_parts],
        "top_assets": [{"asset_id": int(k), "repeat_note_count": int(v)} for k, v in rf_assets],
    }

    # Optional or cached rolling backtest summary
    backtest_summary: dict[str, Any] | None = None
    if include_backtest and "backtest_cache" not in s and tables:
        bt = run_rolling_backtest(tables)
        ret = s.get("retriever")
        rag_eval = evaluate_rag_golden_set(ret, top_k=5) if ret is not None else {}
        s["backtest_cache"] = (bt, rag_eval)
    if "backtest_cache" in s:
        bt, rag_eval = s["backtest_cache"]
        bt_sum = dict(bt.get("summary") or {})
        valid_cutoffs = [c for c in bt.get("cutoffs", []) if c.get("defined")]
        primary = valid_cutoffs[1] if len(valid_cutoffs) >= 2 else (valid_cutoffs[0] if valid_cutoffs else {})
        h_block = primary.get("heuristic") or {}
        ml_block = primary.get("ml_baseline") or {}
        backtest_summary = {
            **bt_sum,
            "primary_cutoff_date": primary.get("as_of_date"),
            "heuristic_roc_auc": h_block.get("roc_auc"),
            "ml_roc_auc": ml_block.get("roc_auc"),
            "rag_eval": rag_eval,
        }

    payload: dict[str, Any] = {
        "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
        "provenance_source": (s.get("provenance") or {}).get("source", "azure_pdm"),
        "kpis": kpis,
        "top_urgent_parts": [
            {
                "part_id": r.get("part_id"),
                "part_name": r.get("part_name"),
                "tier": r.get("tier"),
                "priority_score": r.get("priority_score"),
                "available_stock": r.get("available_stock"),
                "lead_time_gap": r.get("lead_time_gap"),
                "suggested_order_qty": r.get("suggested_order_qty"),
                "estimated_cost": r.get("estimated_cost"),
                "shortage_probability": r.get("shortage_probability"),
                "override_rules": r.get("override_rules", []),
            }
            for r in top_parts
        ],
        "top_urgent_assets": [
            {
                "asset_id": r.get("asset_id"),
                "line_id": r.get("line_id"),
                "criticality": r.get("criticality"),
                "maintenance_priority_score": r.get("maintenance_priority_score"),
                "failure_risk_index": (r.get("health_indicators") or {}).get("failure_risk_index"),
                "availability_status": r.get("availability_status"),
                "provisional_required_part": r.get("provisional_required_part"),
            }
            for r in top_assets
        ],
        "vendor_summary": vendor_summary,
        "overstock_dead_stock_summary": {
            "overstock_count": int(kpis.get("overstock_count", len(overstock_items))),
            "dead_stock_count": dead_stock_count,
            "total_capital_tied_up": kpis.get("capital_tied_up_overstock", 0.0),
            "items": overstock_items[:6],
        },
        "demand_spike_summary": {
            "spike_parts_count": sum(1 for x in spike_items if x["spike_flag"]),
            "items": spike_items[:6],
        },
        "slow_moving_vital_parts": slow_vital[:6],
        "crew_capacity_summary": crew_summary,
        "alias_merge_summary": {
            "total_alias_mappings": total_aliases,
            "canonical_parts_with_aliases": len(alias_mappings),
            "mappings": alias_mappings[:6],
        },
        "repeat_failure_summary": repeat_failure_summary,
        "note": "Scores are heuristic indices, not calibrated probabilities.",
    }
    if backtest_summary is not None:
        payload["backtest_summary"] = backtest_summary

    return _to_json_safe(payload)


def get_shortages(state: dict[str, Any] | None = None, limit: int = 10) -> dict[str, Any]:
    """Return parts with negative lead-time gap, zero available vital stock, or Order now tier."""
    s = _resolve_state(state)
    proc_recs = _get_proc_recs(s)
    flagged = [
        r
        for r in proc_recs
        if (r.get("lead_time_gap") is not None and float(r["lead_time_gap"]) < 0)
        or (r.get("tier") == "Order now")
        or ("E1" in (r.get("override_rules") or []))
        or (bool(r.get("urgent_mitigation_flag")))
    ]
    flagged.sort(
        key=lambda r: (-float(r.get("priority_score", 0.0) or 0.0), str(r.get("part_id", "")))
    )
    items = [
        {
            "part_id": r.get("part_id"),
            "part_name": r.get("part_name"),
            "ved_class": r.get("ved_class"),
            "tier": r.get("tier"),
            "priority_score": r.get("priority_score"),
            "available_stock": r.get("available_stock"),
            "open_po_qty": r.get("open_po_qty"),
            "po_eta_days": r.get("po_eta_days"),
            "days_of_cover": r.get("days_of_cover"),
            "lead_time_gap": r.get("lead_time_gap"),
            "gap_type": r.get("gap_type"),
            "shortage_probability": r.get("shortage_probability"),
            "suggested_order_qty": r.get("suggested_order_qty"),
            "estimated_cost": r.get("estimated_cost"),
            "override_rules": r.get("override_rules", []),
            "mitigation_actions": r.get("mitigation_actions", []),
            "exposed_assets_count": (r.get("exposed_assets") or {}).get("count", 0),
        }
        for r in flagged[: max(1, int(limit))]
    ]
    return _to_json_safe(
        {
            "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
            "shortage_count": len(flagged),
            "returned_count": len(items),
            "items": items,
        }
    )


def get_procurement_priorities(
    tier: str | None = None,
    ved_class: str | None = None,
    fsn_class: str | None = None,
    spike_only: bool = False,
    limit: int = 15,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return ranked procurement recommendations filtered optionally by tier, VED/FSN class, or demand spike."""
    s = _resolve_state(state)
    proc_recs = _get_proc_recs(s)
    filtered = list(proc_recs)
    if tier:
        filtered = [r for r in filtered if str(r.get("tier", "")).lower() == tier.strip().lower()]
    if ved_class:
        filtered = [r for r in filtered if str(r.get("ved_class", "")).upper() == ved_class.strip().upper()]
    if fsn_class:
        fsn_set = {x.strip().upper() for x in fsn_class.split(",") if x.strip()}
        filtered = [r for r in filtered if str(r.get("fsn_class", "")).upper() in fsn_set]
    if spike_only:
        filtered = [r for r in filtered if bool(r.get("spike_flag", False))]

    filtered.sort(
        key=lambda r: (-float(r.get("priority_score", 0.0) or 0.0), str(r.get("part_id", "")))
    )
    items = filtered[: max(1, int(limit))]
    return _to_json_safe(
        {
            "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
            "total_matching": len(filtered),
            "returned_count": len(items),
            "items": items,
        }
    )


def get_maintenance_priorities(
    status: str | None = None,
    limit: int = 15,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return ranked maintenance recommendations filtered optionally by availability status."""
    s = _resolve_state(state)
    p = _get_pipeline(s)
    kpis = dict(p.get("kpis", {}))
    maint_recs = _get_maint_recs(s)
    filtered = list(maint_recs)
    if status:
        norm = status.strip().lower()
        if norm == "deferred":
            filtered = [r for r in filtered if "deferred" in str(r.get("availability_status", "")).lower()]
        else:
            filtered = [
                r for r in filtered if str(r.get("availability_status", "")).lower() == norm
            ]

    filtered.sort(
        key=lambda r: (-float(r.get("maintenance_priority_score", 0.0) or 0.0), int(r.get("asset_id", 0)))
    )
    items = filtered[: max(1, int(limit))]
    scheduled_hrs = round(
        sum(float(r.get("estimated_crew_hours") or 0.0) for r in maint_recs if bool(r.get("scheduled", False))),
        2,
    )
    return _to_json_safe(
        {
            "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
            "total_matching": len(filtered),
            "returned_count": len(items),
            "crew_capacity_summary": {
                "crew_hours_limit": float(config.CREW_HOURS_LIMIT),
                "crew_hours_scheduled": scheduled_hrs,
                "ready_count": int(kpis.get("ready_maintenance_count", 0)),
                "constrained_count": int(kpis.get("constrained_maintenance_count", 0)),
                "blocked_count": int(kpis.get("blocked_maintenance_count", 0)),
                "deferred_count": int(kpis.get("deferred_maintenance_count", 0)),
            },
            "items": items,
        }
    )


def get_part_details(part_id: str, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return complete forecast, stock timing, linked assets, repeat-failure notes, and RAG citations for a part."""
    s = _resolve_state(state)
    raw_query = str(part_id).strip()
    pid = raw_query.upper()
    proc_recs = _get_proc_recs(s)
    rec = next((r for r in proc_recs if str(r.get("part_id", "")).upper() == pid), None)

    tables = s.get("tables") or {}
    if rec is None and "part_aliases" in tables and not tables["part_aliases"].empty:
        alias_df = tables["part_aliases"]
        match_alias = alias_df[alias_df["raw_name"].astype(str).str.strip().str.upper() == pid]
        if not match_alias.empty:
            pid = str(match_alias.iloc[0]["part_id"]).strip().upper()
            rec = next((r for r in proc_recs if str(r.get("part_id", "")).upper() == pid), None)

    if rec is None:
        return _to_json_safe({"error": f"Part {pid} not found", "part_id": pid})
    part_meta: dict[str, Any] = {}
    if "parts" in tables and not tables["parts"].empty:
        m = tables["parts"][tables["parts"]["part_id"].astype(str).str.upper() == pid]
        if not m.empty:
            part_meta = m.iloc[0].to_dict()

    vendor_meta: dict[str, Any] = {}
    vid = part_meta.get("vendor_id") or rec.get("vendor_id")
    if vid and "vendors" in tables and not tables["vendors"].empty:
        vm = tables["vendors"][tables["vendors"]["vendor_id"].astype(str) == str(vid)]
        if not vm.empty:
            vendor_meta = vm.iloc[0].to_dict()

    aliases: list[str] = []
    if "part_aliases" in tables and not tables["part_aliases"].empty:
        am = tables["part_aliases"][tables["part_aliases"]["part_id"].astype(str).str.upper() == pid]
        aliases = am["raw_name"].astype(str).tolist()

    repeat_info = s.get("repeat_failures") or {}
    repeat_count = int((repeat_info.get("by_part") or {}).get(pid, 0))

    rag_hits: list[dict[str, Any]] = []
    retriever: HybridRetriever | None = s.get("retriever")
    if retriever is not None:
        comp = part_meta.get("component")
        query_text = f"{pid} {rec.get('part_name', '')} {comp or ''}".strip()
        rag_hits = retriever.search(query_text, top_k=4, part_id=pid)

    return _to_json_safe(
        {
            "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
            "part_id": pid,
            "recommendation": rec,
            "part_metadata": part_meta,
            "vendor_metadata": vendor_meta,
            "aliases": aliases,
            "repeat_failure_note_count": repeat_count,
            "rag_citations": [
                {
                    "citation_id": h["doc_id"],
                    "citation": h["citation"],
                    "source_type": h["source_type"],
                    "title": h["title"],
                    "snippet": h["sanitized_text"],
                    "score": h["score"],
                    "date": (h.get("metadata") or {}).get("date"),
                }
                for h in rag_hits
            ],
        }
    )


def get_asset_details(asset_id: int | str, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return health indicators, maintenance priority, required parts, and notes/manuals for an asset."""
    s = _resolve_state(state)
    try:
        aid = int(str(asset_id).strip())
    except ValueError:
        return _to_json_safe({"error": f"Invalid asset_id: {asset_id}"})

    maint_recs = _get_maint_recs(s)
    rec = next((r for r in maint_recs if int(r.get("asset_id", -1)) == aid), None)

    p = _get_pipeline(s)
    health_df = p.get("asset_health_df")
    health_row: dict[str, Any] = {}
    if isinstance(health_df, pd.DataFrame) and not health_df.empty:
        hm = health_df[health_df["asset_id"].astype(int) == aid]
        if not hm.empty:
            health_row = hm.iloc[0].to_dict()

    tables = s.get("tables") or {}
    asset_row: dict[str, Any] = {}
    if "assets" in tables and not tables["assets"].empty:
        am = tables["assets"][tables["assets"]["asset_id"].astype(int) == aid]
        if not am.empty:
            asset_row = am.iloc[0].to_dict()

    if rec is None and not asset_row and not health_row:
        return _to_json_safe({"error": f"Asset {aid} not found", "asset_id": aid})

    repeat_info = s.get("repeat_failures") or {}
    repeat_count = int((repeat_info.get("by_asset") or {}).get(aid, 0))

    rag_hits: list[dict[str, Any]] = []
    retriever: HybridRetriever | None = s.get("retriever")
    if retriever is not None:
        comp = (rec or {}).get("suggested_inspection_target") or ""
        rag_hits = retriever.search(f"asset {aid} {comp} failure maintenance", top_k=4, asset_id=aid)

    return _to_json_safe(
        {
            "as_of_date": s.get("as_of_date", config.AS_OF_DATE),
            "asset_id": aid,
            "asset_metadata": asset_row,
            "health_summary": health_row,
            "maintenance_recommendation": rec,
            "repeat_failure_note_count": repeat_count,
            "rag_citations": [
                {
                    "citation_id": h["doc_id"],
                    "citation": h["citation"],
                    "source_type": h["source_type"],
                    "title": h["title"],
                    "snippet": h["sanitized_text"],
                    "score": h["score"],
                    "date": (h.get("metadata") or {}).get("date"),
                }
                for h in rag_hits
            ],
        }
    )


def explain_recommendation(part_id: str, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Explain why a part received its priority score, tier, overrides, and order quantity."""
    details = get_part_details(part_id, state=state)
    if "error" in details:
        return details
    rec = details["recommendation"]
    return _to_json_safe(
        {
            "as_of_date": details["as_of_date"],
            "part_id": details["part_id"],
            "part_name": rec.get("part_name"),
            "tier": rec.get("tier"),
            "priority_score": rec.get("priority_score"),
            "score_breakdown": rec.get("score_breakdown", {}),
            "override_rules": rec.get("override_rules", []),
            "need_to_order": rec.get("need_to_order"),
            "available_stock": rec.get("available_stock"),
            "reorder_point": rec.get("reorder_point"),
            "safety_stock": rec.get("safety_stock"),
            "forecast_daily_demand": rec.get("forecast_daily_demand"),
            "d_base": rec.get("d_base"),
            "d_load_uplift": rec.get("d_load_uplift"),
            "d_risk_uplift": rec.get("d_risk_uplift"),
            "days_of_cover": rec.get("days_of_cover"),
            "stock_gap": rec.get("stock_gap"),
            "maintenance_gap": rec.get("maintenance_gap"),
            "lead_time_gap": rec.get("lead_time_gap"),
            "gap_type": rec.get("gap_type"),
            "shortage_probability": rec.get("shortage_probability"),
            "suggested_order_qty": rec.get("suggested_order_qty"),
            "estimated_cost": rec.get("estimated_cost"),
            "exposed_assets": rec.get("exposed_assets", {}),
            "reasons": rec.get("reasons", []),
            "mitigation_actions": rec.get("mitigation_actions", []),
            "data_quality_warnings": rec.get("data_quality_warnings", []),
            "repeat_failure_note_count": details.get("repeat_failure_note_count", 0),
            "rag_citations": details.get("rag_citations", []),
        }
    )


def get_budget_plan(budget: float, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run greedy cost-aware procurement allocation within the specified budget."""
    s = _resolve_state(state)
    p = _get_pipeline(s)
    scored_df = p.get("scored_proc_df")
    if not isinstance(scored_df, pd.DataFrame) or scored_df.empty:
        proc_recs = _get_proc_recs(s)
        scored_df = pd.DataFrame(proc_recs)
        if "available_now" not in scored_df.columns and "available_stock" in scored_df.columns:
            scored_df["available_now"] = scored_df["available_stock"]
    plan = plan_procurement_budget(scored_df, budget=float(budget))
    plan["as_of_date"] = s.get("as_of_date", config.AS_OF_DATE)
    return _to_json_safe(plan)


def simulate_scenario(
    parameters: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run a deep-copy what-if scenario simulation without mutating baseline tables."""
    s = _resolve_state(state)
    tables = s.get("tables")
    if not tables:
        return _to_json_safe({"error": "Baseline tables unavailable for simulation."})

    spec: dict[str, Any] = dict(parameters or {})
    spec.update(kwargs)

    # Allow lookup of preset scenario_id from scenarios.json
    scenario_id = spec.get("scenario_id")
    if scenario_id:
        for scn in s.get("scenarios") or []:
            if str(scn.get("id", "")).upper() == str(scenario_id).strip().upper():
                merged = dict(scn)
                merged.update({k: v for k, v in spec.items() if v is not None})
                spec = merged
                break

    sim_out = engine_simulate_scenario(
        baseline_tables=tables,
        scenario_spec=spec,
        as_of_date=s.get("as_of_date", config.AS_OF_DATE),
    )

    # Keep tool output compact while preserving exact deltas and affected items
    target_pid = spec.get("part_id")
    part_comparison = None
    if target_pid:
        pid_u = str(target_pid).upper()
        part_comparison = next(
            (d for d in sim_out.get("part_deltas", []) if str(d.get("part_id", "")).upper() == pid_u),
            None,
        )

    return _to_json_safe(
        {
            "scenario_id": sim_out.get("scenario_id"),
            "description": sim_out.get("description"),
            "as_of_date": sim_out.get("as_of_date"),
            "baseline_mutated": False,
            "before_kpis": (sim_out.get("before") or {}).get("kpis", {}),
            "after_kpis": (sim_out.get("after") or {}).get("kpis", {}),
            "deltas": sim_out.get("deltas", {}),
            "newly_critical_parts": sim_out.get("newly_critical_parts", [])[:10],
            "affected_assets": sim_out.get("affected_assets", [])[:10],
            "part_comparison": part_comparison,
        }
    )


def search_knowledge_base(
    query: str,
    asset_id: int | None = None,
    part_id: str | None = None,
    comp_group: str | None = None,
    top_k: int = 5,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Search technician notes, OEM manuals, and glossary via Hybrid RAG (BM25 + Dense RRF)."""
    s = _resolve_state(state)
    retriever: HybridRetriever | None = s.get("retriever")
    if retriever is None:
        return _to_json_safe({"results": [], "wrapped_context": format_retrieved_context([]), "citations": []})

    aid = int(asset_id) if asset_id is not None else None
    pid = str(part_id).strip().upper() if part_id else None
    hits = retriever.search(
        query=str(query),
        top_k=int(top_k),
        asset_id=aid,
        part_id=pid,
        comp_group=comp_group,
    )
    return _to_json_safe(
        {
            "query": query,
            "result_count": len(hits),
            "wrapped_context": format_retrieved_context(hits),
            "citations": [
                {
                    "citation_id": h["doc_id"],
                    "citation": h["citation"],
                    "source_type": h["source_type"],
                    "title": h["title"],
                    "snippet": h["sanitized_text"],
                    "score": h["score"],
                    "date": (h.get("metadata") or {}).get("date"),
                }
                for h in hits
            ],
        }
    )


def generate_weekly_brief(top_n: int = 8, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Generate the weekly maintenance & procurement brief and purchase-request draft."""
    s = _resolve_state(state)
    p = _get_pipeline(s)
    brief = generate_weekly_brief_data(
        proc_data=_get_proc_recs(s),
        maint_data=_get_maint_recs(s),
        kpis=p.get("kpis", {}),
        as_of_date=s.get("as_of_date", config.AS_OF_DATE),
        provenance_source=(s.get("provenance") or {}).get("source", "azure_pdm"),
        top_n=int(top_n),
    )
    return _to_json_safe(brief)


class PlannerToolkit:
    """Binds planner state to the 11 read-only tools for ReAct agent dispatch."""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state = _resolve_state(state)

    def get_dashboard_summary(self, include_backtest: bool = False) -> dict[str, Any]:
        """Return plant KPIs, supplier/overstock/spike/alias/crew summaries, and optional backtest metrics."""
        return get_dashboard_summary(state=self.state, include_backtest=include_backtest)

    def get_shortages(self, limit: int = 10) -> dict[str, Any]:
        """Return parts with negative lead-time gaps, zero vital stock, or Order now tier."""
        return get_shortages(state=self.state, limit=limit)

    def get_procurement_priorities(
        self,
        tier: str | None = None,
        ved_class: str | None = None,
        fsn_class: str | None = None,
        spike_only: bool = False,
        limit: int = 15,
    ) -> dict[str, Any]:
        """Return ranked spare-parts procurement priorities."""
        return get_procurement_priorities(
            tier=tier,
            ved_class=ved_class,
            fsn_class=fsn_class,
            spike_only=spike_only,
            limit=limit,
            state=self.state,
        )

    def get_maintenance_priorities(self, status: str | None = None, limit: int = 15) -> dict[str, Any]:
        """Return ranked asset maintenance priorities and part/crew availability status."""
        return get_maintenance_priorities(status=status, limit=limit, state=self.state)

    def get_part_details(self, part_id: str) -> dict[str, Any]:
        """Return full forecast, stock timing, exposed assets, and citations for a part_id."""
        return get_part_details(part_id=part_id, state=self.state)

    def get_asset_details(self, asset_id: int) -> dict[str, Any]:
        """Return asset health, inspection target, required part, and notes for an asset_id."""
        return get_asset_details(asset_id=asset_id, state=self.state)

    def explain_recommendation(self, part_id: str) -> dict[str, Any]:
        """Explain why a part received its score, tier, overrides, and order quantity."""
        return explain_recommendation(part_id=part_id, state=self.state)

    def get_budget_plan(self, budget: float) -> dict[str, Any]:
        """Allocate procurement recommendations greedily within a dollar budget."""
        return get_budget_plan(budget=budget, state=self.state)

    def simulate_scenario(
        self,
        scenario_id: str | None = None,
        part_id: str | None = None,
        vendor_id: str | None = None,
        vendor_delay_days: float = 0.0,
        demand_multiplier: float = 1.0,
        expedite: bool = False,
        order_qty_override: int | None = None,
    ) -> dict[str, Any]:
        """Run a deep-copy what-if simulation without altering baseline tables."""
        params = {
            "scenario_id": scenario_id,
            "part_id": part_id,
            "vendor_id": vendor_id,
            "vendor_delay_days": vendor_delay_days,
            "demand_multiplier": demand_multiplier,
            "expedite": expedite,
            "order_qty_override": order_qty_override,
        }
        clean_params = {k: v for k, v in params.items() if v is not None}
        return simulate_scenario(parameters=clean_params, state=self.state)

    def search_knowledge_base(
        self,
        query: str,
        asset_id: int | None = None,
        part_id: str | None = None,
        comp_group: str | None = None,
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Search technician notes, OEM manuals, and glossary with metadata filters."""
        return search_knowledge_base(
            query=query,
            asset_id=asset_id,
            part_id=part_id,
            comp_group=comp_group,
            top_k=top_k,
            state=self.state,
        )

    def generate_weekly_brief(self, top_n: int = 8) -> dict[str, Any]:
        """Generate the weekly maintenance & procurement brief and purchase-request draft."""
        return generate_weekly_brief(top_n=top_n, state=self.state)

    def dispatch(self, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Dispatch a tool call by name with validated arguments."""
        if tool_name not in TOOL_NAMES:
            return {"error": f"Unknown tool: {tool_name}"}
        fn = getattr(self, tool_name)
        kwargs = dict(args or {})
        try:
            return fn(**kwargs)
        except TypeError as exc:
            return {"error": f"Invalid arguments for {tool_name}: {exc}"}

    def as_callables(self) -> list[Any]:
        """Return list of bound tool callables for Gemini automatic/manual function declarations."""
        return [getattr(self, name) for name in TOOL_NAMES]
