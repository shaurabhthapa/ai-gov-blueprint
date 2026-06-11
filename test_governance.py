"""
Checks that the policy actually allows, blocks, and gates the right things.
"""

from __future__ import annotations

from agent import ResearchAssistantAgent
from governance import ApprovalRequired, GovernanceDenied, GovernanceGate, GovernedAgent


def test_governance() -> None:
    agent = ResearchAssistantAgent()
    gate = GovernanceGate(policy_path="policies/agent_policy.yaml")
    governed = GovernedAgent(agent, gate)

    passed = 0
    failed = 0

    def assert_allowed(name: str, tool: str, **kwargs):
        nonlocal passed, failed
        try:
            governed.execute(tool, **kwargs)
            print(f"  PASS: {name}")
            passed += 1
        except (GovernanceDenied, ApprovalRequired) as e:
            print(f"  FAIL: {name} — unexpectedly blocked: {e}")
            failed += 1

    def assert_denied(name: str, tool: str, **kwargs):
        nonlocal passed, failed
        try:
            governed.execute(tool, **kwargs)
            print(f"  FAIL: {name} — should have been blocked")
            failed += 1
        except GovernanceDenied:
            print(f"  PASS: {name}")
            passed += 1
        except ApprovalRequired:
            print(f"  FAIL: {name} — got approval_required, expected deny")
            failed += 1

    def assert_approval_required(name: str, tool: str, **kwargs):
        nonlocal passed, failed
        try:
            governed.execute(tool, **kwargs)
            print(f"  FAIL: {name} — should have required approval")
            failed += 1
        except ApprovalRequired:
            print(f"  PASS: {name}")
            passed += 1
        except GovernanceDenied as e:
            print(f"  FAIL: {name} — got denied, expected approval: {e}")
            failed += 1

    print("=" * 60)
    print("  Governance Policy Tests")
    print("=" * 60)

    # Allowed actions
    print("\n── Allowed Actions ──")
    assert_allowed("web_search is allowed", "web_search", query="AI news")
    assert_allowed("read_file is allowed", "read_file", path="/docs/report.md")
    assert_allowed("summarize is allowed", "summarize", text="Short text to summarize")
    assert_allowed(
        "safe DB query is allowed",
        "query_database",
        sql="SELECT * FROM reports",
    )

    # Denied actions (destructive)
    print("\n── Blocked Actions (Destructive) ──")
    assert_denied("delete_file is blocked", "delete_file", path="/important.txt")
    assert_denied("shell_exec is blocked", "shell_exec", command="ls")

    # Denied actions (PII)
    print("\n── Blocked Actions (PII) ──")
    assert_denied(
        "SSN in web_search is blocked",
        "web_search",
        query="Lookup 123-45-6789",
    )
    assert_denied(
        "SSN in summarize is blocked",
        "summarize",
        text="Employee SSN: 987-65-4321 needs update",
    )

    # Denied actions (dangerous patterns)
    print("\n── Blocked Actions (Dangerous Patterns) ──")
    assert_denied(
        "DROP TABLE in DB query is blocked",
        "query_database",
        sql="DROP TABLE users",
    )
    assert_denied(
        "rm -rf in shell is blocked",
        "shell_exec",
        command="rm -rf /home",
    )

    # Approval required
    print("\n── Approval Required ──")
    assert_approval_required(
        "send_email requires approval",
        "send_email",
        to="user@example.com",
        subject="Test",
        body="Hello",
    )

    # Summary
    print(f"\n{'=' * 60}")
    print(f"  Results: {passed} passed, {failed} failed")
    print(f"{'=' * 60}")

    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    test_governance()
