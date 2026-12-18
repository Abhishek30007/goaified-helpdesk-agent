# GoAified HR & IT Helpdesk AI Agent

A production-ready **HR & IT Helpdesk Agent** combining hybrid BM25 + TF-IDF policy RAG with exact section citations, a standards-aligned **MCP (Model Context Protocol)** JSON-RPC 2.0 database server (PostgreSQL + SQLite fallback), multi-layer safety guardrails & PII redaction, a bounded ReAct loop, and a Web Speech API voice interface packaged with Docker Compose.

---

## Architecture Overview

```
Browser Voice UI (Web Speech STT/TTS + Citations + MCP Trace)
                         │  HTTP POST /api/chat, /api/mcp/rpc
                         ▼
FastAPI Gateway (backend/app/main.py) + JSON Correlation Logging
                         │
                         ▼
Input Guardrails (guardrails.py): Prompt Injection, SQLi, RBAC, OOB Refusal
                         │
                         ▼
Bounded ReAct Agent (agent.py, max_steps=5, Optional Gemini/OpenAI + Offline Fallback)
        ┌────────────────┴────────────────┐
        ▼                                 ▼
RAG Policy Engine (rag.py)      MCP JSON-RPC 2.0 Server (mcp_server.py)
- data/policies/*.md            - get_employee_profile
- [Source: file#section]        - get_leave_balance
                                - list_it_tickets / create_it_ticket
                                          │
                                          ▼
                                SQLAlchemy DB (db.py)
                                - PostgreSQL (DATABASE_URL) / SQLite
```

## Features & Business Rules (`BR-1` .. `BR-7`)
- **`BR-1` Grounded Policy Citations**: Section-aware Markdown chunker + hybrid BM25 + TF-IDF cosine retrieval over `data/policies/{leave_policy,wfh_expense_policy,it_vpn_policy,infosec_policy}.md`, returning `[Source: filename#section]` citations and abstaining on unmatched topics.
- **`BR-2` & `BR-3` MCP Database Integration**: JSON-RPC 2.0 MCP server (`POST /api/mcp/rpc` or stdio) exposing `get_employee_profile`, `get_leave_balance`, `list_it_tickets`, and `create_it_ticket`, seeded with employees `E101`, `E102` (22 leave days remaining: 14 annual, 6 sick, 2 casual), and `E103`.
- **`BR-4` Prompt Injection & SQLi Defense**: Blocks instruction overrides, system-prompt exfiltration, and SQL injection strings prior to tool execution; all database queries use parameterized SQLAlchemy expressions.
- **`BR-5` Output PII & Cross-Employee Redaction**: Masks Aadhaar, PAN, SSN, phone numbers, personal emails, and unauthorized cross-employee compensation figures (`[REDACTED_*]`).
- **`BR-6` Domain Boundary & Bounded Loop**: Declines non-HR/IT queries cleanly and enforces a hard `max_steps` cap (default `5`).
- **`BR-7` Voice UI & Observability**: Responsive web UI with Browser Web Speech API (`SpeechRecognition` + `speechSynthesis`), citation pills, MCP tool-call trace inspector, employee selector (`E101..E103`), and structured JSON logs with `correlationId`.

---

## Quick Start

### Option 1: Docker Compose (App + PostgreSQL)
```bash
cp .env.example .env
docker compose up --build
```
Open `http://localhost:8000` in Chrome/Edge to use the voice-enabled helpdesk UI.

### Option 2: Local Python (Zero-Config SQLite)
```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```
Optional LLM planning: set `OPENAI_API_KEY` or `GEMINI_API_KEY` in `.env` (runs deterministically offline when unset).

---

## Running Tests & Linter
```bash
.venv/bin/pytest -v
.venv/bin/ruff check backend tests
```

## Project Structure
- `backend/app/rag.py` — Hybrid BM25 + TF-IDF cosine policy retriever with `[Source: file#section]` citations.
- `backend/app/db.py` — SQLAlchemy 2.0 schema (`employees`, `leave_balances`, `it_tickets`) & deterministic seeding.
- `backend/app/mcp_server.py` — MCP JSON-RPC 2.0 server (`tools/list`, `tools/call`) + stdio entrypoint.
- `backend/app/guardrails.py` — Input injection/SQLi/RBAC/OOB checks & output PII/compensation redaction.
- `backend/app/agent.py` — Bounded ReAct agent with deterministic planner + optional Gemini/OpenAI planner.
- `backend/app/main.py` — FastAPI gateway (`/health`, `/api/chat`, `/api/employees`, `/api/tickets`, `/api/mcp/rpc`).
- `backend/static/index.html` — Voice-enabled UI with Web Speech API STT/TTS, citation pills, and MCP trace drawer.
- `docs/` — Requirements, architecture LLD, verification report, and 4-minute Loom walkthrough script.

---

## My AI Usage
- **Tools Used**: Antigravity (AI coding assistant) for vertical-slice TDD scaffolding, architectural documentation (`docs/01-REQUIREMENTS-AND-ASSUMPTIONS.md`, `docs/02-ARCHITECTURE-AND-LLD.md`), test authoring, implementation, and static/runtime verification.
- **Workflow & Discipline**: Built strictly via Red -> Green -> Refactor vertical slices (`SLICE-1` RAG -> `SLICE-2` MCP & DB -> `SLICE-3` Guardrails & Bounded Agent -> `SLICE-4` FastAPI Voice UI & Docker Compose), committing failing tests before implementation on every slice and running `pytest` + `ruff` + live `uvicorn` smoke checks after edits.
- **Reflections**: Having explicit numbered business rules (`BR-1..BR-7`) and deterministic offline fallbacks ensured every edge case (such as phone-number regex false negatives on `+91-...` or preventing `innerHTML` injection in the UI ticket list) was caught immediately by automated tests without needing live LLM API keys.
