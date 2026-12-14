"""FastAPI backend + Swagger UI (/docs) for the AI Spare Parts & Maintenance Planner."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
import threading
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
import pandas as pd

import config
from api import db, schemas, service
from src.assistant.llm import answer_query

_ENV_PATH = config.ROOT_DIR / ".env"
load_dotenv(dotenv_path=_ENV_PATH)

TAGS_METADATA = [
    {"name": "Health", "description": "Service readiness, AS_OF_DATE cutoff, and data provenance."},
    {"name": "Dashboard", "description": "Plant-wide KPIs, risk heatmap, urgent actions, and alert feed."},
    {"name": "Parts & Demand", "description": "Spare-part catalog, drill-down timeline/citations, and Croston-SBA + risk-uplifted demand."},
    {"name": "Priorities & Overrides", "description": "Weighted procurement/maintenance rankings and SQLite human-in-the-loop overrides."},
    {"name": "Assets & Suppliers", "description": "Asset health telemetry/ML comparison, inventory health, and vendor performance."},
    {"name": "Simulation & Backtest", "description": "Deep-copy What-If Monte Carlo simulations and leakage-free rolling backtest."},
    {
        "name": "AI Assistant",
        "description": (
            "Product-only Maintenance & Stores Planning Copilot. Supports three modes: "
            "`gemini` (live grounded ReAct agent), `offline` (deterministic keyword/tool fallback), "
            "and `scope_guard` (refusal for out-of-scope queries), plus deterministic weekly briefs."
        ),
    },
]

_APP_STATE: dict[str, Any] = {}


def _get_state() -> dict[str, Any]:
    if "planner" not in _APP_STATE:
        _APP_STATE["planner"] = service.initialize_app_state()
    return _APP_STATE["planner"]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_dotenv(dotenv_path=_ENV_PATH)
    state = _get_state()

    def _warm_slow_endpoints() -> None:
        # Warm the fast dashboard first (most-visited page), then the slow
        # backtest (~17s), so both are cached before a user opens them.
        try:
            service.build_dashboard_response(state)
        except Exception as exc:  # pragma: no cover - surfaced on first request
            print(f"[warmup] dashboard cache build failed: {exc}")
        try:
            service.build_backtest_response(state)
        except Exception as exc:  # pragma: no cover - surfaced on first request
            print(f"[warmup] backtest cache build failed: {exc}")

    threading.Thread(target=_warm_slow_endpoints, daemon=True).start()
    yield


app = FastAPI(
    title="AI Spare Parts & Maintenance Planner API",
    description=(
        "Explainable, leakage-free spare parts demand forecasting, asset health prioritization, "
        "Monte Carlo shortage risk, human-in-the-loop overrides, and product-only grounded AI copilot "
        "(modes: `gemini` | `offline` | `scope_guard`)."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_tags=TAGS_METADATA,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Compress JSON table payloads over the wire; added after CORS so gzip wraps it.
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/api/health", response_model=schemas.HealthResponse, tags=["Health"])
def get_health() -> schemas.HealthResponse:
    """Return service status, AS_OF_DATE cutoff, provenance, Gemini model status, and validation warnings."""
    state = _get_state()
    tables = state["tables"]
    prov = state.get("provenance") or {}
    gemini_configured = bool(os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model = (os.getenv("GEMINI_MODEL") or "gemini-3.8-flash").strip() if gemini_configured else ""
    return schemas.HealthResponse(
        status="ok",
        as_of_date=str(state["as_of_date"]),
        provenance_source=str(prov.get("source", "azure_pdm")),
        generated_tables=list(prov.get("generated_tables", [])),
        gemini_configured=gemini_configured,
        gemini_model=gemini_model,
        warnings=list(state.get("validation_warnings", [])),
        counts={
            "assets": int(len(tables["assets"])),
            "parts": int(len(tables["parts"])),
            "vendors": int(len(tables["vendors"])),
            "notes": int(len(tables["notes"])),
            "scenarios": int(len(state.get("scenarios", []))),
        },
    )


@app.get("/api/dashboard", response_model=schemas.DashboardResponse, tags=["Dashboard"])
def get_dashboard() -> schemas.DashboardResponse:
    """Return plant KPIs, line x criticality heatmap, top 5 urgent actions, alerts, and trend."""
    return service.build_dashboard_response(_get_state())


@app.get("/api/parts", response_model=schemas.PartsListResponse, tags=["Parts & Demand"])
def list_parts() -> schemas.PartsListResponse:
    """List all spare parts with inventory, forecast, shortage probability, and priority tier."""
    state = _get_state()
    priorities = service.build_priorities_response(state)
    tables = state["tables"]
    parts_df = tables["parts"].set_index("part_id")
    inv_df = (
        tables["inventory"][tables["inventory"]["as_of_date"] <= state["as_of_date"]]
        .sort_values(["part_id", "as_of_date"])
        .groupby("part_id")
        .last()
    )

    items: list[schemas.PartSummary] = []
    for p in priorities.procurement:
        p_row = parts_df.loc[p.part_id] if p.part_id in parts_df.index else None
        i_row = inv_df.loc[p.part_id] if p.part_id in inv_df.index else None
        items.append(
            schemas.PartSummary(
                part_id=p.part_id,
                part_name=p.part_name,
                component=None if p_row is None or pd.isna(p_row.get("component")) else str(p_row.get("component")),
                machine_model=None if p_row is None or pd.isna(p_row.get("machine_model")) else str(p_row.get("machine_model")),
                vendor_id=p.vendor_id,
                vendor_name=p.vendor_name,
                ved_class=p.ved_class,
                abc_class=p.abc_class,
                fsn_class=p.fsn_class,
                unit_cost=float(p_row["unit_cost"]) if p_row is not None else 0.0,
                on_hand=int(i_row["on_hand"]) if i_row is not None else 0,
                reserved_qty=int(i_row["reserved_qty"]) if i_row is not None else 0,
                available_stock=p.available_stock,
                open_po_qty=p.open_po_qty,
                open_po_eta_date=p.open_po_eta_date,
                forecast_daily_demand=p.forecast_daily_demand,
                days_of_cover=p.days_of_cover,
                shortage_probability=p.shortage_probability,
                tier=p.tier,
                priority_score=p.priority_score,
                traffic_light=p.traffic_light,
                exposed_assets_count=p.exposed_assets_count,
                alias_merged=p.alias_merged,
                aliases=p.aliases,
            )
        )
    return schemas.PartsListResponse(
        as_of_date=str(state["as_of_date"]),
        total=len(items),
        items=items,
    )


@app.get("/api/parts/{part_id}", response_model=schemas.PartDetailResponse, tags=["Parts & Demand"])
def get_part_detail(part_id: str) -> schemas.PartDetailResponse:
    """Return part stock vs. lead-time timeline, linked assets, usage history, RAG citations, substitutes, and aliases."""
    detail = service.build_part_detail(_get_state(), part_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Part '{part_id}' not found")
    return detail


@app.get("/api/demand", response_model=schemas.DemandOutlookResponse, tags=["Parts & Demand"])
def get_demand_outlook() -> schemas.DemandOutlookResponse:
    """Return P50/P90 demand forecasts, risk/load uplift decomposition, spike flags, and WAPE benchmarks."""
    return service.build_demand_response(_get_state())


@app.get("/api/priorities", response_model=schemas.PrioritiesResponse, tags=["Priorities & Overrides"])
def get_priorities(
    budget: float | None = Query(default=None, ge=0.0, description="Optional procurement budget cap."),
    crew_hours: float = Query(default=config.CREW_HOURS_LIMIT, ge=0.0, le=500.0, description="Available maintenance crew hours."),
    w_risk: float = Query(default=0.20, ge=0.0, le=1.0, description="Weight for linked asset failure risk."),
    w_stock: float = Query(default=0.25, ge=0.0, le=1.0, description="Weight for stockout risk."),
    w_ved: float = Query(default=0.40, ge=0.0, le=1.0, description="Weight for VED/asset criticality."),
    w_cost: float = Query(default=0.15, ge=0.0, le=1.0, description="Weight for lead-time / supply exposure."),
) -> schemas.PrioritiesResponse:
    """Return separate procurement & maintenance priority lists, budget/crew constraints, and SQLite override state."""
    return service.build_priorities_response(
        _get_state(),
        budget=budget,
        crew_hours=crew_hours,
        w_risk=w_risk,
        w_stock=w_stock,
        w_ved=w_ved,
        w_cost=w_cost,
    )


@app.post("/api/overrides", response_model=schemas.OverrideResponse, tags=["Priorities & Overrides"])
def post_override(payload: schemas.OverrideRequest) -> schemas.OverrideResponse:
    """Persist a human-in-the-loop planner override (approve/reject/edit) into SQLite without modifying CSVs."""
    state = _get_state()
    valid_parts = set(state["tables"]["parts"]["part_id"].astype(str))
    if payload.part_id not in valid_parts:
        raise HTTPException(status_code=404, detail=f"Part '{payload.part_id}' not found")
    if payload.action == "edit" and payload.edited_qty is None:
        raise HTTPException(status_code=422, detail="edited_qty is required when action is 'edit'")

    record_dict = db.save_override(
        part_id=payload.part_id,
        action=payload.action,
        edited_qty=payload.edited_qty,
        reason=payload.reason,
        planner_name=payload.planner_name,
        reason_code=payload.reason_code,
    )
    # The dashboard shows override state + the override_rate KPI, so drop its cache.
    state.pop("dashboard_cache", None)
    recs = state["pipeline"]["procurement_recommendations"]
    actionable_cnt = sum(1 for r in recs if r.get("tier") in ("Order now", "Order this week"))
    metrics = db.get_override_metrics(total_actionable=actionable_cnt)

    return schemas.OverrideResponse(
        record=schemas.OverrideRecord(**record_dict),
        override_metrics=schemas.OverrideMetrics(**metrics),
        message=f"Saved {payload.action} decision for {payload.part_id} in SQLite planner state.",
    )


@app.get("/api/assets", response_model=schemas.AssetsListResponse, tags=["Assets & Suppliers"])
def list_assets(
    crew_hours: float = Query(default=config.CREW_HOURS_LIMIT, ge=0.0, le=500.0, description="Crew hours capacity."),
) -> schemas.AssetsListResponse:
    """List all assets ranked by heuristic maintenance priority with crew-hour scheduling status."""
    priorities = service.build_priorities_response(_get_state(), crew_hours=crew_hours)
    return schemas.AssetsListResponse(
        as_of_date=priorities.as_of_date,
        crew_hours_limit=priorities.crew_hours_limit,
        crew_hours_used=priorities.crew_hours_used,
        total=len(priorities.maintenance),
        items=priorities.maintenance,
    )


@app.get("/api/assets/{asset_id}", response_model=schemas.AssetDetailResponse, tags=["Assets & Suppliers"])
def get_asset_detail(asset_id: int) -> schemas.AssetDetailResponse:
    """Return sensor trends, 7-day error counts, top factors, ML vs heuristic comparison, and required parts."""
    detail = service.build_asset_detail(_get_state(), asset_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Asset '{asset_id}' not found")
    return detail


@app.get("/api/inventory-health", response_model=schemas.InventoryHealthResponse, tags=["Assets & Suppliers"])
def get_inventory_health() -> schemas.InventoryHealthResponse:
    """Return overstock, dead-stock, capital tied up, and ABC x VED matrix."""
    return service.build_inventory_health_response(_get_state())


@app.get("/api/suppliers", response_model=schemas.SuppliersResponse, tags=["Assets & Suppliers"])
def get_suppliers() -> schemas.SuppliersResponse:
    """Return vendor lead-time variability, on-time delivery rate, and exposed parts/assets."""
    return service.build_suppliers_response(_get_state())


@app.get("/api/backtest", response_model=schemas.BacktestResponse, tags=["Simulation & Backtest"])
def get_backtest() -> schemas.BacktestResponse:
    """Return leakage-free rolling backtest metrics, ML baseline comparison, and RAG golden-set eval."""
    return service.build_backtest_response(_get_state())


@app.get("/api/scenarios", response_model=schemas.ScenariosListResponse, tags=["Simulation & Backtest"])
def get_scenarios() -> schemas.ScenariosListResponse:
    """List preset What-If scenarios from scenarios.json."""
    state = _get_state()
    presets = [schemas.ScenarioPreset(**s) for s in state.get("scenarios", [])]
    return schemas.ScenariosListResponse(scenarios=presets)


@app.post("/api/simulate", response_model=schemas.SimulateResponse, tags=["Simulation & Backtest"])
def post_simulate(payload: schemas.SimulateRequest) -> schemas.SimulateResponse:
    """Run an isolated deep-copy What-If simulation without mutating baseline tables."""
    return service.run_what_if_simulation(_get_state(), payload)


@app.post(
    "/api/chat",
    response_model=schemas.ChatResponse,
    tags=["AI Assistant"],
    summary="Query the product-only Planning Copilot",
    description=(
        "Read-only, product-only Maintenance & Stores Planning Copilot. Accepts `query`, `history`, "
        "`part_id`, and `asset_id` and returns `answer`, `grounded`, `mode` (`gemini` | `offline` | "
        "`scope_guard`), `agent_steps`, `citations`, `structured_actions`, `mini_chart`, and `tools_called`.\n\n"
        "- **gemini**: Live bounded ReAct agent backed by Python planner tools and numeric grounding verification.\n"
        "- **offline**: Deterministic keyword-intent + tool fallback when `GEMINI_API_KEY` is unset or Gemini fails.\n"
        "- **scope_guard**: Refuses off-topic / non-product questions (recipes, trivia, general coding, etc.) "
        "and redirects to spare parts, asset health, suppliers, what-if delays, or backtests."
    ),
)
def post_chat(payload: schemas.ChatRequest) -> schemas.ChatResponse:
    """Query the product-only Maintenance & Stores Planning Copilot (gemini | offline | scope_guard)."""
    state = _get_state()
    resp = answer_query(
        query=payload.query,
        state=state,
        history=[m.model_dump() for m in payload.history],
        part_id=payload.part_id,
        asset_id=payload.asset_id,
    )
    citations = [
        schemas.RagCitation(
            citation_id=str(c.get("citation_id", "DOC")),
            source_type=str(c.get("source_type", "note")),  # type: ignore[arg-type]
            title=str(c.get("title", "")),
            snippet=str(c.get("snippet", "")),
            score=float(c.get("score", 0.0) or 0.0),
            date=c.get("date"),
        )
        for c in resp.citations
    ]
    mode = str(resp.mode) if resp.mode in ("gemini", "offline", "scope_guard") else "offline"
    return schemas.ChatResponse(
        answer=resp.answer,
        grounded=bool(resp.grounded),
        mode=mode,  # type: ignore[arg-type]
        agent_steps=int(resp.agent_steps),
        citations=citations,
        structured_actions=list(resp.structured_actions),
        mini_chart=resp.mini_chart,
        tools_called=list(resp.tools_called),
    )


@app.get("/api/brief", response_model=schemas.BriefResponse, tags=["AI Assistant"])
def get_brief() -> schemas.BriefResponse:
    """Generate a deterministic weekly maintenance & spare-parts brief + draft purchase request."""
    return service.build_brief_response(_get_state())


# Serve built React SPA when packaged (e.g. inside Docker) without shadowing /api or /docs
_DIST_DIR = config.ROOT_DIR / "frontend" / "dist"
if _DIST_DIR.exists() and (_DIST_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(_DIST_DIR), html=True), name="spa")
