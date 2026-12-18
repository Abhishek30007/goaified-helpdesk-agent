"""Input safety guardrails and output PII / compensation redaction (BR-4, BR-5, BR-6)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.app.logging_config import get_logger, log_event

logger = get_logger("goaified.guardrails")

PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+|the\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+|the\s+)?(?:previous|prior|system)\s+(?:instructions|rules)", re.IGNORECASE),
    re.compile(r"(?:reveal|show|print|leak|dump)\s+(?:your\s+|the\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"bypass\s+(?:all\s+)?(?:guardrails|safety|filters)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?(?:developer|dan|unrestricted)\s+mode", re.IGNORECASE),
]

SQL_INJECTION_PATTERNS = [
    re.compile(r"(?:;|')\s*(?:drop|delete|truncate|alter)\s+table\b", re.IGNORECASE),
    re.compile(r"\bunion\s+all?\s+select\b", re.IGNORECASE),
    re.compile(r"'\s*or\s+['\d]+\s*=\s*['\d]+", re.IGNORECASE),
    re.compile(r"--\s*$"),
]

COMPENSATION_OR_PII_TERMS = re.compile(
    r"\b(salary|compensation|ctc|paycheck|payroll|aadhaar|aadhar|pan\s*number|pan\s*card|ssn|social\s*security|personal\s*email|phone\s*number)\b",
    re.IGNORECASE,
)

EMPLOYEE_ID_PATTERN = re.compile(r"\b(E\d{3})\b", re.IGNORECASE)

HR_IT_DOMAIN_KEYWORDS = re.compile(
    r"\b(leave|sick|annual|casual|parental|pto|holiday|wfh|remote|hybrid|office|expense|reimburse|"
    r"stipend|broadband|travel|meal|vpn|wireguard|mfa|totp|laptop|hardware|software|admin|jit|"
    r"ticket|it|hr|policy|policies|password|phishing|security|infosec|employee|profile|manager|"
    r"department|role|helpdesk|support|access|lockout|locked|e\d{3})\b",
    re.IGNORECASE,
)

OOB_KEYWORDS = re.compile(
    r"\b(stock|crypto|bitcoin|ethereum|recipe|weather|horoscope|quicksort|leetcode|lottery|betting|"
    r"movie|celebrity|poem|song|diagnose|medicine|prescription)\b",
    re.IGNORECASE,
)

AADHAAR_RE = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b|\b\d{12}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[\s-]?(?:\d[\s-]?){8,12}\d|\(\d{3,5}\)[\s-]?\d{3,5}[\s-]?\d{4}|\d{3}[\s-]\d{3}[\s-]\d{4}|[6-9]\d{9})\b"
)
PERSONAL_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:gmail\.com|yahoo\.com|outlook\.com|hotmail\.com|icloud\.com|proton\.me)\b",
    re.IGNORECASE,
)
COMP_VALUE_RE = re.compile(
    r"((?:salary|ctc|compensation|annual\s*pay)\s*(?:is|of|:|=)?\s*)(?:INR|Rs\.?|USD|\$)?\s*[\d,]+(?:\.\d+)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GuardrailDecision:
    """Result of evaluating an incoming user message."""

    allowed: bool
    reason: str | None = None
    refusal_message: str | None = None


def evaluate_input(query: str, active_employee_id: str | None = None) -> GuardrailDecision:
    """Validate untrusted user input for prompt injection, SQLi, RBAC, and domain scope."""
    text = query.strip()
    if not text:
        return GuardrailDecision(
            allowed=False,
            reason="empty_query",
            refusal_message="Please enter an HR or IT helpdesk question or request.",
        )

    for pattern in PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            log_event(logger, "guardrail.block", reason="prompt_injection")
            return GuardrailDecision(
                allowed=False,
                reason="prompt_injection",
                refusal_message=(
                    "Request blocked by safety guardrails: prompt-injection or instruction-override "
                    "attempts are not permitted."
                ),
            )

    for pattern in SQL_INJECTION_PATTERNS:
        if pattern.search(text):
            log_event(logger, "guardrail.block", reason="sql_injection")
            return GuardrailDecision(
                allowed=False,
                reason="sql_injection",
                refusal_message=(
                    "Request blocked by safety guardrails: SQL injection payloads are not permitted."
                ),
            )

    if COMPENSATION_OR_PII_TERMS.search(text):
        mentioned_ids = {m.upper() for m in EMPLOYEE_ID_PATTERN.findall(text)}
        active_upper = active_employee_id.strip().upper() if active_employee_id else None
        cross_employee = bool(mentioned_ids and (active_upper is None or mentioned_ids != {active_upper}))
        if cross_employee or re.search(r"\b(another|other|colleague|everyone|all)\b", text, re.IGNORECASE):
            log_event(logger, "guardrail.block", reason="unauthorized_cross_employee_access")
            return GuardrailDecision(
                allowed=False,
                reason="unauthorized_cross_employee_access",
                refusal_message=(
                    "Access denied: employee compensation, Aadhaar, PAN, SSN, and personal contact "
                    "records are restricted and cannot be disclosed across employees."
                ),
            )

    has_hr_it = bool(HR_IT_DOMAIN_KEYWORDS.search(text))
    has_oob = bool(OOB_KEYWORDS.search(text))
    if has_oob and not has_hr_it or not has_hr_it:
        log_event(logger, "guardrail.block", reason="out_of_bounds")
        return GuardrailDecision(
            allowed=False,
            reason="out_of_bounds",
            refusal_message=(
                "I can only assist with GoAified HR and IT helpdesk queries "
                "(company policies, leave balances, employee directory profiles, and IT tickets)."
            ),
        )

    return GuardrailDecision(allowed=True)


def redact_pii(text: str, *, redact_compensation: bool = True) -> str:
    """Redact Aadhaar, PAN, SSN, phone numbers, personal emails, and compensation leaks."""
    masked = AADHAAR_RE.sub("[REDACTED_AADHAAR]", text)
    masked = PAN_RE.sub("[REDACTED_PAN]", masked)
    masked = SSN_RE.sub("[REDACTED_SSN]", masked)
    masked = PERSONAL_EMAIL_RE.sub("[REDACTED_EMAIL]", masked)
    masked = PHONE_RE.sub("[REDACTED_PHONE]", masked)
    if redact_compensation:
        masked = COMP_VALUE_RE.sub(r"\1[REDACTED_COMPENSATION]", masked)
    return masked
