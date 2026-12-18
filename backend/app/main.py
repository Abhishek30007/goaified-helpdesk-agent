"""FastAPI gateway serving the HR/IT Helpdesk Agent API, MCP JSON-RPC, and Voice Web UI."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.agent import HelpdeskAgent
from backend.app.db import DatabaseManager, Employee
from backend.app.logging_config import (
    get_logger,
    log_event,
    reset_correlation_id,
    set_correlation_id,
)
from backend.app.mcp_server import MCPServer
from backend.app.rag import PolicyRAGEngine

logger = get_logger("goaified.api")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ChatRequest(BaseModel):
    """Chat turn request payload."""

    message: str = Field(..., min_length=1, max_length=2000)
    active_employee_id: str | None = Field(default="E102", max_length=16)


class ChatResponse(BaseModel):
    """Structured chat turn response with citations and MCP tool trace."""

    correlation_id: str
    answer: str
    citations: list[str]
    tool_calls: list[dict[str, Any]]
    blocked: bool
    block_reason: str | None = None
    steps_taken: int
    step_limit_reached: bool
    mode: str


def create_app(
    database_url: str | None = None,
    policies_dir: Path | str | None = None,
    max_steps: int | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_max_steps = max_steps or int(os.getenv("AGENT_MAX_STEPS", "5"))
    db = DatabaseManager(database_url=database_url)
    mcp = MCPServer(db=db)
    rag = PolicyRAGEngine(policies_dir=policies_dir)
    agent = HelpdeskAgent(rag=rag, mcp=mcp, max_steps=resolved_max_steps)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.init_and_seed()
        log_event(logger, "app.startup", dbBackend=db.database_url.split(":", 1)[0])
        yield
        log_event(logger, "app.shutdown")

    app = FastAPI(
        title="GoAified HR & IT Helpdesk Agent",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.mcp = mcp
    app.state.rag = rag
    app.state.agent = agent

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):
        corr_id = request.headers.get("X-Correlation-Id") or f"req-{uuid.uuid4().hex[:12]}"
        token = set_correlation_id(corr_id)
        try:
            response = await call_next(request)
            response.headers["X-Correlation-Id"] = corr_id
            return response
        finally:
            reset_correlation_id(token)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))

    @app.get("/health")
    async def health() -> dict[str, Any]:
        with db.session() as session:
            emp_count = len(session.scalars(select(Employee.employee_id)).all())
        return {
            "status": "ok",
            "service": "goaified-helpdesk-agent",
            "db_backend": db.database_url.split(":", 1)[0],
            "employees_seeded": emp_count,
            "policy_chunks": len(rag.chunks),
            "max_steps": resolved_max_steps,
        }

    @app.get("/api/employees")
    async def list_employees() -> dict[str, Any]:
        with db.session() as session:
            rows = session.scalars(select(Employee).order_by(Employee.employee_id)).all()
            employees = [
                {
                    "employee_id": row.employee_id,
                    "full_name": row.full_name,
                    "department": row.department,
                    "role": row.role,
                    "work_email": row.work_email,
                }
                for row in rows
            ]
        return {"employees": employees}

    @app.get("/api/tickets")
    async def list_tickets(employee_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        result = mcp.call_tool(
            "list_it_tickets",
            {"employee_id": employee_id, "status": status},
        )
        return result["structuredContent"]

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        corr_id = request.headers.get("X-Correlation-Id") or f"req-{uuid.uuid4().hex[:8]}"
        res = agent.run(payload.message, active_employee_id=payload.active_employee_id)
        return ChatResponse(
            correlation_id=corr_id,
            answer=res.answer,
            citations=res.citations,
            tool_calls=res.tool_calls,
            blocked=res.blocked,
            block_reason=res.block_reason,
            steps_taken=res.steps_taken,
            step_limit_reached=res.step_limit_reached,
            mode=res.mode,
        )

    @app.post("/api/mcp/rpc")
    async def mcp_rpc(payload: dict[str, Any]) -> JSONResponse:
        rpc_resp = mcp.handle_jsonrpc(payload)
        return JSONResponse(content=rpc_resp)

    return app


app = create_app()
