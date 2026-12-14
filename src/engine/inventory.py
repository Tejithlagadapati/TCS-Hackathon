"""Inventory timing, safety stock, Monte Carlo shortage probability, and reorder quantities (METHODOLOGY Sections 5-6)."""

from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
import config
from src.engine.risk import get_provisional_targets


def compute_stockout_day(
    available_now: float,
    d_adj: float | None,
    open_po_qty: float = 0.0,
    po_eta_days: float | None = None,
) -> tuple[float | None, bool]:
    """Compute projected stockout day t_stockout and whether an open PO arrives too late."""
    if d_adj is None or d_adj <= 0.0:
        return None, False

    t_dry = float(available_now) / float(d_adj)
    if open_po_qty > 0.0 and po_eta_days is not None:
        if po_eta_days <= t_dry:
            rem_after_po = float(available_now) - float(d_adj) * float(po_eta_days) + float(open_po_qty)
            t_stockout = float(po_eta_days) + max(0.0, rem_after_po) / float(d_adj)
            return round(t_stockout, 4), False
        return round(t_dry, 4), True
    return round(t_dry, 4), False


def compute_safety_stock(
    d_adj: float | None,
    sigma_d: float | None,
    lead_time_mean: float,
    lead_time_std: float,
    ved_class: str = "E",
) -> float:
    """Compute parametric safety stock incorporating both demand std (sigma_d) and lead-time std (sigma_LT)."""
    if d_adj is None or sigma_d is None:
        return 0.0
    z = float(config.SERVICE_LEVEL_Z.get(ved_class, config.SERVICE_LEVEL_Z["E"]))
    var_lt = max(0.0, float(lead_time_mean) * (float(sigma_d) ** 2) + (float(d_adj) ** 2) * (float(lead_time_std) ** 2))
    return round(float(z * np.sqrt(var_lt)), 4)


def monte_carlo_shortage_prob(
    available_now: float,
    d_adj: float | None,
    sigma_d: float | None,
    lead_time_mean: float,
    lead_time_std: float,
    open_po_qty: float = 0.0,
    po_eta_days: float | None = None,
    n_sim: int = config.MC_SIMULATIONS,
    seed: int = config.RNG_SEED,
) -> float | None:
    """Estimate P(stockout before vendor delivery) via vectorized Monte Carlo over demand and lead-time draws."""
    if d_adj is None or sigma_d is None:
        return None
    if d_adj <= 0.0 and sigma_d <= 0.0:
        return 0.0

    rng = np.random.default_rng(seed)
    lt_draws = np.maximum(1.0, rng.normal(loc=float(lead_time_mean), scale=max(0.0, float(lead_time_std)), size=n_sim))
    demand_mean = float(d_adj) * lt_draws
    demand_std = max(0.0, float(sigma_d)) * np.sqrt(lt_draws)
    demand_draws = np.maximum(0.0, rng.normal(loc=demand_mean, scale=demand_std))

    if open_po_qty > 0.0 and po_eta_days is not None:
        po_arrives = float(po_eta_days) <= lt_draws
        supply = float(available_now) + np.where(po_arrives, float(open_po_qty), 0.0)
    else:
        supply = np.full(n_sim, float(available_now), dtype=float)

    prob = float(np.mean(demand_draws > supply))
    return round(prob, 4)


def compute_inventory_timing(
    parts_df: pd.DataFrame,
    inventory_df: pd.DataFrame,
    vendors_df: pd.DataFrame,
    forecast_df: pd.DataFrame,
    asset_health_df: pd.DataFrame | None = None,
    part_asset_map_df: pd.DataFrame | None = None,
    replacements_df: pd.DataFrame | None = None,
    failures_df: pd.DataFrame | None = None,
    as_of_date: str = config.AS_OF_DATE,
    n_sim: int = config.MC_SIMULATIONS,
    seed: int = config.RNG_SEED,
) -> pd.DataFrame:
    """Compute stock positions, gaps, safety stock, ROP, suggested order quantities, and shortage probabilities."""
    t0 = pd.Timestamp(as_of_date)

    # Select latest inventory snapshot <= as_of_date per part_id
    inv_map: dict[str, pd.Series] = {}
    if inventory_df is not None and not inventory_df.empty:
        inv = inventory_df.copy()
        inv = inv[inv["as_of_date"] <= as_of_date].sort_values(["part_id", "as_of_date"])
        for pid, grp in inv.groupby("part_id"):
            inv_map[str(pid)] = grp.iloc[-1]

    vendor_map: dict[str, pd.Series] = {}
    if vendors_df is not None and not vendors_df.empty:
        for _, v in vendors_df.iterrows():
            vendor_map[str(v["vendor_id"])] = v

    fc_map: dict[str, pd.Series] = {}
    if forecast_df is not None and not forecast_df.empty:
        for _, f in forecast_df.iterrows():
            fc_map[str(f["part_id"])] = f

    # Linked assets per part
    linked_assets_map: dict[str, list[int]] = {}
    if part_asset_map_df is not None and not part_asset_map_df.empty:
        for pid, grp in part_asset_map_df.groupby("part_id"):
            linked_assets_map[str(pid)] = sorted(grp["asset_id"].astype(int).unique().tolist())

    # Health lookup
    health_map: dict[int, pd.Series] = {}
    if asset_health_df is not None and not asset_health_df.empty:
        for _, ah in asset_health_df.iterrows():
            health_map[int(ah["asset_id"])] = ah

    # Provisional inspection targets for repair requirement
    cand_assets_by_part: dict[str, list[int]] = {}
    if asset_health_df is not None and not asset_health_df.empty and part_asset_map_df is not None and not part_asset_map_df.empty:
        at_risk = asset_health_df[asset_health_df["failure_risk_index"] >= config.RISK_ACTIVE]
        if not at_risk.empty:
            has_hist_failures = (failures_df is not None and not failures_df.empty) or (
                replacements_df is not None and not replacements_df.empty
            )
            if has_hist_failures:
                targets_df = get_provisional_targets(
                    assets_df=asset_health_df[["asset_id", "model"]],
                    replacements_df=replacements_df,
                    failures_df=failures_df,
                    part_asset_map_df=part_asset_map_df,
                    parts_df=parts_df,
                    as_of_date=as_of_date,
                )
                merged_cand = at_risk[["asset_id"]].merge(targets_df, on="asset_id", how="left")
                for _, row in merged_cand.iterrows():
                    ppid = row.get("provisional_part_id")
                    if pd.notna(ppid):
                        cand_assets_by_part.setdefault(str(ppid), []).append(int(row["asset_id"]))
            else:
                # Minimal-test fallback when no historical replacement/failure table is supplied
                at_risk_ids = set(at_risk["asset_id"].astype(int))
                for _, pam_row in part_asset_map_df.iterrows():
                    aid = int(pam_row["asset_id"])
                    if aid in at_risk_ids:
                        cand_assets_by_part.setdefault(str(pam_row["part_id"]), []).append(aid)

    rows: list[dict[str, Any]] = []
    for idx_p, part in parts_df.sort_values("part_id").iterrows():
        pid = str(part["part_id"])
        vid = str(part.get("vendor_id", ""))
        ved = str(part.get("ved_class", "E")) if pd.notna(part.get("ved_class")) else "E"
        if ved not in config.SERVICE_LEVEL_Z:
            ved = "E"
        unit_cost = float(part["unit_cost"]) if pd.notna(part.get("unit_cost")) else None
        repair_qty = int(part["repair_qty"]) if pd.notna(part.get("repair_qty")) else 1
        warnings: list[str] = []

        # Vendor parameters
        if vid in vendor_map and pd.notna(vendor_map[vid].get("lead_time_mean_days")):
            v_row = vendor_map[vid]
            L = float(v_row["lead_time_mean_days"])
            sigma_L = float(v_row["lead_time_std_days"]) if pd.notna(v_row.get("lead_time_std_days")) else config.DEFAULT_LEAD_TIME_STD_RATIO * L
            on_time_rate = float(v_row["on_time_rate"]) if pd.notna(v_row.get("on_time_rate")) else config.DEFAULT_ON_TIME_RATE
            moq = int(v_row["min_order_qty"]) if pd.notna(v_row.get("min_order_qty")) else 1
        else:
            L = float(config.DEFAULT_LEAD_TIME_DAYS)
            on_time_rate = float(config.DEFAULT_ON_TIME_RATE)
            sigma_L = float(config.DEFAULT_LEAD_TIME_STD_RATIO * L)
            moq = 1
            warnings.append("lead_time_assumed")

        H = L + float(config.REVIEW_DAYS)

        # Forecast parameters
        fc_row = fc_map.get(pid)
        d_adj = float(fc_row["d_adj"]) if (fc_row is not None and pd.notna(fc_row.get("d_adj"))) else None
        sigma_d = float(fc_row["sigma_d"]) if (fc_row is not None and pd.notna(fc_row.get("sigma_d"))) else None

        linked_aids = linked_assets_map.get(pid, [])
        exposed_assets = len(linked_aids)

        # Inventory snapshot
        inv_row = inv_map.get(pid)
        if inv_row is None:
            warnings.append("missing_inventory_unknown")
            rows.append(
                {
                    "part_id": pid,
                    "vendor_id": vid,
                    "lead_time_mean_days": L,
                    "lead_time_std_days": sigma_L,
                    "on_time_rate": on_time_rate,
                    "min_order_qty": moq,
                    "inventory_missing": True,
                    "on_hand": None,
                    "reserved_qty": None,
                    "available_now": None,
                    "min_stock": None,
                    "max_stock": None,
                    "open_po_qty": 0.0,
                    "po_eta_days": None,
                    "po_overdue": False,
                    "po_late": False,
                    "IP_L": None,
                    "IP_H": None,
                    "days_of_cover": None,
                    "t_stockout": None,
                    "stock_gap": None,
                    "Q_rep": 0,
                    "T_f": None,
                    "driver_asset_id": None,
                    "repair_shortfall": None,
                    "maintenance_gap": None,
                    "lead_time_gap": None,
                    "gap_type": "none",
                    "safety_stock": None,
                    "reorder_point": None,
                    "e1_triggered": False,
                    "need_to_order": False,
                    "suggested_order_qty": None,
                    "estimated_cost": None,
                    "excess_qty": None,
                    "capital_tied_up": None,
                    "shortage_probability": None,
                    "data_quality_warnings": warnings,
                }
            )
            continue

        on_hand = float(inv_row["on_hand"])
        reserved_qty = float(inv_row["reserved_qty"])
        available_now = max(0.0, on_hand - reserved_qty)
        min_stock = float(inv_row["min_stock"]) if pd.notna(inv_row.get("min_stock")) else 0.0
        if pd.notna(inv_row.get("max_stock")):
            eff_max_stock = float(inv_row["max_stock"])
        else:
            eff_max_stock = 2.0 * min_stock
            warnings.append("missing_max_stock_assumed_2x_min")

        open_po_qty = float(inv_row["open_po_qty"]) if pd.notna(inv_row.get("open_po_qty")) else 0.0
        raw_eta = inv_row.get("open_po_eta_date")
        po_eta_days: float | None = None
        po_overdue = False
        if open_po_qty > 0.0:
            if pd.isna(raw_eta) or str(raw_eta).strip() == "":
                warnings.append("unknown_po_eta")
            else:
                eta_dt = pd.Timestamp(raw_eta)
                if eta_dt < t0:
                    po_overdue = True
                    po_eta_days = float(config.OVERDUE_PO_DELAY_DAYS)
                    warnings.append("po_overdue")
                else:
                    po_eta_days = float((eta_dt - t0).days)

        def _ip_at(horizon: float) -> float:
            eligible_po = open_po_qty if (open_po_qty > 0.0 and po_eta_days is not None and po_eta_days <= horizon) else 0.0
            return available_now + eligible_po

        IP_L = _ip_at(L)
        IP_H = _ip_at(H)

        days_of_cover = round(available_now / d_adj, 2) if (d_adj is not None and d_adj > 0.0) else None
        t_stockout, po_late = compute_stockout_day(available_now, d_adj, open_po_qty, po_eta_days)
        if po_late:
            warnings.append("po_late")
        stock_gap = round(t_stockout - L, 2) if t_stockout is not None else None

        # Repair requirement from active candidate assets
        cand_aids = sorted(set(cand_assets_by_part.get(pid, [])))
        Q_rep = len(cand_aids) * repair_qty
        T_f: float | None = None
        driver_asset_id: int | None = None

        if cand_aids:
            # Highest risk asset (tie-break smallest asset_id)
            driver_asset_id = min(
                cand_aids,
                key=lambda a: (-float(health_map[a]["failure_risk_index"]), a),
            )
            dtfs = [
                float(health_map[a]["est_days_to_failure"])
                for a in cand_aids
                if pd.notna(health_map[a].get("est_days_to_failure"))
            ]
            if dtfs:
                T_f = min(dtfs)
        elif linked_aids and health_map:
            avail_linked = [a for a in linked_aids if a in health_map]
            if avail_linked:
                driver_asset_id = min(
                    avail_linked,
                    key=lambda a: (-float(health_map[a]["failure_risk_index"]), a),
                )

        repair_shortfall: float | None = None
        maintenance_gap: float | None = None
        if Q_rep > 0 and T_f is not None:
            po_by_tf = open_po_qty if (open_po_qty > 0.0 and po_eta_days is not None and po_eta_days <= T_f) else 0.0
            a_tf = available_now - (d_adj or 0.0) * T_f + po_by_tf
            repair_shortfall = round(max(0.0, float(Q_rep) - max(0.0, a_tf)), 4)
            if repair_shortfall > 0.0:
                maintenance_gap = round(T_f - L, 2)

        if stock_gap is not None and maintenance_gap is not None:
            lead_time_gap = min(stock_gap, maintenance_gap)
            gap_type = "maintenance_procurement" if maintenance_gap <= stock_gap else "stock_depletion"
        elif maintenance_gap is not None:
            lead_time_gap = maintenance_gap
            gap_type = "maintenance_procurement"
        elif stock_gap is not None:
            lead_time_gap = stock_gap
            gap_type = "stock_depletion"
        else:
            lead_time_gap = None
            gap_type = "none"

        safety_stock = compute_safety_stock(d_adj, sigma_d, L, sigma_L, ved_class=ved)
        min_vital = max(min_stock, float(repair_qty)) if ved == "V" else min_stock
        reorder_point = round(max(min_vital, (d_adj or 0.0) * L + safety_stock), 4)

        po_covers_e1 = (
            open_po_qty >= float(repair_qty)
            and po_eta_days is not None
            and po_eta_days <= float(config.PO_COVER_DAYS)
        )
        e1_triggered = bool(ved == "V" and available_now == 0.0 and exposed_assets >= 1 and not po_covers_e1)

        if d_adj is None:
            need_to_order = bool(
                (ved == "V" and IP_L < min_vital)
                or e1_triggered
                or (repair_shortfall is not None and repair_shortfall > 0.0)
            )
        else:
            need_to_order = bool(
                (IP_L < reorder_point)
                or (repair_shortfall is not None and repair_shortfall > 0.0)
                or (stock_gap is not None and stock_gap < 0.0)
                or e1_triggered
            )

        if not need_to_order:
            suggested_qty: int | None = 0
        else:
            target = max(min_vital, (d_adj or 0.0) * H + safety_stock)
            base_qty = max(0.0, target - IP_H)
            if repair_shortfall is not None and repair_shortfall > 0.0:
                base_qty = max(base_qty, repair_shortfall)
            if e1_triggered and IP_H < float(repair_qty):
                base_qty = max(base_qty, float(repair_qty) - IP_H)

            if base_qty <= 0.0:
                # Late existing PO covers eventual demand; mitigate timing gap rather than duplicate purchase
                suggested_qty = 0
                if lead_time_gap is not None and lead_time_gap < 0.0:
                    warnings.append("late_po_covers_demand_expedite_instead")
            else:
                qty_calc = max(int(np.ceil(base_qty)), moq)
                committed = available_now + open_po_qty
                cap = max(0, int(np.floor(eff_max_stock - committed)))
                is_emergency = (repair_shortfall is not None and repair_shortfall > 0.0) or e1_triggered
                if not is_emergency and qty_calc > cap:
                    if cap >= moq:
                        qty_calc = cap
                        warnings.append("capped_at_max_stock")
                    else:
                        qty_calc = cap
                        warnings.append("moq_exceeds_max_stock_cap_needs_approval")
                elif is_emergency and qty_calc > cap:
                    warnings.append("emergency_repair_exceeds_max_stock_cap")
                suggested_qty = int(qty_calc)

        estimated_cost = (
            round(float(suggested_qty) * unit_cost, 2)
            if (suggested_qty is not None and unit_cost is not None)
            else None
        )

        overstock_threshold = max(eff_max_stock, (d_adj or 0.0) * float(config.OVERSTOCK_COVER_DAYS))
        excess_qty = round(max(0.0, available_now - overstock_threshold), 4)
        capital_tied_up = round(excess_qty * unit_cost, 2) if unit_cost is not None else None

        shortage_prob = monte_carlo_shortage_prob(
            available_now=available_now,
            d_adj=d_adj,
            sigma_d=sigma_d,
            lead_time_mean=L,
            lead_time_std=sigma_L,
            open_po_qty=open_po_qty,
            po_eta_days=po_eta_days,
            n_sim=n_sim,
            seed=seed + idx_p,
        )

        rows.append(
            {
                "part_id": pid,
                "vendor_id": vid,
                "lead_time_mean_days": round(L, 2),
                "lead_time_std_days": round(sigma_L, 2),
                "on_time_rate": round(on_time_rate, 4),
                "min_order_qty": moq,
                "inventory_missing": False,
                "on_hand": on_hand,
                "reserved_qty": reserved_qty,
                "available_now": available_now,
                "min_stock": min_stock,
                "max_stock": eff_max_stock,
                "open_po_qty": open_po_qty,
                "po_eta_days": po_eta_days,
                "po_overdue": po_overdue,
                "po_late": po_late,
                "IP_L": round(IP_L, 4),
                "IP_H": round(IP_H, 4),
                "days_of_cover": days_of_cover,
                "t_stockout": t_stockout,
                "stock_gap": stock_gap,
                "Q_rep": int(Q_rep),
                "T_f": T_f,
                "driver_asset_id": driver_asset_id,
                "repair_shortfall": repair_shortfall,
                "maintenance_gap": maintenance_gap,
                "lead_time_gap": lead_time_gap,
                "gap_type": gap_type,
                "safety_stock": safety_stock,
                "reorder_point": reorder_point,
                "e1_triggered": e1_triggered,
                "need_to_order": need_to_order,
                "suggested_order_qty": suggested_qty,
                "estimated_cost": estimated_cost,
                "excess_qty": excess_qty,
                "capital_tied_up": capital_tied_up,
                "shortage_probability": shortage_prob,
                "data_quality_warnings": warnings,
            }
        )

    return pd.DataFrame(rows).sort_values("part_id").reset_index(drop=True)
