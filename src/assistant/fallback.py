"""Offline deterministic keyword-intent router and grounded response renderer."""

from __future__ import annotations

import re
from typing import Any

from src.assistant.grounding import verify_grounding
from src.assistant.prompts import OFF_TOPIC_RESPONSE, is_in_domain_scope
from src.assistant.tools import PlannerToolkit

_PART_RE = re.compile(r"\b(PRT-\d+)\b", re.I)
_ASSET_RE = re.compile(r"\b(?:asset|machine|unit)\s*#?\s*(\d+)\b", re.I)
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

    scn_match = _SCN_RE.search(q)
    comp_match = _COMP_RE.search(q)

    # 1. Weekly brief / Purchase request
    if any(kw in ql for kw in ("weekly brief", "brief", "purchase request", "pr draft")):
        return "generate_weekly_brief", {"top_n": 8}

    # 2. What-if simulation
    if scn_match or any(
        kw in ql for kw in ("what if", "what-if", "simulate", "simulation", "scenario", "expedite")
    ) or ("delay" in ql and ("lead time" in ql or "vendor" in ql or "days" in ql or resolved_part)):
        args: dict[str, Any] = {}
        if scn_match:
            args["scenario_id"] = scn_match.group(1).upper()
        if resolved_part:
            args["part_id"] = resolved_part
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

    # 3. Budget plan
    if any(kw in ql for kw in ("budget", "spend limit", "afford")):
        nums = _BUDGET_RE.findall(q)
        budget_val = float(nums[0].replace(",", "")) if nums else 5000.0
        return "get_budget_plan", {"budget": budget_val}

    # 4. Explain recommendation for a specific part
    if resolved_part and any(kw in ql for kw in ("why", "explain", "reason", "score", "tier", "override")):
        return "explain_recommendation", {"part_id": resolved_part}

    # 5. Specific part details
    if resolved_part:
        return "get_part_details", {"part_id": resolved_part}

    # 6. Specific asset details
    if resolved_asset is not None:
        return "get_asset_details", {"asset_id": int(resolved_asset)}

    # 7. Knowledge base / manuals / glossary / technician notes
    if any(
        kw in ql
        for kw in (
            "manual", "oem", "note", "notes", "glossary", "meaning", "definition",
            "what is ", "how does ", "croston", "ved", "abc", "fsn", "unknown_risk",
            "as_of_date", "threshold", "mm/s", "bar", "rpm", "vibration", "bearing", "seal",
        )
    ) and not any(kw in ql for kw in ("shortage", "order now", "priority", "priorities", "blocked")):
        kb_args: dict[str, Any] = {"query": q, "top_k": 5}
        if comp_match:
            kb_args["comp_group"] = comp_match.group(1).lower()
        return "search_knowledge_base", kb_args

    # 8. Shortages
    if any(kw in ql for kw in ("shortage", "shortages", "stockout", "stock out", "out of stock", "zero stock")):
        return "get_shortages", {"limit": 10}

    # 9. Maintenance priorities
    if any(kw in ql for kw in ("maintenance", "asset", "assets", "machine", "machines", "blocked", "constrained", "crew")):
        status_filter = None
        if "blocked" in ql:
            status_filter = "Blocked"
        elif "constrained" in ql:
            status_filter = "Constrained"
        elif "ready" in ql:
            status_filter = "Ready"
        return "get_maintenance_priorities", {"status": status_filter, "limit": 10}

    # 10. Procurement priorities
    if any(kw in ql for kw in ("procurement", "reorder", "order now", "order this week", "overstock", "excess", "buy", "purchase")):
        tier_filter = None
        if "order now" in ql:
            tier_filter = "Order now"
        elif "order this week" in ql:
            tier_filter = "Order this week"
        elif "overstock" in ql or "excess" in ql:
            tier_filter = "Overstock review"
        return "get_procurement_priorities", {"tier": tier_filter, "limit": 10}

    # 11. Default dashboard summary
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
) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    """Render grounded plain-language answer, structured actions, and optional mini_chart from tool results."""
    res = tool_results.get(primary_tool, {})
    actions: list[dict[str, Any]] = []
    mini_chart: dict[str, Any] | None = None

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
        if rec.get("override_rules"):
            lines.append(f"Active emergency overrides: {', '.join(rec['override_rules'])}.")
        for rsn in (rec.get("reasons") or [])[:3]:
            lines.append(f"- {rsn}")
        cits = res.get("rag_citations") or []
        if cits:
            cit_str = ", ".join(c.get("citation") or f"[{c.get('citation_id')}]" for c in cits[:3])
            lines.append(f"Supporting references: {cit_str}.")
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
        if res.get("repeat_failure_note_count"):
            lines.append(f"Historical/noted repeat failure events: {res['repeat_failure_note_count']}.")
        cits = res.get("rag_citations") or []
        if cits:
            cit_str = ", ".join(c.get("citation") or f"[{c.get('citation_id')}]" for c in cits[:3])
            lines.append(f"Technician notes & manuals: {cit_str}.")
        if req_part:
            actions.append({"type": "open_part", "part_id": req_part, "label": f"Check {req_part}"})
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "get_procurement_priorities":
        items = res.get("items", [])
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
        lines = [f"Showing {res.get('returned_count')} of {res.get('total_matching')} active maintenance assets as of {res.get('as_of_date')}:"]
        for it in items[:5]:
            fri = (it.get("health_indicators") or {}).get("failure_risk_index")
            lines.append(
                f"- Asset {it['asset_id']} ({it['line_id']}, crit={it['criticality']}): "
                f"score={it['maintenance_priority_score']}, risk={fri}, status={it['availability_status']}, "
                f"part={it.get('provisional_required_part')}"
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
        if not cits:
            return "No matching technician notes, OEM manuals, or glossary entries found.", actions, mini_chart
        lines = [f"Found {res.get('result_count')} knowledge base references:"]
        for c in cits[:4]:
            lines.append(f"- {c['citation']} {c['title']}: {c['snippet']}")
        return "\n".join(lines), actions, mini_chart

    if primary_tool == "generate_weekly_brief":
        return str(res.get("markdown", "")), actions, mini_chart

    # get_dashboard_summary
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
        }

    toolkit = PlannerToolkit(state=state)
    primary_tool, args = select_offline_intent(query, part_id=part_id, asset_id=asset_id)
    tool_results: dict[str, Any] = {primary_tool: toolkit.dispatch(primary_tool, args)}
    tools_called = [primary_tool]

    # Enrich dashboard summary with shortages if needed
    if primary_tool == "get_dashboard_summary":
        tool_results["get_shortages"] = toolkit.dispatch("get_shortages", {"limit": 5})
        tools_called.append("get_shortages")

    answer, structured_actions, mini_chart = render_deterministic_answer(primary_tool, tool_results)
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
    }
