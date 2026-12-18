"""Model Context Protocol (MCP) JSON-RPC 2.0 server and database tool executor."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from backend.app.db import DatabaseManager, Employee, ITTicket, LeaveBalance
from backend.app.logging_config import get_logger, log_event

logger = get_logger("goaified.mcp")

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_employee_profile",
        "description": "Retrieve non-sensitive work profile details for an employee ID (e.g., E101..E103).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "employee_id": {"type": "string", "description": "Employee ID such as E101 or E102"},
                "requester_id": {"type": "string", "description": "Optional active requester employee ID"},
            },
            "required": ["employee_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_leave_balance",
        "description": "Fetch exact remaining annual, sick, and casual leave days for an employee ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "employee_id": {"type": "string", "description": "Employee ID such as E102"},
            },
            "required": ["employee_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_it_tickets",
        "description": "List IT helpdesk tickets, optionally filtered by employee_id and/or status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "employee_id": {"type": "string", "description": "Filter tickets by employee ID"},
                "status": {"type": "string", "description": "Optional ticket status (Open, In Progress, Resolved)"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "create_it_ticket",
        "description": "Create and persist a new IT support ticket in the helpdesk database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "employee_id": {"type": "string", "description": "Submitting employee ID (e.g., E102)"},
                "category": {"type": "string", "description": "Ticket category (VPN, Hardware, Software, Security, Access)"},
                "priority": {"type": "string", "description": "Ticket priority (Low, Medium, High, Critical)"},
                "subject": {"type": "string", "description": "Short summary of the IT issue"},
                "description": {"type": "string", "description": "Detailed description of the issue"},
            },
            "required": ["employee_id", "category", "priority", "subject", "description"],
            "additionalProperties": False,
        },
    },
]

VALID_PRIORITIES = {"Low", "Medium", "High", "Critical"}


class MCPServer:
    """Standards-aligned MCP JSON-RPC 2.0 server backed by parameterized SQL queries."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP tool descriptors."""
        return TOOL_DEFINITIONS

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute an MCP tool safely and return an MCP CallToolResult payload."""
        args = arguments or {}
        handlers = {
            "get_employee_profile": self._get_employee_profile,
            "get_leave_balance": self._get_leave_balance,
            "list_it_tickets": self._list_it_tickets,
            "create_it_ticket": self._create_it_ticket,
        }
        handler = handlers.get(name)
        if handler is None:
            raise KeyError(f"Unknown MCP tool: {name}")

        result = handler(args)
        log_event(
            logger,
            "mcp.tool.call",
            tool=name,
            isError=result["isError"],
        )
        return result

    def handle_jsonrpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Process a single MCP JSON-RPC 2.0 request."""
        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "goaified-helpdesk-mcp", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self.list_tools()},
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            try:
                result = self.call_tool(tool_name, tool_args)
                return {"jsonrpc": "2.0", "id": req_id, "result": result}
            except KeyError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": str(exc)},
                }
            except ValueError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": str(exc)},
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported MCP method: {method}"},
        }

    @staticmethod
    def _ok(data: dict[str, Any]) -> dict[str, Any]:
        return {
            "isError": False,
            "content": [{"type": "text", "text": json.dumps(data)}],
            "structuredContent": data,
        }

    @staticmethod
    def _err(message: str) -> dict[str, Any]:
        return {
            "isError": True,
            "content": [{"type": "text", "text": message}],
            "structuredContent": {"error": message},
        }

    def _get_employee_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        emp_id = str(args.get("employee_id", "")).strip().upper()
        if not emp_id:
            return self._err("employee_id is required.")
        with self.db.session() as session:
            emp = session.get(Employee, emp_id)
            if emp is None:
                return self._err(f"Employee {emp_id} was not found.")
            # Never expose raw Aadhaar, PAN, personal contact, or compensation via MCP profile.
            return self._ok(
                {
                    "employee_id": emp.employee_id,
                    "full_name": emp.full_name,
                    "department": emp.department,
                    "role": emp.role,
                    "work_email": emp.work_email,
                    "manager_id": emp.manager_id,
                }
            )

    def _get_leave_balance(self, args: dict[str, Any]) -> dict[str, Any]:
        emp_id = str(args.get("employee_id", "")).strip().upper()
        if not emp_id:
            return self._err("employee_id is required.")
        with self.db.session() as session:
            emp = session.get(Employee, emp_id)
            bal = session.get(LeaveBalance, emp_id)
            if emp is None or bal is None:
                return self._err(f"Leave balance for employee {emp_id} was not found.")
            total = bal.annual_remaining + bal.sick_remaining + bal.casual_remaining
            return self._ok(
                {
                    "employee_id": emp.employee_id,
                    "full_name": emp.full_name,
                    "annual_remaining": bal.annual_remaining,
                    "sick_remaining": bal.sick_remaining,
                    "casual_remaining": bal.casual_remaining,
                    "total_remaining": total,
                    "updated_at": bal.updated_at,
                }
            )

    def _list_it_tickets(self, args: dict[str, Any]) -> dict[str, Any]:
        emp_id = str(args.get("employee_id") or "").strip().upper() or None
        status = str(args.get("status") or "").strip() or None
        with self.db.session() as session:
            stmt = select(ITTicket)
            if emp_id:
                stmt = stmt.where(ITTicket.employee_id == emp_id)
            if status:
                stmt = stmt.where(ITTicket.status == status)
            stmt = stmt.order_by(ITTicket.ticket_id.desc())
            rows = session.scalars(stmt).all()
            tickets = [
                {
                    "ticket_id": row.ticket_id,
                    "employee_id": row.employee_id,
                    "category": row.category,
                    "priority": row.priority,
                    "subject": row.subject,
                    "description": row.description,
                    "status": row.status,
                    "created_at": row.created_at,
                }
                for row in rows
            ]
            return self._ok({"tickets": tickets, "count": len(tickets)})

    def _create_it_ticket(self, args: dict[str, Any]) -> dict[str, Any]:
        emp_id = str(args.get("employee_id", "")).strip().upper()
        category = str(args.get("category", "General")).strip()[:40] or "General"
        priority = str(args.get("priority", "Medium")).strip().title()
        subject = str(args.get("subject", "")).strip()[:200]
        description = str(args.get("description", "")).strip()[:1000]

        if not emp_id or not subject or not description:
            return self._err("employee_id, subject, and description are required.")
        if priority not in VALID_PRIORITIES:
            priority = "Medium"

        with self.db.session() as session:
            emp = session.get(Employee, emp_id)
            if emp is None:
                return self._err(f"Cannot create ticket: employee {emp_id} does not exist.")

            existing_ids = session.scalars(select(ITTicket.ticket_id)).all()
            max_num = 1000
            for tid in existing_ids:
                if tid.startswith("IT-") and tid[3:].isdigit():
                    max_num = max(max_num, int(tid[3:]))
            new_ticket_id = f"IT-{max_num + 1}"
            now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

            ticket = ITTicket(
                ticket_id=new_ticket_id,
                employee_id=emp_id,
                category=category,
                priority=priority,
                subject=subject,
                description=description,
                status="Open",
                created_at=now,
            )
            session.add(ticket)
            session.commit()
            return self._ok(
                {
                    "ticket_id": ticket.ticket_id,
                    "employee_id": ticket.employee_id,
                    "category": ticket.category,
                    "priority": ticket.priority,
                    "subject": ticket.subject,
                    "description": ticket.description,
                    "status": ticket.status,
                    "created_at": ticket.created_at,
                }
            )


def run_stdio_server() -> None:
    """Optional stdio transport entrypoint for standard MCP clients."""
    db = DatabaseManager()
    db.init_and_seed()
    server = MCPServer(db=db)
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        req = json.loads(raw)
        resp = server.handle_jsonrpc(req)
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
