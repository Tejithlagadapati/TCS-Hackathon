"""Offline deterministic keyword-intent router and grounded response renderer."""

from __future__ import annotations

import re
from typing import Any

from src.assistant.grounding import verify_grounding
from src.assistant.prompts import OFF_TOPIC_RESPONSE, is_in_domain_scope
from src.assistant.tools import PlannerToolkit

_PART_RE = re.compile(r"\b(PRT-\d+)\b", re.I)
_ASSET_RE = re.compile(r"\b(?:asset|machine|unit)\s*#?\s*(\d+)\b", re.I)
_VENDOR_RE = re.compile(r"\b(VND-\d+)\b", re.I)
_SCN_RE = re.compile(r"\b(SCN-\d+)\b", re.I)
_COMP_RE = re.compile(r"\b(comp[1-4])\b", re.I)
_DELAY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:day|days|d)\b", re.I)
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%", re.I)
_BUDGET_RE = re.compile(r"\$?\s*(\d+(?:,\d{3})*(?:\.\d+)?)", re.I)


def select_offline_intent(
    query: str,
    part_id: str | None = None,
    asset_id: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """Classify user query into one primary tool name and extracted arguments."""
    q = (query or "").strip()
    ql = q.lower()

    part_match = _PART_RE.search(q)
    resolved_part = part_match.group(1).upper() if part_match else (part_id.upper() if part_id else None)

    asset_match = _ASSET_RE.search(q)
    resolved_asset = int(asset_match.group(1)) if asset_match else asset_id

    vendor_match = _VENDOR_RE.search(q)
    resolved_vendor = vendor_match.group(1).upper() if vendor_match else None

    scn_match = _SCN_RE.search(q)
    comp_match = _COMP_RE.search(q)

    # 1. Weekly brief / Purchase request
    if any(kw in ql for kw in ("weekly brief", "brief", "purchase request", "pr draft")):
        return "generate_weekly_brief", {"top_n": 8}

    # 2. Policy backtest comparison (check before generic summary)
    if any(kw in ql for kw in ("backtest", "policy a", "policy b", "policy comparison", "precision@k", "recall@k")):
        return "get_dashboard_summary", {"include_backtest": True}

    # 3. What-if simulation (presets, vendor delays, demand spikes with %, expedite)
    if (
        scn_match
        or any(kw in ql for kw in ("what if", "what-if", "simulate", "simulation", "scenario", "expedite"))
        or ("delay" in ql and ("lead time" in ql or "lead-time" in ql or "vendor" in ql or "days" in ql or resolved_part or resolved_vendor))
    ):
        args: dict[str, Any] = {}
        if scn_match:
            args["scenario_id"] = scn_match.group(1).upper()
        if resolved_part:
            args["part_id"] = resolved_part
        if resolved_vendor:
            args["vendor_id"] = resolved_vendor
        if "expedite" in ql:
            args["expedite"] = True
        if "delay" in ql:
            dm = _DELAY_RE.search(q)
            if dm:
                args["vendor_delay_days"] = float(dm.group(1))
        if any(kw in ql for kw in ("spike", "surge", "increase demand", "demand")):
            pm = _PCT_RE.search(q)
            if pm:
                args["demand_multiplier"] = round(1.0 + float(pm.group(1)) / 100.0, 2)
        return "simulate_scenario", args

    # 4. Budget plan
    if any(kw in ql for kw in ("budget", "spend limit", "afford")):
        nums = _BUDGET_RE.findall(q)
        budget_val = float(nums[0].replace(",", "")) if nums else 5000.0
        return "get_budget_plan", {"budget": budget_val}

    # 5. Explain recommendation for a specific part
    if resolved_part and any(kw in ql for kw in ("why", "explain", "reason", "score", "tier", "override")):
        return "explain_recommendation", {"part_id": resolved_part}

    # 6. Specific part details
    if resolved_part:
        return "get_part_details", {"part_id": resolved_part}

    # 7. Specific asset details
    if resolved_asset is not None:
        return "get_asset_details", {"asset_id": int(resolved_asset)}

    # 8. Knowledge base / manuals / glossary / technician notes / repeat failures
    if any(
        kw in ql
        for kw in (
            "manual", "oem", "note", "notes", "glossary", "meaning", "definition",
            "what is ", "how does ", "croston", "ved", "abc", "fsn", "unknown_risk",
            "as_of_date", "threshold", "mm/s", "bar", "rpm", "vibration", "bearing", "seal",
            "repeat failure", "repeat failures",
        )
    ) and not any(
        kw in ql
        for kw in (
            "shortage", "order now", "priority", "priorities", "blocked",
            "slow-moving", "slow moving", "vital protection",
        )
    ):
        kb_args: dict[str, Any] = {"query": q, "top_k": 5}
        if comp_match:
            kb_args["comp_group"] = comp_match.group(1).lower()
        return "search_knowledge_base", kb_args

    # 9. Shortages
    if any(kw in ql for kw in ("shortage", "shortages", "stockout", "stockouts", "stock out", "out of stock", "zero stock")):
        return "get_shortages", {"limit": 10}

    # 10. Overstock / dead stock / capital tied up
    if any(kw in ql for kw in ("overstock", "dead stock", "dead-stock", "excess stock", "excess inventory", "capital tied", "cash release")):
        return "get_procurement_priorities", {"tier": "Overstock review", "limit": 10}

    # 11. Demand spikes / risk uplift / P50 / P90 / load surge
    if any(kw in ql for kw in ("spike", "spikes", "risk uplift", "load uplift", "p50", "p90", "demand forecast", "load surge", "load factor")):
        return "get_procurement_priorities", {"spike_only": True, "limit": 10}

    # 12. Slow-moving vital protection
    if any(kw in ql for kw in ("slow-moving", "slow moving", "vital protection", "vital spare", "vital spares")):
        return "get_procurement_priorities", {"ved_class": "V", "fsn_class": "S,N", "limit": 10}

    # 13. Maintenance priorities / crew capacity / deteriorating assets
    if any(
        kw in ql
        for kw in (
            "maintenance", "asset", "assets", "machine", "machines", "blocked",
            "constrained", "crew", "defer", "deferred", "deteriorating", "sensor drift",
        )
    ):
        status_filter = None
        if "blocked" in ql:
            status_filter = "Blocked"
        elif "constrained" in ql:
            status_filter = "Constrained"
        elif "defer" in ql:
            status_filter = "Deferred: crew hours"
        elif "ready" in ql:
            status_filter = "Ready"
        return "get_maintenance_priorities", {"status": status_filter, "limit": 10}

    # 14. Procurement priorities
    if any(kw in ql for kw in ("procurement", "reorder", "order now", "order this week", "buy", "purchase")):
        tier_filter = None
        if "order now" in ql:
            tier_filter = "Order now"
        elif "order this week" in ql:
            tier_filter = "Order this week"
        return "get_procurement_priorities", {"tier": tier_filter, "limit": 10}

    # 15. Default dashboard summary (also serves aliases, suppliers, overall KPIs)
    return "get_dashboard_summary", {}


def _extract_citations_from_results(tool_results: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect deduplicated RagCitation-compatible dicts from tool results."""
    seen: set[str] = set()
    citations: list[dict[str, Any]] = []
    for res in tool_results.values():
        if not isinstance(res, dict):
            continue
        for c in res.get("rag_citations") or res.get("citations") or []:
            cid = str(c.get("citation_id") or "")
            if cid and cid not in seen:
                seen.add(cid)
                citations.append(
                    {
                        "citation_id": cid,
                        "source_type": c.get("source_type", "note"),
                        "title": c.get("title", cid),
                        "snippet": c.get("snippet", ""),
                        "score": float(c.get("score", 0.0) or 0.0),
                        "date": c.get("date"),
                    }
                )
    return citations


def render_deterministic_answer(
    primary_tool: str,
    tool_results: dict[str, Any],
    query: str = "",
) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    """Render grounded plain-language answer, structured actions, and optional mini_chart from tool results."""
    res = tool_results.get(primary_tool, {})
    actions: list[dict[str, Any]] = []
    mini_chart: dict[str, Any] | None = None
    ql = (query or "").lower()

    if "error" in res:
        return str(res["error"]), actions, mini_chart

    if primary_tool == "get_shortages":
        items = res.get("items", [])
        if not items:
            return f"As of {res.get('as_of_date')}, no parts have flagged shortages.", actions, mini_chart
        lines = [
            f"As of {res.get('as_of_date')}, {res.get('shortage_count')} parts have flagged shortages or urgent triggers:"
        ]
        for it in items[:5]:
            lines.append(
                f"- {it['part_id']} ({it['part_name']}): tier={it['tier']}, score={it['priority_score']}, "
                f"available={it['available_stock']}, lead_time_gap={it['lead_time_gap']} d, "
                f"suggested_qty={it['suggested_order_qty']}, est_cost=${it['estimated_cost']}"
            )
            actions.append({"type": "open_part", "part_id": it["part_id"], "label": f"Inspect {it['part_id']}"})
        mini_chart = {
            "type": "bar",
            "title": "Top Flagged Shortages (Priority Score)",
            "x_key": "part_id",
            "y_key": "priority_score",
            "data": [{"part_id": it["part_id"], "priority_score": it["priority_score"]} for it in items[:6]],
        }
        return "\n".join(lines), actions, mini_chart

    if primary_tool in ("get_part_details", "explain_recommendation"):
        rec = res.get("recommendation", res)
        pid = res.get("part_id", rec.get("part_id"))
        lines = [
            f"{pid} ({rec.get('part_name')}) as of {res.get('as_of_date')}: tier={rec.get('tier')}, "
            f"priority_score={rec.get('priority_score')}, available_stock={rec.get('available_stock')}, "
            f"reorder_point={rec.get('reorder_point')}, lead_time_gap={rec.get('lead_time_gap')}, "
            f"suggested_order_qty={rec.get('suggested_order_qty')}, estimated_cost=${rec.get('estimated_cost')}."
        ]
        if rec.get("need_to_order") is False and (rec.get("suggested_order_qty") or 0) == 0:
            lines.append("- Sufficient-stock guard active: stock covers lead-time demand, so no purchase is needed.")
        if rec.get("override_rules"):
            lines.append(f"- Active emergency overrides: {', '.join(rec['override_rules'])}.")
        aliases = res.get("aliases") or []
        if aliases:
            lines.append(f"- Merged storeroom aliases: {', '.join(aliases)}.")
        for rsn in (rec.get("reasons") or [])[:3]:
            lines.append(f"- {rsn}")
        cits = res.get("rag_citations") or []
        if cits:
            cit_str = ", ".join(c.get("citation") or f"[{c.get('citation_id')}]" for c in cits[:3])
            lines.append(f"- Supporting references: {cit_str}.")
        lines.append("Note: Priority scores are heuristic indices, not calibrated probabilities.")
        actions.append({"type": "open_part", "part_id": pid, "label": f"Open {pid} Drawer"})
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "get_asset_details":
        aid = res.get("asset_id")
        mrec = res.get("maintenance_recommendation") or {}
        hsum = res.get("health_summary") or {}
        score = mrec.get("maintenance_priority_score")
        fri = hsum.get("failure_risk_index")
        status = mrec.get("availability_status", "Monitor")
        req_part = mrec.get("provisional_required_part")
        lines = [
            f"Asset {aid} as of {res.get('as_of_date')}: failure_risk_index={fri}, "
            f"health_score={hsum.get('health_score')}, status={status}"
            + (f", maintenance_priority_score={score}" if score is not None else "")
            + (f", provisional_part={req_part}" if req_part else "")
            + "."
        ]
        if mrec.get("scheduling_constraint_reason"):
            lines.append(f"- Scheduling status detail: {mrec['scheduling_constraint_reason']}")
        if res.get("repeat_failure_note_count"):
            lines.append(f"- Historical/noted repeat failure events: {res['repeat_failure_note_count']}.")
        cits = res.get("rag_citations") or []
        if cits:
            cit_str = ", ".join(c.get("citation") or f"[{c.get('citation_id')}]" for c in cits[:3])
            lines.append(f"- Technician notes & manuals: {cit_str}.")
        actions.append({"type": "open_asset", "asset_id": aid, "label": f"Asset #{aid}"})
        if req_part:
            actions.append({"type": "open_part", "part_id": req_part, "label": f"Check {req_part}"})
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "get_procurement_priorities":
        items = res.get("items", [])
        dash = tool_results.get("get_dashboard_summary", {})
        is_overstock = any(kw in ql for kw in ("overstock", "dead", "excess", "capital", "cash"))
        is_spike = any(kw in ql for kw in ("spike", "uplift", "p50", "p90", "load"))
        is_slow_vital = any(kw in ql for kw in ("slow-moving", "slow moving", "vital"))

        if is_overstock:
            ovr_sum = dash.get("overstock_dead_stock_summary") or {}
            if not items and ovr_sum.get("items"):
                items = ovr_sum["items"]
            lines = [
                f"Overstock & dead-stock review as of {res.get('as_of_date')}: "
                f"overstock_count={ovr_sum.get('overstock_count', res.get('total_matching'))}, "
                f"dead_stock_count={ovr_sum.get('dead_stock_count', 0)}, "
                f"total_capital_tied_up=${ovr_sum.get('total_capital_tied_up', 0)}."
            ]
            for it in items[:6]:
                lines.append(
                    f"- {it['part_id']} ({it['part_name']}): VED={it.get('ved_class')}, FSN={it.get('fsn_class')}, "
                    f"available={it.get('available_stock')}, excess_qty={it.get('excess_qty')}, "
                    f"capital_tied_up=${it.get('capital_tied_up')}, days_of_cover={it.get('days_of_cover')}"
                )
                actions.append({"type": "open_part", "part_id": it["part_id"], "label": f"Inspect {it['part_id']}"})
            mini_chart = {
                "type": "bar",
                "title": "Overstock Capital Tied Up ($)",
                "x_key": "part_id",
                "y_key": "value",
                "data": [{"part_id": it["part_id"], "value": it.get("capital_tied_up") or 0} for it in items[:6]],
            }
            return "\n".join(lines), actions, mini_chart

        if is_spike:
            spk_sum = dash.get("demand_spike_summary") or {}
            if not items and spk_sum.get("items"):
                items = spk_sum["items"]
            lines = [
                f"Demand spikes & risk/load uplift as of {res.get('as_of_date')} "
                f"(spike_parts_count={spk_sum.get('spike_parts_count', res.get('total_matching'))}):"
            ]
            for it in items[:6]:
                lines.append(
                    f"- {it['part_id']} ({it['part_name']}): d_base={it.get('d_base')}, "
                    f"d_load_uplift={it.get('d_load_uplift')}, d_risk_uplift={it.get('d_risk_uplift')}, "
                    f"d_adj={it.get('forecast_daily_demand')}, p50={it.get('p50_demand')}, p90={it.get('p90_demand')}, "
                    f"spike_flag={it.get('spike_flag')}"
                )
                actions.append({"type": "open_part", "part_id": it["part_id"], "label": f"Inspect {it['part_id']}"})
            mini_chart = {
                "type": "bar",
                "title": "Adjusted Daily Demand (d_adj)",
                "x_key": "part_id",
                "y_key": "value",
                "data": [
                    {"part_id": it["part_id"], "value": it.get("forecast_daily_demand") or 0}
                    for it in items[:6]
                ],
            }
            return "\n".join(lines), actions, mini_chart

        if is_slow_vital:
            slow_items = items or dash.get("slow_moving_vital_parts") or []
            lines = [
                f"Slow-moving vital (VED=V) protection as of {res.get('as_of_date')} "
                f"({len(slow_items)} matching parts):"
            ]
            for it in slow_items[:6]:
                lines.append(
                    f"- {it['part_id']} ({it['part_name']}): VED={it.get('ved_class')}, FSN={it.get('fsn_class')}, "
                    f"tier={it.get('tier')}, available={it.get('available_stock')}, "
                    f"reorder_point={it.get('reorder_point')}, safety_stock={it.get('safety_stock')}, "
                    f"days_of_cover={it.get('days_of_cover')}"
                )
                actions.append({"type": "open_part", "part_id": it["part_id"], "label": f"Inspect {it['part_id']}"})
            return "\n".join(lines), actions, mini_chart

        lines = [f"Showing {res.get('returned_count')} of {res.get('total_matching')} procurement items as of {res.get('as_of_date')}:"]
        for it in items[:5]:
            lines.append(
                f"- {it['part_id']} ({it['part_name']}): tier={it['tier']}, score={it['priority_score']}, "
                f"qty={it['suggested_order_qty']}, cost=${it['estimated_cost']}"
            )
            actions.append({"type": "open_part", "part_id": it["part_id"], "label": f"Inspect {it['part_id']}"})
        mini_chart = {
            "type": "bar",
            "title": "Procurement Priority Scores",
            "x_key": "part_id",
            "y_key": "priority_score",
            "data": [{"part_id": it["part_id"], "priority_score": it["priority_score"]} for it in items[:6]],
        }
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "get_maintenance_priorities":
        items = res.get("items", [])
        crew = res.get("crew_capacity_summary") or {}
        lines = [
            f"Showing {res.get('returned_count')} of {res.get('total_matching')} active maintenance assets as of {res.get('as_of_date')}:"
        ]
        if crew:
            lines.append(
                f"- Crew capacity: scheduled={crew.get('crew_hours_scheduled')} h / limit={crew.get('crew_hours_limit')} h "
                f"(Ready={crew.get('ready_count')}, Constrained={crew.get('constrained_count')}, "
                f"Blocked={crew.get('blocked_count')}, Deferred={crew.get('deferred_count')})."
            )
        for it in items[:5]:
            fri = (it.get("health_indicators") or {}).get("failure_risk_index")
            lines.append(
                f"- Asset {it['asset_id']} ({it['line_id']}, crit={it['criticality']}): "
                f"score={it['maintenance_priority_score']}, risk={fri}, status={it['availability_status']}, "
                f"crew_hours={it.get('estimated_crew_hours')}, part={it.get('provisional_required_part')}"
            )
            if it.get("provisional_required_part"):
                actions.append(
                    {
                        "type": "open_part",
                        "part_id": it["provisional_required_part"],
                        "label": f"Check {it['provisional_required_part']}",
                    }
                )
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "get_budget_plan":
        funded = res.get("funded_items", [])
        deferred = res.get("deferred_items", [])
        lines = [
            f"Budget plan for ${res.get('budget')} (as of {res.get('as_of_date')}): "
            f"allocated_spend=${res.get('allocated_spend')}, remaining=${res.get('remaining_budget')}, "
            f"risk_reduction_pct={res.get('risk_reduction_pct')}%."
        ]
        if funded:
            lines.append("Funded orders:")
            for f in funded[:5]:
                lines.append(f"- {f['part_id']}: qty={f['suggested_order_qty']}, cost=${f['estimated_cost']}")
                actions.append({"type": "open_part", "part_id": f["part_id"], "label": f"Inspect {f['part_id']}"})
        if deferred:
            lines.append("Deferred due to budget limit: " + ", ".join(d["part_id"] for d in deferred[:5]))
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "simulate_scenario":
        d = res.get("deltas", {})
        bk = res.get("before_kpis", {})
        ak = res.get("after_kpis", {})
        lines = [
            f"What-If Scenario ({res.get('scenario_id')} — {res.get('description')}, baseline_mutated={res.get('baseline_mutated')}):",
            f"- Order now count: {bk.get('order_now_count')} -> {ak.get('order_now_count')} (delta {d.get('order_now_count_delta')})",
            f"- Avg shortage probability: {d.get('avg_shortage_prob_before')} -> {d.get('avg_shortage_prob_after')} (delta {d.get('avg_shortage_prob_delta')})",
            f"- Heuristic downtime exposure: ${bk.get('downtime_cost_exposure')} -> ${ak.get('downtime_cost_exposure')} (delta ${d.get('downtime_exposure_delta')})",
        ]
        pcomp = res.get("part_comparison")
        if isinstance(pcomp, dict):
            lines.append(
                f"- Target {pcomp.get('part_id')}: tier {pcomp.get('before_tier')} -> {pcomp.get('after_tier')}, "
                f"shortage_prob {pcomp.get('before_shortage_probability')} -> {pcomp.get('after_shortage_probability')}, "
                f"lead_time_gap {pcomp.get('before_lead_time_gap')} -> {pcomp.get('after_lead_time_gap')} d"
            )
            actions.append({"type": "open_part", "part_id": pcomp["part_id"], "label": f"Inspect {pcomp['part_id']}"})
        newly = res.get("newly_critical_parts") or []
        if newly:
            lines.append("Newly escalated parts: " + ", ".join(p["part_id"] for p in newly[:5]))
        mini_chart = {
            "type": "bar",
            "title": "Before vs After Downtime Exposure ($)",
            "x_key": "stage",
            "y_key": "exposure",
            "data": [
                {"stage": "Before", "exposure": bk.get("downtime_cost_exposure", 0)},
                {"stage": "After", "exposure": ak.get("downtime_cost_exposure", 0)},
            ],
        }
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "search_knowledge_base":
        cits = res.get("citations", [])
        dash = tool_results.get("get_dashboard_summary", {})
        rf_sum = dash.get("repeat_failure_summary") or {}
        if not cits:
            return "No matching technician notes, OEM manuals, or glossary entries found.", actions, mini_chart
        lines = [f"Found {res.get('result_count')} knowledge base references:"]
        if rf_sum and "repeat" in ql:
            top_p = ", ".join(f"{x['part_id']} ({x['repeat_note_count']})" for x in (rf_sum.get("top_parts") or [])[:4])
            lines.append(f"- Repeat-failure notes analyzed: {rf_sum.get('total_notes_analyzed')}; top parts: {top_p}.")
        for c in cits[:4]:
            lines.append(f"- {c['citation']} {c['title']}: {c['snippet']}")
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "generate_weekly_brief":
        return str(res.get("markdown", "")), actions, mini_chart

    # get_dashboard_summary (handles overall KPIs, backtest, aliases, and supplier reliability)
    if res.get("backtest_summary") and any(kw in ql for kw in ("backtest", "policy", "precision", "recall", "auc")):
        bt = res["backtest_summary"]
        rag_ev = bt.get("rag_eval") or {}
        lines = [
            f"Rolling policy & failure-prediction backtest as of {res.get('as_of_date')} "
            f"(cutoffs={', '.join(bt.get('evaluated_cutoffs') or [])}):",
            f"- Policy A (Historical Mean) vs Policy B (Risk-Uplifted + MC ROP): "
            f"stockouts {bt.get('policy_a_total_stockouts')} -> {bt.get('policy_b_total_stockouts')}, "
            f"downtime hours exposure {bt.get('policy_a_total_downtime_hours')} -> {bt.get('policy_b_total_downtime_hours')} h.",
            f"- Asset failure ranking: heuristic Precision@K={bt.get('avg_heuristic_precision_at_k')}, "
            f"Recall@K={bt.get('avg_heuristic_recall_at_k')}, ML Precision@K={bt.get('avg_ml_precision_at_k')}, "
            f"heuristic ROC AUC={bt.get('heuristic_roc_auc')}, ML ROC AUC={bt.get('ml_roc_auc')}.",
        ]
        if rag_ev:
            lines.append(
                f"- RAG golden-set ({rag_ev.get('golden_set_size')} queries): "
                f"Recall@5={rag_ev.get('recall_at_k')}, Groundedness={rag_ev.get('groundedness_rate')}."
            )
        lines.append("Note: Supply and cost layers are synthetic; backtest compares prototype policies, not real procurement savings.")
        return "\n".join(lines), actions, mini_chart

    if any(kw in ql for kw in ("alias", "aliases", "duplicate", "messy", "canonical")):
        am = res.get("alias_merge_summary") or {}
        lines = [
            f"Alias consolidation as of {res.get('as_of_date')}: "
            f"{am.get('total_alias_mappings')} raw storeroom aliases mapped into "
            f"{am.get('canonical_parts_with_aliases')} canonical part IDs:"
        ]
        for m in (am.get("mappings") or [])[:6]:
            lines.append(f"- {m['part_id']} ({m['part_name']}): merged {', '.join(m['aliases'])}")
            actions.append({"type": "open_part", "part_id": m["part_id"], "label": f"Inspect {m['part_id']}"})
        return "\n".join(lines), actions, mini_chart

    if any(kw in ql for kw in ("supplier", "suppliers", "vendor", "vendors", "on-time", "on time", "lead time", "lead-time")):
        vs = res.get("vendor_summary") or []
        lines = [f"Supplier reliability & lead-time summary as of {res.get('as_of_date')}:"]
        for v in vs:
            lines.append(
                f"- {v['vendor_id']} ({v['vendor_name']}): lead_time={v['lead_time_mean_days']} d "
                f"(std {v['lead_time_std_days']} d), on_time_rate={v['on_time_rate']}, "
                f"MOQ={v['min_order_qty']}, critical_parts={v['critical_parts_count']}, overdue_POs={v['overdue_po_count']}"
            )
        return "\n".join(lines), actions, mini_chart

    k = res.get("kpis", {})
    lines = [
        f"Plant summary as of {res.get('as_of_date')} (provenance={res.get('provenance_source')}):",
        f"- Order now: {k.get('order_now_count')}, Order this week: {k.get('order_this_week_count')}, Overstock: {k.get('overstock_count')}",
        f"- Active risk assets: {k.get('assets_at_risk_count')}, Blocked: {k.get('blocked_maintenance_count')}, Constrained: {k.get('constrained_maintenance_count')}",
        f"- Heuristic downtime cost exposure: ${k.get('downtime_cost_exposure')}, Suggested spend: ${k.get('total_suggested_order_spend')}",
    ]
    return "\n".join(lines), actions, mini_chart


def answer_query_offline(
    query: str,
    state: dict[str, Any] | None = None,
    history: list[dict[str, Any]] | None = None,
    part_id: str | None = None,
    asset_id: int | None = None,
) -> dict[str, Any]:
    """Answer a planner query deterministically without any LLM or internet access."""
    if not is_in_domain_scope(query):
        return {
            "answer": OFF_TOPIC_RESPONSE,
            "grounded": True,
            "mode": "scope_guard",
            "agent_steps": 0,
            "citations": [],
            "structured_actions": [],
            "mini_chart": None,
            "tool_results": {},
            "tools_called": [],
            "part_id": part_id,
            "asset_id": asset_id,
        }

    toolkit = PlannerToolkit(state=state)
    primary_tool, args = select_offline_intent(query, part_id=part_id, asset_id=asset_id)
    tool_results: dict[str, Any] = {primary_tool: toolkit.dispatch(primary_tool, args)}
    tools_called = [primary_tool]

    ql = (query or "").lower()
    # Enrich dashboard summary, overstock/spike/slow-vital queries, or repeat-failure KB queries
    if primary_tool == "get_dashboard_summary" and not args.get("include_backtest"):
        tool_results["get_shortages"] = toolkit.dispatch("get_shortages", {"limit": 5})
        tools_called.append("get_shortages")
    elif primary_tool == "get_procurement_priorities" and any(
        kw in ql for kw in ("overstock", "dead", "excess", "capital", "spike", "uplift", "p50", "p90", "slow-moving", "slow moving", "vital")
    ):
        tool_results["get_dashboard_summary"] = toolkit.dispatch("get_dashboard_summary", {})
        tools_called.append("get_dashboard_summary")
    elif primary_tool == "search_knowledge_base" and "repeat" in ql:
        tool_results["get_dashboard_summary"] = toolkit.dispatch("get_dashboard_summary", {})
        tools_called.append("get_dashboard_summary")

    answer, structured_actions, mini_chart = render_deterministic_answer(primary_tool, tool_results, query=query)
    ok, ungrounded = verify_grounding(answer, tool_results)
    if not ok:
        # Strict fallback: strip to guaranteed deterministic summary if template somehow failed
        answer = (
            f"Verified tool output for {primary_tool} (ungrounded tokens filtered: {', '.join(ungrounded)})."
        )
        ok, _ = verify_grounding(answer, tool_results)

    return {
        "answer": answer,
        "grounded": ok,
        "mode": "offline",
        "agent_steps": len(tools_called),
        "citations": _extract_citations_from_results(tool_results),
        "structured_actions": structured_actions,
        "mini_chart": mini_chart,
        "tool_results": tool_results,
        "tools_called": tools_called,
        "part_id": args.get("part_id", part_id),
        "asset_id": args.get("asset_id", asset_id),
    }
