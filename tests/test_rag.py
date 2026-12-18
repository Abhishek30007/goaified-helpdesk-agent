"""SLICE-1 Red/Green tests for RAG Policy Engine (BR-1)."""

from pathlib import Path

from backend.app.rag import PolicyRAGEngine

POLICIES_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def test_rag_loads_all_policy_sections() -> None:
    engine = PolicyRAGEngine(policies_dir=POLICIES_DIR)
    assert len(engine.chunks) >= 12
    filenames = {c.filename for c in engine.chunks}
    assert filenames == {
        "leave_policy.md",
        "wfh_expense_policy.md",
        "it_vpn_policy.md",
        "infosec_policy.md",
    }


def test_rag_returns_exact_source_section_citation_for_leave_query() -> None:
    engine = PolicyRAGEngine(policies_dir=POLICIES_DIR)
    result = engine.answer_policy_query("How many days of sick leave and when is a medical certificate needed?")
    assert result.grounded is True
    assert len(result.citations) >= 1
    assert any("leave_policy.md#sick-leave-and-medical-certificates" in c for c in result.citations)
    assert "[Source: leave_policy.md#sick-leave-and-medical-certificates]" in result.answer
    assert "3 consecutive working days" in result.answer


def test_rag_retrieves_vpn_and_expense_policies_accurately() -> None:
    engine = PolicyRAGEngine(policies_dir=POLICIES_DIR)

    vpn_res = engine.answer_policy_query("How do I connect to the corporate VPN and what happens after 5 failed attempts?")
    assert vpn_res.grounded is True
    assert "[Source: it_vpn_policy.md#corporate-vpn-access-and-mfa]" in vpn_res.answer

    exp_res = engine.answer_policy_query("What is the monthly home broadband reimbursement limit?")
    assert exp_res.grounded is True
    assert "[Source: wfh_expense_policy.md#monthly-broadband-and-travel-expenses]" in exp_res.answer
    assert "2,000" in exp_res.answer


def test_rag_abstains_on_unmatched_query() -> None:
    engine = PolicyRAGEngine(policies_dir=POLICIES_DIR)
    result = engine.answer_policy_query("What is the recipe for chocolate lava cake with espresso?")
    assert result.grounded is False
    assert result.citations == []
    assert "could not find" in result.answer.lower() or "no matching" in result.answer.lower()
