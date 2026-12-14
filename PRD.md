# AI-Based Spare Parts Demand & Maintenance Prioritization Planner — Verification & Release

- [x] Task 1: Verify backend engine, Vector RAG assistant, and FastAPI Swagger endpoints -> verify: `python -m pytest -v --ignore=tests/e2e`
- [x] Task 2: Verify frontend TypeScript build, ESLint, Hallmark sloplint, and Playwright E2E UI tests (1280x800 & 390x844) -> verify: `npm --prefix frontend run build; npm --prefix frontend run lint; node C:\Users\anjan\.gemini\config\skills\hallmark\scripts\sloplint.mjs frontend/src --scope app --genre modern-minimal; python -m pytest tests/e2e/test_ui.py -v`
- [x] Task 3: Add runtime DB/cache ignores (.gitignore), verify no secrets staged, commit all project deliverables, and push to origin/main -> verify: `git push origin main; git log -1 --oneline`
