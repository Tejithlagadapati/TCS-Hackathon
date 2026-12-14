"""Deterministic weekly maintenance & procurement brief and purchase-request draft generator."""

from __future__ import annotations

from typing import Any

import pandas as pd

import config


def _to_records(data: pd.DataFrame | list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if data is None:
        return []
    if isinstance(data, pd.DataFrame):
        if data.empty:
            return []
        return data.to_dict(orient="records")
    return [dict(r) for r in data]


def generate_weekly_brief_data(
    proc_data: pd.DataFrame | list[dict[str, Any]],
    maint_data: pd.DataFrame | list[dict[str, Any]],
    kpis: dict[str, Any] | None = None,
    as_of_date: str = config.AS_OF_DATE,
    provenance_source: str = "azure_pdm",
    top_n: int = 8,
) -> dict[str, Any]:
    """Generate a deterministic weekly planning brief and purchase-request draft.

    All numeric fields are copied directly from engine outputs without re-computation.
    """
    proc_rows = _to_records(proc_data)
    maint_rows = _to_records(maint_data)
    kpis = dict(kpis or {})

    order_rows = [
        r
        for r in proc_rows
        if r.get("tier") in ("Order now", "Order this week")
        and (r.get("suggested_order_qty") or 0) > 0
    ]
    order_rows.sort(
        key=lambda r: (-float(r.get("priority_score", 0.0) or 0.0), str(r.get("part_id", "")))
    )
    selected_proc = order_rows[:top_n]

    maint_sorted = sorted(
        maint_rows,
        key=lambda r: (-float(r.get("maintenance_priority_score", 0.0) or 0.0), int(r.get("asset_id", 0))),
    )
    selected_maint = maint_sorted[:top_n]

    purchase_request_rows: list[dict[str, Any]] = []
    total_estimated_spend = 0.0
    for r in selected_proc:
        qty = int(r.get("suggested_order_qty") or 0)
        est_cost = float(r.get("estimated_cost") or 0.0)
        total_estimated_spend += est_cost
        purchase_request_rows.append(
            {
                "part_id": r.get("part_id"),
                "part_name": r.get("part_name"),
                "ved_class": r.get("ved_class"),
                "tier": r.get("tier"),
                "priority_score": round(float(r.get("priority_score") or 0.0), 2),
                "suggested_order_qty": qty,
                "estimated_cost": round(est_cost, 2),
                "available_stock": r.get("available_stock"),
                "lead_time_gap": r.get("lead_time_gap"),
                "override_rules": r.get("override_rules") or [],
                "reasons": r.get("reasons") or [],
            }
        )

    total_estimated_spend = round(total_estimated_spend, 2)

    lines: list[str] = [
        f"# Weekly Maintenance & Spare-Parts Planning Brief (As of {as_of_date})",
        "",
        f"- **Data Provenance:** `{provenance_source}` (supply/cost/manual layers are synthetic; scores are heuristic indices, not calibrated probabilities).",
        f"- **Order Now Count:** {kpis.get('order_now_count', sum(1 for r in proc_rows if r.get('tier') == 'Order now'))}",
        f"- **Order This Week Count:** {kpis.get('order_this_week_count', sum(1 for r in proc_rows if r.get('tier') == 'Order this week'))}",
        f"- **Active Risk Assets:** {kpis.get('active_risk_assets_count', len(maint_rows))}",
        f"- **Blocked / Constrained Assets:** {kpis.get('blocked_assets_count', 0)} blocked / {kpis.get('constrained_assets_count', 0)} constrained",
        f"- **Heuristic Downtime Exposure (if flagged shortfalls materialize):** ${float(kpis.get('total_downtime_exposure', 0.0) or 0.0):,.2f}",
        "",
        "## Draft Purchase Request (PR) — Top Priority Spares",
    ]

    if purchase_request_rows:
        lines.append(
            "| Part ID | Part Name | VED | Tier | Score | Qty | Est. Cost | Lead-Time Gap | Rules |"
        )
        lines.append("|---|---|---|---|---:|---:|---:|---:|---|")
        for pr in purchase_request_rows:
            lt_gap = f"{pr['lead_time_gap']} d" if pr["lead_time_gap"] is not None else "N/A"
            rules = ", ".join(pr["override_rules"]) if pr["override_rules"] else "-"
            lines.append(
                f"| {pr['part_id']} | {pr['part_name']} | {pr['ved_class']} | {pr['tier']} | "
                f"{pr['priority_score']} | {pr['suggested_order_qty']} | ${pr['estimated_cost']:,.2f} | "
                f"{lt_gap} | {rules} |"
            )
        lines.append(f"\n**Draft PR Total Estimated Spend:** ${total_estimated_spend:,.2f}")
    else:
        lines.append("No purchase requests required under current stock and demand thresholds.")

    lines.append("")
    lines.append("## Top Maintenance Priorities")
    if selected_maint:
        lines.append("| Asset | Line | Criticality | Maint Score | Risk Index | Target | Required Part | Status |")
        lines.append("|---:|---|---|---:|---:|---|---|---|")
        for m in selected_maint:
            lines.append(
                f"| {m.get('asset_id')} | {m.get('line_id', '-')} | {m.get('criticality', '-')} | "
                f"{m.get('maintenance_priority_score', 0.0)} | {m.get('failure_risk_index', 0.0)} | "
                f"{m.get('suggested_inspection_target') or 'Unknown'} | "
                f"{m.get('provisional_required_part') or 'Unknown'} | "
                f"{m.get('availability_status', 'Unknown')} |"
            )
    else:
        lines.append("No active maintenance candidates above risk threshold.")

    lines.append("")
    lines.append(
        "> *Disclaimer: All priority scores are heuristic indices and downtime exposure is a "
        "heuristic scenario indicator, not a guaranteed savings figure or calibrated failure probability.*"
    )

    return {
        "as_of_date": as_of_date,
        "markdown": "\n".join(lines),
        "top_procurement_count": len(purchase_request_rows),
        "top_maintenance_count": len(selected_maint),
        "total_estimated_spend": total_estimated_spend,
        "purchase_request_rows": purchase_request_rows,
    }
