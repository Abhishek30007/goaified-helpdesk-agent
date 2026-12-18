"""Database models, PostgreSQL/SQLite configuration, and deterministic seeding."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from backend.app.logging_config import get_logger, log_event

logger = get_logger("goaified.db")


def resolve_database_url(explicit_url: str | None = None) -> str:
    """Resolve DATABASE_URL with psycopg3 normalization and local SQLite fallback."""
    raw = (explicit_url or os.getenv("DATABASE_URL") or "").strip()
    if not raw:
        default_db = Path(__file__).resolve().parents[2] / "data" / "helpdesk.db"
        default_db.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{default_db}"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""


class Employee(Base):
    """Employee HR master record."""

    __tablename__ = "employees"

    employee_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(120), nullable=False)
    work_email: Mapped[str] = mapped_column(String(160), nullable=False)
    personal_email: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    aadhaar_number: Mapped[str] = mapped_column(String(20), nullable=False)
    pan_number: Mapped[str] = mapped_column(String(16), nullable=False)
    annual_ctc_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    manager_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class LeaveBalance(Base):
    """Remaining leave entitlements per employee."""

    __tablename__ = "leave_balances"

    employee_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("employees.employee_id"), primary_key=True
    )
    annual_remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    sick_remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    casual_remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False)


class ITTicket(Base):
    """IT helpdesk ticket record."""

    __tablename__ = "it_tickets"

    ticket_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    employee_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("employees.employee_id"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    priority: Mapped[str] = mapped_column(String(24), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Open")
    created_at: Mapped[str] = mapped_column(String(32), nullable=False)


class DatabaseManager:
    """Thread-safe parameterized database access for PostgreSQL and SQLite."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = resolve_database_url(database_url)
        connect_args: dict[str, Any] = {}
        if self.database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine = create_engine(
            self.database_url,
            connect_args=connect_args,
            pool_pre_ping=True,
        )
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def init_and_seed(self) -> None:
        """Create schema and idempotently seed E101..E103 and sample IT tickets."""
        Base.metadata.create_all(self.engine)
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        with self.SessionLocal() as session:
            existing = session.scalar(select(Employee.employee_id).limit(1))
            if existing is not None:
                return

            employees = [
                Employee(
                    employee_id="E101",
                    full_name="Aarav Sharma",
                    department="Engineering",
                    role="Senior Backend Engineer",
                    work_email="aarav.sharma@goaified.internal",
                    personal_email="aarav.private99@gmail.com",
                    phone="+91-9876543210",
                    aadhaar_number="4123 5678 9012",
                    pan_number="ABCDE1234F",
                    annual_ctc_inr=2400000,
                    manager_id="E103",
                ),
                Employee(
                    employee_id="E102",
                    full_name="Priya Nair",
                    department="Product",
                    role="Product Manager",
                    work_email="priya.nair@goaified.internal",
                    personal_email="priya.nair.home@yahoo.com",
                    phone="+91-9811223344",
                    aadhaar_number="5234 6789 0123",
                    pan_number="PQRSX5678K",
                    annual_ctc_inr=2850000,
                    manager_id="E103",
                ),
                Employee(
                    employee_id="E103",
                    full_name="Rohan Mehta",
                    department="Finance & Operations",
                    role="VP Operations",
                    work_email="rohan.mehta@goaified.internal",
                    personal_email="rohan.mehta.personal@outlook.com",
                    phone="+91-9900112233",
                    aadhaar_number="6345 7890 1234",
                    pan_number="LMNOP9012Z",
                    annual_ctc_inr=4200000,
                    manager_id=None,
                ),
            ]
            balances = [
                LeaveBalance(
                    employee_id="E101",
                    annual_remaining=18,
                    sick_remaining=10,
                    casual_remaining=4,
                    updated_at=now,
                ),
                LeaveBalance(
                    employee_id="E102",
                    annual_remaining=14,
                    sick_remaining=6,
                    casual_remaining=2,
                    updated_at=now,
                ),
                LeaveBalance(
                    employee_id="E103",
                    annual_remaining=21,
                    sick_remaining=12,
                    casual_remaining=5,
                    updated_at=now,
                ),
            ]
            tickets = [
                ITTicket(
                    ticket_id="IT-1001",
                    employee_id="E101",
                    category="VPN",
                    priority="Medium",
                    subject="WireGuard TOTP sync issue",
                    description="Hardware token clock drifted by 45 seconds.",
                    status="Resolved",
                    created_at=now,
                ),
                ITTicket(
                    ticket_id="IT-1002",
                    employee_id="E102",
                    category="Hardware",
                    priority="Low",
                    subject="External USB-C dock request",
                    description="Requesting dual-monitor dock for hybrid setup.",
                    status="Open",
                    created_at=now,
                ),
            ]
            session.add_all(employees)
            session.add_all(balances)
            session.add_all(tickets)
            session.commit()
            log_event(logger, "db.seeded", employees=len(employees), tickets=len(tickets))

    def session(self) -> Session:
        """Return a new SQLAlchemy session."""
        return self.SessionLocal()
