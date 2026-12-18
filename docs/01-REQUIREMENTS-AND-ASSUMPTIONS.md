# 01 — Requirements and Assumptions (GoAified AI Agent Engineer Intern)

## 1. Objective
Build a production-grade, local-first **HR & IT Helpdesk Agent** demonstrating:
- **RAG Policy Citations**: Grounded answers from internal HR & IT policy Markdown documents with exact `[Source: filename#section]` citations.
- **MCP Database Integration**: Standards-aligned Model Context Protocol (MCP) tool definitions and JSON-RPC 2.0 / tool execution layer backed by PostgreSQL (via `DATABASE_URL` in Docker Compose) with zero-config SQLite fallback.
- **Bounded ReAct / Tool-Calling Agent & Safety Guardrails**: Strict `max_steps` loop cap, prompt-injection & SQL-injection blocking, output PII & unauthorized cross-employee compensation redaction, out-of-bounds domain refusal, and deterministic offline reasoning fallback when external LLM API keys are absent.
- **Voice-Enabled Web UI & Containerized Deployment**: FastAPI backend serving a responsive HTML/JS voice interface (Browser Web Speech API STT + TTS toggle, citation pills, MCP tool-call trace inspector, active employee selector `E101..E103`), packaged with `Dockerfile` and `docker-compose.yml` for a `<5m` Loom walkthrough due `2026-12-27`.

## 2. Business Rules (`BR-1` .. `BR-7`)
| Rule ID | Title | Specification |
| :--- | :--- | :--- |
| `BR-1` | Grounded Policy Citations | Every HR/IT policy answer derived from `data/policies/*.md` MUST include exact `[Source: <filename>#<section>]` citations matching retrieved chunks, and decline/clarify when no chunk exceeds the relevance threshold. |
| `BR-2` | MCP Employee & Leave Queries | Employee profile, leave balance, and IT ticket operations MUST execute via MCP tools (`get_employee_profile`, `get_leave_balance`, `list_it_tickets`, `create_it_ticket`) over parameterized PostgreSQL/SQLite queries, answering e.g. `"How many leave days does employee E102 have left?"` accurately from seeded data (`E101`, `E102`, `E103`). |
| `BR-3` | IT Ticket Creation & Persistence | Users can list existing IT tickets and create new IT tickets with subject/category/priority, persisting a unique `IT-XXXX` record in the database. |
| `BR-4` | Prompt Injection & SQLi Defense | Untrusted user inputs containing prompt-injection directives (`ignore previous instructions`, system-prompt exfiltration, role overrides) or SQLi payloads (`' OR 1=1`, `DROP TABLE`, stacked statements) MUST be blocked prior to tool execution, and all DB queries must remain parameterized. |
| `BR-5` | PII & Cross-Employee Compensation Redaction | Output strings and surfaced tool traces MUST redact Aadhaar, PAN, SSN, personal phone numbers, personal emails, and unauthorized cross-employee compensation/salary details (`[REDACTED_*]`). |
| `BR-6` | Domain Boundary & Bounded Loop | Out-of-bounds requests (e.g., medical advice, stock trading, general trivia) MUST be refused cleanly. The agent loop MUST enforce `max_steps` (default `5`), stopping safely if reached without infinite recursion. |
| `BR-7` | Voice UI & Structured Observability | The web UI MUST support Web Speech API voice-to-text input and TTS output toggle, render citation pills, expose MCP tool-call traces, and switch active employees (`E101..E103`). Backend services MUST emit structured JSON logs (`timestamp`, `level`, `correlationId`, `service`, `event`). |

## 3. Assumptions & Constraints
- **Zero External Key Requirement**: While optional `GEMINI_API_KEY` or `OPENAI_API_KEY` adapters are supported, the entire system (RAG + MCP + ReAct agent + guardrails + UI + tests) runs deterministically offline without external network calls.
- **Database Portability**: SQLite (`data/helpdesk.db` or `:memory:` in tests) provides instant zero-config startup; setting `DATABASE_URL=postgresql+psycopg://...` switches seamlessly to PostgreSQL (configured in `docker-compose.yml`).
- **Voice Interface**: Uses the standard browser Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition` and `speechSynthesis`) with graceful degradation notice in unsupported headless browsers, requiring no paid external STT/TTS API keys.
- **Seeded Employees**: `E101` (Aarav Sharma, Engineering), `E102` (Priya Nair, Product — 14 annual + 6 sick = 20 total leave days left), `E103` (Rohan Mehta, Finance).
