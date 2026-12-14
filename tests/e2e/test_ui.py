"""End-to-end Playwright verification for FastAPI Swagger UI and all 8 React views."""

from __future__ import annotations

import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from playwright.sync_api import Page, expect, sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[2]
API_PORT = 8000
UI_PORT = 5173
API_BASE = f"http://127.0.0.1:{API_PORT}"
UI_BASE = f"http://127.0.0.1:{UI_PORT}"

_DEFAULT_SHOT_DIR = Path(
    r"C:\Users\anjan\.gemini\antigravity\brain\5f0e36c9-d956-4caa-94b4-46bfff20704d"
)

NAV_VIEWS = [
    # (desktop flyout group, nav button label, expected h1 heading)
    ("Daily work", "Today at a glance", "Command Center"),
    ("Daily work", "Parts to buy", "Reorder Planner"),
    ("Daily work", "Machines to fix", "Asset Priority"),
    ("Plan ahead", "Future needs", "Demand Outlook"),
    ("Plan ahead", "What if...?", "What-If Simulator"),
    ("Plan ahead", "Did the plan work?", "Did the plan work?"),
    ("Stock and suppliers", "Stock health", "Inventory Health"),
    ("Stock and suppliers", "Suppliers", "Supplier Performance"),
]


def _open_view(page: Page, group_label: str, nav_label: str) -> None:
    """Navigate via the cursor.com-style navbar: open the flyout group, click the view."""
    nav = page.locator('nav[aria-label="Workspace navigation"]:visible')
    nav.get_by_role("button", name=group_label, exact=True).click()
    nav.locator(".nav-flyout--open").get_by_role("button", name=nav_label, exact=True).click()


def _get_screenshot_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    env_dir = os.environ.get("E2E_SCREENSHOT_DIR")
    if env_dir:
        out = Path(env_dir)
        out.mkdir(parents=True, exist_ok=True)
        return out
    if _DEFAULT_SHOT_DIR.parent.exists():
        _DEFAULT_SHOT_DIR.mkdir(parents=True, exist_ok=True)
        return _DEFAULT_SHOT_DIR
    return tmp_path_factory.mktemp("e2e_screenshots")


def _wait_for_http(url: str, timeout_s: float = 45.0) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status < 500:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {url}: {last_err}")


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _terminate_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform.startswith("win"):
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def e2e_servers(tmp_path_factory: pytest.TempPathFactory):
    """Start uvicorn API and Vite frontend servers (or reuse live healthy ones) and preserve planner_state.db."""
    db_path = ROOT_DIR / "data" / "planner_state.db"
    db_backup = db_path.read_bytes() if db_path.exists() else None

    api_up = _port_open(API_PORT)
    ui_up = _port_open(UI_PORT)
    if api_up and ui_up:
        _wait_for_http(f"{API_BASE}/api/health", timeout_s=15.0)
        _wait_for_http(UI_BASE, timeout_s=15.0)
        shot_dir = _get_screenshot_dir(tmp_path_factory)
        try:
            yield {"api_base": API_BASE, "ui_base": UI_BASE, "shot_dir": shot_dir}
        finally:
            if db_backup is not None:
                db_path.write_bytes(db_backup)
            elif db_path.exists():
                db_path.unlink()
        return

    if api_up or ui_up:
        pytest.fail(
            f"Only one of ports {API_PORT} or {UI_PORT} is in use; stop existing servers before E2E."
        )

    log_dir = tmp_path_factory.mktemp("e2e_logs")
    api_log = (log_dir / "uvicorn.log").open("w", encoding="utf-8")
    ui_log = (log_dir / "vite.log").open("w", encoding="utf-8")

    api_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", str(API_PORT)],
        cwd=str(ROOT_DIR),
        stdout=api_log,
        stderr=subprocess.STDOUT,
    )
    ui_cmd = (
        f"npm --prefix frontend run dev -- --host 127.0.0.1 --port {UI_PORT}"
        if sys.platform.startswith("win")
        else ["npm", "--prefix", "frontend", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(UI_PORT)]
    )
    ui_proc = subprocess.Popen(
        ui_cmd,
        cwd=str(ROOT_DIR),
        shell=sys.platform.startswith("win"),
        stdout=ui_log,
        stderr=subprocess.STDOUT,
    )

    try:
        _wait_for_http(f"{API_BASE}/api/health", timeout_s=45.0)
        _wait_for_http(UI_BASE, timeout_s=45.0)
        shot_dir = _get_screenshot_dir(tmp_path_factory)
        yield {"api_base": API_BASE, "ui_base": UI_BASE, "shot_dir": shot_dir}
    finally:
        _terminate_tree(ui_proc)
        _terminate_tree(api_proc)
        ui_log.close()
        api_log.close()
        if db_backup is not None:
            db_path.write_bytes(db_backup)
        elif db_path.exists():
            db_path.unlink()


def _attach_error_listeners(page: Page) -> tuple[list[str], list[str], list[str]]:
    console_errors: list[str] = []
    page_errors: list[str] = []
    bad_responses: list[str] = []

    def on_console(msg) -> None:
        if msg.type == "error":
            console_errors.append(msg.text)

    def on_pageerror(exc) -> None:
        page_errors.append(str(exc))

    def on_response(resp) -> None:
        if "/api/" in resp.url and resp.status >= 400:
            bad_responses.append(f"{resp.status} {resp.url}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)
    return console_errors, page_errors, bad_responses


def _assert_no_horizontal_overflow(page: Page, label: str) -> None:
    dims = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
    )
    assert dims["scrollWidth"] <= dims["innerWidth"], (
        f"Horizontal overflow on {label}: scrollWidth={dims['scrollWidth']} > innerWidth={dims['innerWidth']}"
    )


def test_swagger_docs_returns_200(e2e_servers: dict) -> None:
    with urllib.request.urlopen(f"{e2e_servers['api_base']}/docs", timeout=10.0) as resp:
        assert resp.status == 200
        body = resp.read().decode("utf-8", errors="ignore")
        assert "Swagger UI" in body


def test_all_8_views_desktop_and_mobile(e2e_servers: dict) -> None:
    ui_base = e2e_servers["ui_base"]
    shot_dir: Path = e2e_servers["shot_dir"]

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # Desktop 1280x800 across all 8 views
            ctx_desktop = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx_desktop.new_page()
            console_errs, page_errs, bad_resps = _attach_error_listeners(page)

            page.goto(ui_base, wait_until="domcontentloaded")
            page.locator("h1", has_text="Command Center").wait_for(timeout=60000)

            for group_label, nav_label, heading in NAV_VIEWS:
                _open_view(page, group_label, nav_label)
                page.locator("h1", has_text=heading).wait_for(timeout=60000)
                page.locator('section[aria-label="Recommended next action"]').wait_for(timeout=30000)
                if nav_label == "What-If Simulator":
                    page.get_by_text("Before vs. after impact:", exact=False).wait_for(timeout=30000)
                page.wait_for_timeout(150)
                _assert_no_horizontal_overflow(page, f"desktop:{heading}")
                if nav_label == "Command Center":
                    page.screenshot(path=str(shot_dir / "command_center_desktop.png"))

            assert console_errs == [], f"Desktop console errors: {console_errs}"
            assert page_errs == [], f"Desktop page errors: {page_errs}"
            assert bad_resps == [], f"Desktop API >=400 responses: {bad_resps}"
            ctx_desktop.close()

            # Mobile 390x844 across all 8 views
            ctx_mobile = browser.new_context(viewport={"width": 390, "height": 844})
            m_page = ctx_mobile.new_page()
            m_console, m_page_errs, m_bad = _attach_error_listeners(m_page)

            m_page.goto(ui_base, wait_until="domcontentloaded")
            m_page.locator("h1", has_text="Command Center").wait_for(timeout=60000)
            _assert_no_horizontal_overflow(m_page, "mobile:Command Center")
            m_page.screenshot(path=str(shot_dir / "command_center_mobile.png"))

            for _group_label, nav_label, heading in NAV_VIEWS:
                m_page.get_by_role("button", name="Open navigation").click()
                nav_btn = m_page.locator('nav[aria-label="Workspace navigation"]:visible').get_by_role(
                    "button", name=nav_label, exact=True
                )
                nav_btn.click()
                m_page.locator("h1", has_text=heading).wait_for(timeout=60000)
                m_page.locator('section[aria-label="Recommended next action"]').wait_for(timeout=30000)
                if nav_label == "What-If Simulator":
                    m_page.get_by_text("Before vs. after impact:", exact=False).wait_for(timeout=30000)
                m_page.wait_for_timeout(150)
                _assert_no_horizontal_overflow(m_page, f"mobile:{heading}")

            assert m_console == [], f"Mobile console errors: {m_console}"
            assert m_page_errs == [], f"Mobile page errors: {m_page_errs}"
            assert m_bad == [], f"Mobile API >=400 responses: {m_bad}"
            ctx_mobile.close()
        finally:
            browser.close()


def test_drawer_override_whatif_and_assistant(e2e_servers: dict) -> None:
    ui_base = e2e_servers["ui_base"]
    shot_dir: Path = e2e_servers["shot_dir"]

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            console_errs, page_errs, bad_resps = _attach_error_listeners(page)

            # 1. Reorder Planner + Part Detail Drawer with citations
            page.goto(f"{ui_base}/reorder", wait_until="domcontentloaded")
            page.locator("h1", has_text="Reorder Planner").wait_for(timeout=60000)
            part_btn = page.locator("table.planner-table tbody tr button.metric-link", has_text="PRT-101").first
            part_btn.wait_for(timeout=30000)
            part_btn.click()

            drawer = page.locator('[role="dialog"][aria-label*="Part details for PRT-101"]')
            drawer.wait_for(timeout=30000)
            drawer.get_by_text("Field notes and OEM manual citations").wait_for(timeout=30000)
            drawer_text = drawer.inner_text()
            assert ("[NOTE-" in drawer_text) or ("[OEM-MAN-" in drawer_text), (
                f"Expected RAG citation in drawer, got: {drawer_text[:400]}"
            )
            page.screenshot(path=str(shot_dir / "part_detail_drawer.png"))
            drawer.get_by_role("button", name="Close part detail drawer").click()
            drawer.wait_for(state="hidden", timeout=5000)

            # 2. Reorder override persistence across reload
            prt_row = page.locator("table.planner-table tbody tr", has_text="PRT-101").first
            prt_row.get_by_role("button", name="Approve", exact=True).click()
            expect(page.locator('[role="status"]')).to_contain_text("PRT-101", timeout=15000)
            expect(prt_row).to_contain_text("Saved: approve", timeout=15000)
            page.screenshot(path=str(shot_dir / "reorder_planner_override.png"))

            page.reload(wait_until="domcontentloaded")
            page.locator("h1", has_text="Reorder Planner").wait_for(timeout=20000)
            prt_row_after = page.locator("table.planner-table tbody tr", has_text="PRT-101").first
            expect(prt_row_after).to_contain_text("Saved: approve", timeout=10000)

            # 3. What-If Simulator before/after deltas + baseline isolation
            _open_view(page, "Planning", "What-If Simulator")
            page.locator("h1", has_text="What-If Simulator").wait_for(timeout=15000)
            page.get_by_role("button", name="SCN-01", exact=False).click()
            page.get_by_text("Before vs. after impact:", exact=False).wait_for(timeout=30000)
            page.get_by_text("Baseline untouched (deep-copy isolated)").wait_for(timeout=10000)
            page.get_by_text("Order now SKUs").wait_for(timeout=10000)
            page.screenshot(path=str(shot_dir / "what_if_simulator.png"))

            # 4. AI Assistant grounded product response + tools_called trace + Scope Guard
            assistant_aside = page.locator("aside").filter(has_text="Help assistant")
            assistant_aside.get_by_role("button", name="Parts about to run out", exact=True).click()
            assistant_aside.get_by_text("Tools", exact=True).wait_for(timeout=30000)
            expect(assistant_aside).to_contain_text(
                re.compile(r"Live model|Offline answers"), timeout=15000
            )
            expect(assistant_aside).to_contain_text("Grounded", timeout=10000)
            expect(assistant_aside).to_contain_text(
                re.compile(r"get_shortages|get_procurement_priorities|get_dashboard_summary"),
                timeout=10000,
            )
            page.screenshot(path=str(shot_dir / "ai_assistant_grounded.png"))

            # Off-topic query triggers Scope Guard with 0 steps and product-only message
            assistant_aside.locator("#copilot-query").fill("Write a Python quicksort")
            assistant_aside.get_by_role("button", name="Send query to copilot", exact=True).click()
            assistant_aside.get_by_text("Out of scope", exact=True).first.wait_for(timeout=20000)
            expect(assistant_aside).to_contain_text(
                "AI Spare Parts Demand & Maintenance Prioritization Planner",
                timeout=10000,
            )
            expect(assistant_aside).to_contain_text("0 steps", timeout=10000)
            page.screenshot(path=str(shot_dir / "ai_assistant_scope_guard.png"))

            assert console_errs == [], f"Console errors: {console_errs}"
            assert page_errs == [], f"Page errors: {page_errs}"
            assert bad_resps == [], f"API >=400 responses: {bad_resps}"
            ctx.close()
        finally:
            browser.close()
