# AI Session Transcript (Sanitized)

This log documents the key prompts, architectural decisions, and Red -> Green -> Refactor iterations used to build the GoAified HR & IT Helpdesk Agent. Local machine paths and environment secrets are omitted.

## 1. Specification & Design Phase
- **Prompt Goal**: Author `docs/01-REQUIREMENTS-AND-ASSUMPTIONS.md` and `docs/02-ARCHITECTURE-AND-LLD.md` enumerating `BR-1..BR-7` and vertical slices `SLICE-1..SLICE-4` for an HR/IT Helpdesk Agent with RAG policy citations, MCP PostgreSQL/SQLite tools, safety guardrails, voice UI, and Docker Compose.
- **Outcome**: Defined SQLAlchemy schema (`employees`, `leave_balances`, `it_tickets`), MCP JSON-RPC 2.0 tool contracts (`get_employee_profile`, `get_leave_balance`, `list_it_tickets`, `create_it_ticket`), structured JSON logging contract, and `.venv` Python 3.11 environment.

## 2. SLICE-1 — RAG Policy Engine (Red -> Green -> Refactor)
- **Red**: Authored four Markdown policy documents under `data/policies/` and failing tests in `tests/test_rag.py` verifying section chunking, exact `[Source: filename#section]` citations, and abstention on unmatched queries.
- **Green**: Implemented `backend/app/logging_config.py` and `backend/app/rag.py` using hybrid BM25 + TF-IDF cosine scoring with stopword filtering and suffix normalization. Fixed `datetime.UTC` ruff lint finding; 4/4 tests passing.

## 3. SLICE-2 — MCP Server & Database Layer (Red -> Green -> Refactor)
- **Red**: Authored `tests/test_mcp_db.py` covering `DATABASE_URL` PostgreSQL normalization + SQLite fallback, MCP `tools/list` / `tools/call` for `E102` leave balance, PII-masked profile retrieval, and persisted `IT-XXXX` ticket creation.
- **Green**: Implemented `backend/app/db.py` (parameterized SQLAlchemy 2.0 ORM with deterministic `E101..E103` seeds) and `backend/app/mcp_server.py`. All 8 tests passing.

## 4. SLICE-3 — Bounded ReAct Agent & Safety Guardrails (Red -> Green -> Refactor)
- **Red**: Authored `tests/test_agent_guardrails.py` testing prompt-injection & SQLi blocking, Aadhaar/PAN/SSN/phone/personal-email redaction, cross-employee compensation refusal, out-of-bounds domain refusal, live `E102` leave + ticket MCP calls, and `max_steps` loop bounding.
- **Green**: Implemented `backend/app/guardrails.py` and `backend/app/agent.py`. Caught and fixed a `PHONE_RE` edge case where `+91-9876543210` without inner spaces was missed, and narrowed exception handling in optional LLM fallback; 14/14 tests and `ruff check` passing.

## 5. SLICE-4 — FastAPI Gateway, Voice Web UI & Docker Compose (Red -> Green -> Refactor)
- **Red**: Authored `tests/test_api.py` covering `/health`, `/` Web Speech UI markers, `/api/employees`, `/api/chat`, `/api/tickets`, and `/api/mcp/rpc`.
- **Green**: Implemented `backend/app/main.py`, `backend/static/index.html` (hardened ticket rendering with `textContent` instead of `innerHTML`), `Dockerfile`, `docker-compose.yml`, and `.env.example`. All 17/17 tests passing.

## 6. Live Verification & Submission Collateral
- Verified `docker-compose.yml` YAML parsing, executed a live `uvicorn` smoke test on port `18080` across `/health`, `/api/chat` (`E102` leave balance, policy citation, prompt injection block), and `/api/mcp/rpc`, and shut down the server cleanly.
- Authored `docs/LOOM-SCRIPT-4MIN.md`, `README.md`, and `docs/03-VERIFICATION-AND-SUBMISSION.md`.
