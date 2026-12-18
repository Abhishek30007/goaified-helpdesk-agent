"""Structured JSON logging helpers conforming to the LLD logging contract."""

from __future__ import annotations

import contextvars
import json
import logging
from datetime import UTC, datetime
from typing import Any

_correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default="local-0000"
)


def set_correlation_id(correlation_id: str) -> contextvars.Token[str]:
    """Bind a request-scoped correlationId for structured logging."""
    return _correlation_id_var.set(correlation_id)


def reset_correlation_id(token: contextvars.Token[str]) -> None:
    """Restore previous correlationId context."""
    _correlation_id_var.reset(token)


def get_correlation_id() -> str:
    """Return active correlationId."""
    return _correlation_id_var.get()


class JsonFormatter(logging.Formatter):
    """Render log records as single-line JSON without raw PII."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "correlationId": getattr(record, "correlation_id", get_correlation_id()),
            "service": "goaified-helpdesk-agent",
            "event": getattr(record, "event", record.getMessage()),
        }
        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["errorType"] = record.exc_info[0].__name__ if record.exc_info[0] else "Error"
        return json.dumps(payload, ensure_ascii=True)


def get_logger(name: str = "goaified.helpdesk") -> logging.Logger:
    """Return configured structured JSON logger."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Emit a structured JSON log event."""
    logger.log(level, event, extra={"event": event, "fields": fields})
