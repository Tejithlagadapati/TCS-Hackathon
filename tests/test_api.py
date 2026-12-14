"""Comprehensive API & SQLite persistence tests for FastAPI backend (api/)."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient
import pytest

import config
from api import db
from api.main import app


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide a TestClient with an isolated temporary SQLite override database."""
    temp_db = tmp_path / "test_planner_state.db"
    monkeypatch.setattr(config, "SQLITE_DB_PATH", temp_db)
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", temp_db)
    db.init_db(temp_db)
    with TestClient(app) as client:
        yield client


def test_openapi_and_swagger_docs(api_client: TestClient) -> None:
    docs_res = api_client.get("/docs")
    assert docs_res.status_code == 200
    assert "Swagger UI" in docs_res.text

    redoc_res = api_client.get("/redoc")
    assert redoc_res.status_code == 200

    spec_res = api_client.get("/openapi.json")
    assert spec_res.status_code == 200
    spec = spec_res.json()
    assert spec["info"]["title"] == "AI Spare Parts & Maintenance Planner API"
    tag_names = {t["name"] for t in spec.get("tags", [])}
    assert tag_names == {
        "Health",
        "Dashboard",
        "Parts & Demand",
        "Priorities & Overrides",
        "Assets & Suppliers",
        "Simulation & Backtest",
        "AI Assistant",
    }
    expected_paths = {
        "/api/health",
        "/api/dashboard",
        "/api/parts",
        "/api/parts/{part_id}",
        "/api/demand",
        "/api/priorities",
        "/api/overrides",
        "/api/assets",
        "/api/assets/{asset_id}",
        "/api/inventory-health",
        "/api/suppliers",
        "/api/backtest",
        "/api/scenarios",
        "/api/simulate",
        "/api/chat",
        "/api/brief",
    }
    assert expected_paths.issubset(set(spec["paths"].keys()))
    chat_op = spec["paths"]["/api/chat"]["post"]
    assert "scope_guard" in chat_op.get("description", "")
    assert "offline" in chat_op.get("description", "")
    assert "gemini" in chat_op.get("description", "")
    chat_mode_schema = spec["components"]["schemas"]["ChatResponse"]["properties"]["mode"]
    assert set(chat_mode_schema.get("enum", [])) == {"gemini", "offline", "scope_guard"}


def test_health_and_dashboard(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    health_no_key = api_client.get("/api/health")
    assert health_no_key.status_code == 200
    h_no_key = health_no_key.json()
    assert h_no_key["gemini_configured"] is False
    assert h_no_key["gemini_model"] == ""

    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-key-never-expose")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    health = api_client.get("/api/health")
    assert health.status_code == 200
    h_data = health.json()
    assert h_data["status"] == "ok"
    assert h_data["as_of_date"] == config.AS_OF_DATE
    assert h_data["gemini_configured"] is True
    assert h_data["gemini_model"] == "gemini-3.8-flash"
    assert "test-secret-key-never-expose" not in health.text
    assert h_data["counts"]["assets"] > 0
    assert h_data["counts"]["parts"] > 0

    dash = api_client.get("/api/dashboard")
    assert dash.status_code == 200
    d_data = dash.json()
    assert d_data["as_of_date"] == config.AS_OF_DATE
    assert d_data["kpis"]["total_parts"] == h_data["counts"]["parts"]
    assert len(d_data["heatmap"]) > 0
    assert 0 < len(d_data["top_urgent_actions"]) <= 5
    assert len(d_data["stockout_downtime_trend"]) > 0
    assert all(pt["date"] <= config.AS_OF_DATE for pt in d_data["stockout_downtime_trend"])
    assert "heuristic" in d_data["disclaimer"].lower()


def test_dashboard_cache_invalidated_by_override(api_client: TestClient) -> None:
    """The dashboard is cached in state for speed; a saved override must drop
    that cache so the override_rate KPI stays fresh (regression: a stale cache
    would keep reporting 0.0 after a planner edit)."""
    first = api_client.get("/api/dashboard").json()
    assert first["kpis"]["override_rate"] == 0.0

    prio = api_client.get("/api/priorities").json()
    target_pid = prio["procurement"][0]["part_id"]
    r = api_client.post(
        "/api/overrides",
        json={"part_id": target_pid, "action": "edit", "edited_qty": 3, "reason": "Cache staleness check"},
    )
    assert r.status_code == 200

    second = api_client.get("/api/dashboard").json()
    assert second["kpis"]["override_rate"] == 1.0


def test_parts_list_and_detail(api_client: TestClient) -> None:
    parts_res = api_client.get("/api/parts")
    assert parts_res.status_code == 200
    parts_data = parts_res.json()
    assert parts_data["total"] > 0
    first_pid = parts_data["items"][0]["part_id"]

    detail_res = api_client.get(f"/api/parts/{first_pid}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["part"]["part_id"] == first_pid
    assert len(detail["stock_timeline"]) > 0
    assert len(detail["usage_history"]) > 0
    assert len(detail["rag_citations"]) > 0
    assert detail["alias_provenance"]["canonical_part_id"] == first_pid

    missing_res = api_client.get("/api/parts/PRT-DOES-NOT-EXIST")
    assert missing_res.status_code == 404


def test_priorities_weights_and_sqlite_overrides(api_client: TestClient) -> None:
    prio_res = api_client.get("/api/priorities?budget=5000&crew_hours=24&w_risk=0.5&w_stock=0.2&w_ved=0.2&w_cost=0.1")
    assert prio_res.status_code == 200
    prio = prio_res.json()
    assert prio["budget_limit"] == 5000.0
    assert prio["crew_hours_limit"] == 24.0
    assert abs(sum(prio["weights_used"].values()) - 1.0) < 1e-2
    assert len(prio["procurement"]) > 0
    assert len(prio["maintenance"]) > 0

    target_pid = prio["procurement"][0]["part_id"]
    inv_csv_before = (config.PROCESSED_DATA_DIR / "inventory.csv").read_text(encoding="utf-8")

    # Approve, then edit, then reject another part to verify SQLite persistence + override_rate
    r1 = api_client.post(
        "/api/overrides",
        json={"part_id": target_pid, "action": "approve", "reason": "Confirmed for PO batch"},
    )
    assert r1.status_code == 200
    assert r1.json()["record"]["action"] == "approve"
    assert r1.json()["override_metrics"]["override_rate"] == 0.0

    r2 = api_client.post(
        "/api/overrides",
        json={"part_id": target_pid, "action": "edit", "edited_qty": 18, "note": "Increased buffer"},
    )
    assert r2.status_code == 200
    assert r2.json()["record"]["edited_qty"] == 18
    assert r2.json()["record"]["reason"] == "Increased buffer"
    assert r2.json()["override_metrics"]["edited_count"] == 1
    assert r2.json()["override_metrics"]["override_rate"] == 1.0
    assert r2.json()["override_metrics"]["audit_log_count"] == 2

    # Confirm persisted in subsequent GET /api/priorities
    prio_after = api_client.get("/api/priorities").json()
    matched = next(p for p in prio_after["procurement"] if p["part_id"] == target_pid)
    assert matched["override_state"] is not None
    assert matched["override_state"]["action"] == "edit"
    assert matched["override_state"]["edited_qty"] == 18
    assert len(prio_after["recent_audit_log"]) == 2

    # Processed CSV must never be mutated by overrides
    inv_csv_after = (config.PROCESSED_DATA_DIR / "inventory.csv").read_text(encoding="utf-8")
    assert inv_csv_before == inv_csv_after

    # Validation checks
    bad_edit = api_client.post("/api/overrides", json={"part_id": target_pid, "action": "edit"})
    assert bad_edit.status_code == 422
    bad_part = api_client.post("/api/overrides", json={"part_id": "PRT-NONE", "action": "approve"})
    assert bad_part.status_code == 404


def test_demand_assets_inventory_and_suppliers(api_client: TestClient) -> None:
    demand_res = api_client.get("/api/demand")
    assert demand_res.status_code == 200
    demand = demand_res.json()
    assert len(demand["parts"]) > 0
    assert len(demand["monthly_series"]) > 0
    assert len(demand["demand_by_line"]) > 0

    assets_res = api_client.get("/api/assets?crew_hours=30")
    assert assets_res.status_code == 200
    assets = assets_res.json()
    assert assets["total"] > 0
    aid = assets["items"][0]["asset_id"]

    asset_det = api_client.get(f"/api/assets/{aid}")
    assert asset_det.status_code == 200
    ad = asset_det.json()
    assert ad["asset"]["asset_id"] == aid
    assert len(ad["sensor_trends"]) > 0
    assert all(pt["date"] <= config.AS_OF_DATE for pt in ad["sensor_trends"])
    assert all(n["date"] <= config.AS_OF_DATE for n in ad["recent_notes"])
    assert len(ad["top_factors"]) == 3

    assert api_client.get("/api/assets/999999").status_code == 404

    inv_res = api_client.get("/api/inventory-health")
    assert inv_res.status_code == 200
    inv = inv_res.json()
    assert len(inv["abc_ved_matrix"]) == 9
    assert len(inv["items"]) > 0

    sup_res = api_client.get("/api/suppliers")
    assert sup_res.status_code == 200
    sup = sup_res.json()
    assert sup["total_vendors"] > 0


def test_backtest_and_what_if_isolation(api_client: TestClient) -> None:
    scn_res = api_client.get("/api/scenarios")
    assert scn_res.status_code == 200
    scenarios = scn_res.json()["scenarios"]
    assert len(scenarios) >= 1

    baseline_dash = api_client.get("/api/dashboard").json()["kpis"]

    sim_res = api_client.post(
        "/api/simulate",
        json={
            "scenario_id": scenarios[0]["id"],
            "vendor_delay_days": 10.0,
            "demand_multiplier": 1.25,
            "expedite": False,
        },
    )
    assert sim_res.status_code == 200
    sim = sim_res.json()
    assert sim["baseline_mutated"] is False
    assert "before" in sim and "after" in sim and "deltas" in sim

    # Baseline dashboard must remain completely unchanged
    after_dash = api_client.get("/api/dashboard").json()["kpis"]
    assert after_dash == baseline_dash

    bt_res = api_client.get("/api/backtest")
    assert bt_res.status_code == 200
    bt = bt_res.json()
    assert len(bt["rolling_windows"]) >= 1
    assert bt["rag_eval"]["golden_set_size"] >= 30


def test_chat_offline_grounding_and_brief(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    chat_res = api_client.post(
        "/api/chat",
        json={
            "query": "Why is PRT-101 prioritized and what do notes say?",
            "history": [{"role": "user", "content": "Show current shortages"}],
            "part_id": "PRT-101",
            "asset_id": 3,
        },
    )
    assert chat_res.status_code == 200
    chat = chat_res.json()
    assert chat["grounded"] is True
    assert chat["mode"] == "offline"
    assert len(chat["answer"]) > 10
    assert isinstance(chat["agent_steps"], int)
    assert isinstance(chat["citations"], list)
    assert isinstance(chat["structured_actions"], list)
    assert "mini_chart" in chat
    assert len(chat["tools_called"]) >= 1

    off_topic = api_client.post(
        "/api/chat",
        json={"query": "Tell me a joke about football players"},
    )
    assert off_topic.status_code == 200
    assert off_topic.json()["mode"] == "scope_guard"

    brief_res = api_client.get("/api/brief")
    assert brief_res.status_code == 200
    brief = brief_res.json()
    assert config.AS_OF_DATE in brief["as_of_date"]
    assert "Weekly Maintenance" in brief["markdown"]
