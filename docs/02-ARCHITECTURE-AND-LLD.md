# 02 — Architecture and Low-Level Design (LLD)

## 1. High-Level Architecture
```
+-------------------------------------------------------------------+
| Browser Web UI (backend/static/index.html)                        |
| - Employee Selector (E101..E103)  - Web Speech API Mic + TTS      |
| - Citation Pills [Source: file#sec] - MCP Tool-Call Trace Drawer  |
+---------------------------------+---------------------------------+
                                  | HTTP POST /api/chat, /api/mcp/rpc
                                  v
+-------------------------------------------------------------------+
| FastAPI Gateway (backend/app/main.py)                             |
| - Request validation, correlationId middleware, JSON struct logs  |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
| Input Guardrails (backend/app/guardrails.py)                      |
| - Prompt injection / system exfil / SQLi / OOB domain classifier  |
| - Cross-employee compensation access policy check                 |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
| Bounded ReAct Agent (backend/app/agent.py)                        |
| - Strict max_steps cap (default 5)                                |
| - Optional Gemini/OpenAI planner + Deterministic offline planner  |
| - Calls RAG Engine & MCP Server tools, builds trace + citations   |
+-------------------+-----------------------------+-----------------+
                    |                             |
                    v                             v
+----------------------------------+   +----------------------------+
| RAG Policy Engine (rag.py)       |   | MCP Server (mcp_server.py) |
| - Section-aware Markdown chunker |   | - JSON-RPC 2.0 dispatcher  |
| - BM25 + TF-IDF cosine hybrid    |   | - tools/list & tools/call  |
| - data/policies/*.md             |   | - Parameterized DB layer   |
+----------------------------------+   +-------------+--------------+
                                                     |
                                                     v
                                       +----------------------------+
                                       | Database (db.py)           |
                                       | - PostgreSQL (DATABASE_URL)|
                                       | - SQLite fallback + seeds  |
                                       +----------------------------+
```

## 2. Vertical Implementation Slices (`SLICE-1` .. `SLICE-4`)
| Slice | Scope & Files | Verification Target |
| :--- | :--- | :--- |
| `SLICE-1` | `data/policies/{leave_policy.md,wfh_expense_policy.md,it_vpn_policy.md,infosec_policy.md}`, `backend/app/rag.py`, `tests/test_rag.py` | Section-level chunking, hybrid BM25 + TF-IDF scoring, exact `[Source: filename#section]` citations, low-relevance abstention (`BR-1`). |
| `SLICE-2` | `backend/app/db.py`, `backend/app/mcp_server.py`, `tests/test_mcp_db.py` | SQLAlchemy schema (`employees`, `leave_balances`, `it_tickets`), deterministic seeds (`E101..E103`), MCP JSON-RPC `tools/list` & `tools/call` for all 4 tools (`BR-2`, `BR-3`). |
| `SLICE-3` | `backend/app/guardrails.py`, `backend/app/agent.py`, `tests/test_agent_guardrails.py` | Input injection/SQLi/OOB refusal (`BR-4`, `BR-6`), bounded `max_steps` ReAct loop (`BR-6`), output PII + cross-employee compensation redaction (`BR-5`), deterministic offline & optional LLM modes. |
| `SLICE-4` | `backend/app/main.py`, `backend/static/index.html`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `tests/test_api.py` | FastAPI endpoints (`/health`, `/api/chat`, `/api/employees`, `/api/tickets`, `/api/mcp/rpc`), Voice STT/TTS Web UI (`BR-7`), Docker Compose with PostgreSQL + app service. |

## 3. Data Model (`backend/app/db.py`)
- **`employees`**: `employee_id` (PK, e.g. `E102`), `full_name`, `department`, `role`, `work_email`, `personal_email`, `phone`, `aadhaar_last4_or_id`, `pan_number`, `annual_ctc_inr` (integer minor/exact units), `manager_id`.
- **`leave_balances`**: `id` (PK), `employee_id` (FK -> `employees.employee_id`), `annual_remaining`, `sick_remaining`, `casual_remaining`, `updated_at`.
- **`it_tickets`**: `ticket_id` (PK, e.g. `IT-1001`), `employee_id` (FK), `category`, `priority`, `subject`, `description`, `status`, `created_at`.

## 4. MCP Tool Contracts (`backend/app/mcp_server.py`)
1. `get_employee_profile(employee_id: str, requester_id: str | None = None)` -> returns non-sensitive work profile; masks personal PII and strips compensation unless authorized.
2. `get_leave_balance(employee_id: str)` -> returns exact itemized leave days (`annual_remaining`, `sick_remaining`, `casual_remaining`, `total_remaining`).
3. `list_it_tickets(employee_id: str | None = None, status: str | None = None)` -> returns matching IT tickets ordered newest-first.
4. `create_it_ticket(employee_id: str, category: str, priority: str, subject: str, description: str)` -> validates inputs, inserts ticket, returns created record with `ticket_id`.

## 5. Structured Logging Contract
Every log event emitted via Python `logging` uses single-line JSON:
```json
{"timestamp": "2026-12-18T19:10:00Z", "level": "INFO", "correlationId": "req-...", "service": "helpdesk-agent", "event": "mcp.tool.call", "tool": "get_leave_balance", "status": "ok"}
```
No raw PII, API keys, or authorization headers are logged.
