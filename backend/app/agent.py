"""Bounded ReAct / tool-calling HR & IT Helpdesk Agent (BR-1..BR-6)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from backend.app.guardrails import evaluate_input, redact_pii
from backend.app.logging_config import get_logger, log_event
from backend.app.mcp_server import MCPServer
from backend.app.rag import PolicyRAGEngine

logger = get_logger("goaified.agent")

EMPLOYEE_ID_RE = re.compile(r"\b(E\d{3})\b", re.IGNORECASE)


class Planner(Protocol):
    """Planner interface for deciding the next ReAct step."""

    def next_action(
        self,
        step: int,
        query: str,
        active_employee_id: str | None,
        observations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Return either {'type': 'tool', 'tool': str, 'arguments': dict} or {'type': 'final', ...}."""


@dataclass
class AgentResponse:
    """Structured response returned by HelpdeskAgent.run."""

    answer: str
    citations: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    blocked: bool = False
    block_reason: str | None = None
    steps_taken: int = 0
    step_limit_reached: bool = False
    mode: str = "deterministic"


class DeterministicPlanner:
    """Zero-dependency deterministic ReAct planner for offline execution and tests."""

    @staticmethod
    def _extract_employee_id(query: str, active_employee_id: str | None) -> str:
        match = EMPLOYEE_ID_RE.search(query)
        if match:
            return match.group(1).upper()
        if active_employee_id:
            return active_employee_id.strip().upper()
        return "E101"

    @staticmethod
    def _classify_ticket_fields(query: str) -> tuple[str, str, str]:
        lower = query.lower()
        category = "General"
        if any(k in lower for k in ("vpn", "wireguard", "mfa", "totp")):
            category = "VPN"
        elif any(k in lower for k in ("laptop", "hardware", "monitor", "dock", "battery")):
            category = "Hardware"
        elif any(k in lower for k in ("phish", "security", "breach", "leak")):
            category = "Security"
        elif any(k in lower for k in ("admin", "access", "permission")):
            category = "Access"
        elif any(k in lower for k in ("software", "install", "tool")):
            category = "Software"

        priority = "Medium"
        if any(k in lower for k in ("critical", "lost device", "breach", "urgent")):
            priority = "Critical"
        elif any(k in lower for k in ("high", "locked", "lockout", "cannot connect")):
            priority = "High"
        elif "low" in lower:
            priority = "Low"

        cleaned = re.sub(
            r"^(?:please\s+)?(?:create|open|file|raise|submit)\s+(?:an?\s+)?(?:it\s+)?ticket\s*(?:for|about|:)?\s*",
            "",
            query.strip(),
            flags=re.IGNORECASE,
        ).strip()
        subject = (cleaned or query.strip())[:80]
        return category, priority, subject

    def next_action(
        self,
        step: int,
        query: str,
        active_employee_id: str | None,
        observations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        lower = query.lower()

        if not observations:
            wants_create_ticket = bool(
                re.search(r"\b(create|open|file|raise|submit)\b.*\bticket\b", lower)
            )
            if wants_create_ticket:
                emp_id = self._extract_employee_id(query, active_employee_id)
                category, priority, subject = self._classify_ticket_fields(query)
                return {
                    "type": "tool",
                    "tool": "create_it_ticket",
                    "arguments": {
                        "employee_id": emp_id,
                        "category": category,
                        "priority": priority,
                        "subject": subject,
                        "description": query.strip(),
                    },
                }

            wants_list_tickets = bool(
                re.search(r"\b(list|show|check|view|my)\b.*\btickets?\b", lower)
                or ("ticket" in lower and "policy" not in lower and "how" not in lower)
            )
            if wants_list_tickets:
                emp_id = self._extract_employee_id(query, active_employee_id)
                return {
                    "type": "tool",
                    "tool": "list_it_tickets",
                    "arguments": {"employee_id": emp_id},
                }

            wants_leave_balance = bool(
                ("leave" in lower or "pto" in lower or "days" in lower)
                and any(k in lower for k in ("left", "remaining", "balance", "have", "my "))
                and (EMPLOYEE_ID_RE.search(query) or active_employee_id)
                and "policy" not in lower
            )
            if wants_leave_balance:
                emp_id = self._extract_employee_id(query, active_employee_id)
                return {
                    "type": "tool",
                    "tool": "get_leave_balance",
                    "arguments": {"employee_id": emp_id},
                }

            wants_profile = bool(
                any(k in lower for k in ("profile", "department", "role", "who is", "manager"))
                and (EMPLOYEE_ID_RE.search(query) or active_employee_id)
                and "policy" not in lower
            )
            if wants_profile:
                emp_id = self._extract_employee_id(query, active_employee_id)
                return {
                    "type": "tool",
                    "tool": "get_employee_profile",
                    "arguments": {
                        "employee_id": emp_id,
                        "requester_id": active_employee_id,
                    },
                }

            return {
                "type": "tool",
                "tool": "rag_search",
                "arguments": {"query": query},
            }

        # Step >= 2: synthesize grounded final answer from observations
        if len(observations) == 1 and "policy" in lower and observations[0]["tool"] != "rag_search":
            return {"type": "tool", "tool": "rag_search", "arguments": {"query": query}}

        return self._synthesize(observations)

    @staticmethod
    def _synthesize(observations: list[dict[str, Any]]) -> dict[str, Any]:
        parts: list[str] = []
        citations: list[str] = []

        for obs in observations:
            tool = obs["tool"]
            result = obs["result"]
            if tool == "rag_search":
                parts.append(result["answer"])
                citations.extend(result.get("citations", []))
                continue

            if result.get("isError"):
                parts.append(result["structuredContent"].get("error", "Tool execution failed."))
                continue

            data = result["structuredContent"]
            if tool == "get_leave_balance":
                parts.append(
                    f"Employee {data['employee_id']} ({data['full_name']}) has "
                    f"{data['total_remaining']} total leave days remaining: "
                    f"{data['annual_remaining']} annual, {data['sick_remaining']} sick, "
                    f"and {data['casual_remaining']} casual days."
                )
            elif tool == "get_employee_profile":
                parts.append(
                    f"{data['full_name']} ({data['employee_id']}) is a {data['role']} in "
                    f"{data['department']} (Work email: {data['work_email']})."
                )
            elif tool == "create_it_ticket":
                parts.append(
                    f"Created IT ticket {data['ticket_id']} for {data['employee_id']} "
                    f"[{data['category']} / {data['priority']}]: {data['subject']} (Status: {data['status']})."
                )
            elif tool == "list_it_tickets":
                tickets = data.get("tickets", [])
                if not tickets:
                    parts.append("No IT tickets were found for that employee.")
                else:
                    summary = "; ".join(
                        f"{t['ticket_id']} ({t['status']}, {t['priority']}): {t['subject']}"
                        for t in tickets[:5]
                    )
                    parts.append(f"Found {len(tickets)} IT ticket(s): {summary}")

        return {"type": "final", "answer": "\n\n".join(parts), "citations": citations}


class OptionalLLMPlanner:
    """Optional OpenAI/Gemini planner wrapping DeterministicPlanner with safe offline fallback."""

    def __init__(self, fallback: DeterministicPlanner | None = None) -> None:
        self.fallback = fallback or DeterministicPlanner()
        self.openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    @property
    def has_key(self) -> bool:
        return bool(self.openai_key or self.gemini_key)

    def next_action(
        self,
        step: int,
        query: str,
        active_employee_id: str | None,
        observations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        # Only invoke external LLM when configured and not during synthetic unit tests.
        if not self.has_key or os.getenv("DISABLE_EXTERNAL_LLM", "0") == "1":
            return self.fallback.next_action(step, query, active_employee_id, observations)

        try:
            return self._call_llm(step, query, active_employee_id, observations)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log_event(logger, "agent.llm.fallback", errorType=type(exc).__name__)
            return self.fallback.next_action(step, query, active_employee_id, observations)

    def _call_llm(
        self,
        step: int,
        query: str,
        active_employee_id: str | None,
        observations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        system_prompt = (
            "You are GoAified HR/IT Helpdesk planner. Output strict JSON only: "
            '{"type":"tool","tool":"rag_search|get_employee_profile|get_leave_balance|list_it_tickets|create_it_ticket","arguments":{...}} '
            'or {"type":"final","answer":"...","citations":[]}.'
        )
        user_payload = json.dumps(
            {
                "step": step,
                "query": query,
                "active_employee_id": active_employee_id,
                "observations": observations,
            }
        )
        if self.openai_key:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.openai_key}"},
                json={
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_payload},
                    ],
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                },
                timeout=8.0,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return json.loads(content)

        # Gemini generateContent fallback when GEMINI_API_KEY is configured.
        model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        resp = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": self.gemini_key},
            json={
                "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_payload}"}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
            },
            timeout=8.0,
        )
        resp.raise_for_status()
        content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(content)


class HelpdeskAgent:
    """Bounded ReAct / tool-calling agent combining RAG, MCP tools, and safety guardrails."""

    def __init__(
        self,
        rag: PolicyRAGEngine,
        mcp: MCPServer,
        max_steps: int = 5,
        planner: Planner | None = None,
    ) -> None:
        self.rag = rag
        self.mcp = mcp
        self.max_steps = max(1, max_steps)
        if planner is not None:
            self.planner = planner
            self._mode = "custom"
        else:
            llm_planner = OptionalLLMPlanner()
            self.planner = llm_planner
            self._mode = "llm" if llm_planner.has_key else "deterministic"

    def run(self, query: str, active_employee_id: str | None = None) -> AgentResponse:
        """Execute guardrails and bounded ReAct loop for a single user turn."""
        decision = evaluate_input(query, active_employee_id=active_employee_id)
        if not decision.allowed:
            return AgentResponse(
                answer=decision.refusal_message or "Request blocked by guardrails.",
                blocked=True,
                block_reason=decision.reason,
                steps_taken=0,
                mode=self._mode,
            )

        observations: list[dict[str, Any]] = []
        trace: list[dict[str, Any]] = []
        steps_taken = 0

        for step in range(1, self.max_steps + 1):
            action = self.planner.next_action(step, query, active_employee_id, observations)
            action_type = action.get("type")

            if action_type == "final":
                raw_answer = str(action.get("answer", "")).strip()
                citations = [str(c) for c in action.get("citations", [])]
                safe_answer = redact_pii(raw_answer)
                log_event(logger, "agent.run.complete", steps=steps_taken, tools=len(trace))
                return AgentResponse(
                    answer=safe_answer,
                    citations=citations,
                    tool_calls=trace,
                    blocked=False,
                    steps_taken=steps_taken,
                    step_limit_reached=False,
                    mode=self._mode,
                )

            if action_type == "tool":
                steps_taken += 1
                tool_name = str(action.get("tool", ""))
                tool_args = dict(action.get("arguments") or {})

                if tool_name == "rag_search":
                    rag_res = self.rag.answer_policy_query(str(tool_args.get("query", query)))
                    obs_payload = {
                        "grounded": rag_res.grounded,
                        "answer": rag_res.answer,
                        "citations": rag_res.citations,
                    }
                    observations.append({"tool": "rag_search", "result": obs_payload})
                    trace.append(
                        {
                            "step": step,
                            "tool": "rag_search",
                            "arguments": tool_args,
                            "output": {"grounded": rag_res.grounded, "citations": rag_res.citations},
                        }
                    )
                else:
                    try:
                        mcp_res = self.mcp.call_tool(tool_name, tool_args)
                    except KeyError as exc:
                        mcp_res = {
                            "isError": True,
                            "structuredContent": {"error": str(exc)},
                        }
                    observations.append({"tool": tool_name, "result": mcp_res})
                    safe_output_str = redact_pii(json.dumps(mcp_res.get("structuredContent", {})))
                    trace.append(
                        {
                            "step": step,
                            "tool": tool_name,
                            "arguments": tool_args,
                            "output": json.loads(safe_output_str),
                        }
                    )

        # Max steps exhausted without returning final action.
        synthesized = DeterministicPlanner._synthesize(observations)
        safe_answer = redact_pii(
            synthesized["answer"]
            or "Reached maximum reasoning steps without completing the request."
        )
        log_event(logger, "agent.run.max_steps", steps=steps_taken)
        return AgentResponse(
            answer=safe_answer,
            citations=synthesized.get("citations", []),
            tool_calls=trace,
            blocked=False,
            steps_taken=steps_taken,
            step_limit_reached=True,
            mode=self._mode,
        )
