"""SLICE-2 Red/Green tests for DB layer and MCP Server (BR-2, BR-3)."""

from pathlib import Path

from backend.app.db import DatabaseManager, resolve_database_url
from backend.app.mcp_server import MCPServer


def test_resolve_database_url_prefers_env_and_normalizes_postgres(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    default_url = resolve_database_url()
    assert default_url.startswith("sqlite:///")

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@postgres:5432/helpdesk")
    assert resolve_database_url() == "postgresql+psycopg://user:pass@postgres:5432/helpdesk"


def test_seeded_employees_and_mcp_leave_balance(tmp_path: Path) -> None:
    db = DatabaseManager(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    db.init_and_seed()
    mcp = MCPServer(db=db)

    list_resp = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tool_names = {tool["name"] for tool in list_resp["result"]["tools"]}
    assert tool_names == {
        "get_employee_profile",
        "get_leave_balance",
        "list_it_tickets",
        "create_it_ticket",
    }

    bal_resp = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "get_leave_balance", "arguments": {"employee_id": "E102"}},
        }
    )
    assert bal_resp["result"]["isError"] is False
    data = bal_resp["result"]["structuredContent"]
    assert data["employee_id"] == "E102"
    assert data["annual_remaining"] == 14
    assert data["sick_remaining"] == 6
    assert data["casual_remaining"] == 2
    assert data["total_remaining"] == 22


def test_mcp_profile_masks_pii_and_creates_persisted_it_ticket(tmp_path: Path) -> None:
    db = DatabaseManager(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    db.init_and_seed()
    mcp = MCPServer(db=db)

    prof = mcp.call_tool("get_employee_profile", {"employee_id": "E101", "requester_id": "E102"})
    assert prof["isError"] is False
    profile_data = prof["structuredContent"]
    assert profile_data["employee_id"] == "E101"
    assert "annual_ctc_inr" not in profile_data
    assert "pan_number" not in profile_data
    assert "aadhaar_number" not in profile_data

    before = mcp.call_tool("list_it_tickets", {"employee_id": "E102"})
    initial_count = len(before["structuredContent"]["tickets"])

    created = mcp.call_tool(
        "create_it_ticket",
        {
            "employee_id": "E102",
            "category": "VPN",
            "priority": "High",
            "subject": "WireGuard MFA locked out",
            "description": "Account locked after 5 failed TOTP attempts.",
        },
    )
    assert created["isError"] is False
    ticket_id = created["structuredContent"]["ticket_id"]
    assert ticket_id.startswith("IT-")

    after = mcp.call_tool("list_it_tickets", {"employee_id": "E102"})
    tickets = after["structuredContent"]["tickets"]
    assert len(tickets) == initial_count + 1
    assert any(t["ticket_id"] == ticket_id and t["status"] == "Open" for t in tickets)


def test_mcp_handles_unknown_employee_and_invalid_tool(tmp_path: Path) -> None:
    db = DatabaseManager(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    db.init_and_seed()
    mcp = MCPServer(db=db)

    missing = mcp.call_tool("get_leave_balance", {"employee_id": "E999"})
    assert missing["isError"] is True

    bad_rpc = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "drop_database", "arguments": {}},
        }
    )
    assert "error" in bad_rpc
