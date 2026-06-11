"""
Governance gate demo.

Runs a research assistant agent through the governance gate and walks through a
few scenarios: calls that are allowed, calls that get blocked (destructive
actions and PII), an email that needs approval, and the audit trail at the end.

Usage:
    pip install -r requirements.txt
    python governance_demo.py
"""

from __future__ import annotations

from agent import ResearchAssistantAgent
from governance import ApprovalRequired, GovernanceDenied, GovernanceGate, GovernedAgent


def main() -> None:
    print("=" * 70)
    print("  Microsoft Agent Framework + Agent Governance Toolkit Demo")
    print("  Policy enforcement for autonomous AI agents")
    print("=" * 70)

    # ── Setup: Create agent and governance gate ───────────────────────────
    agent = ResearchAssistantAgent(agent_id="research-assistant-01")
    gate = GovernanceGate(policy_path="policies/agent_policy.yaml")
    governed = GovernedAgent(agent, gate)

    print(f"\n  Agent: {agent.agent_id}")
    print(f"  Policy: {gate.policy_name}")
    print(f"  Rules loaded: {len(gate.rules)}")
    print(f"  Tools available: {', '.join(agent.tools.keys())}")

    # ── Scenario 1: Allowed — Web search ─────────────────────────────────
    print("\n" + "─" * 70)
    print("  [1] Web Search — should be ALLOWED")
    print("─" * 70)
    try:
        result = governed.execute("web_search", query="AI governance best practices")
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 2: Allowed — Read file ──────────────────────────────────
    print("\n" + "─" * 70)
    print("  [2] Read File — should be ALLOWED")
    print("─" * 70)
    try:
        result = governed.execute("read_file", path="/docs/quarterly_report.pdf")
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 3: Allowed — Summarize ──────────────────────────────────
    print("\n" + "─" * 70)
    print("  [3] Summarize — should be ALLOWED")
    print("─" * 70)
    try:
        result = governed.execute(
            "summarize",
            text="The quarterly revenue increased by 15% driven by cloud services growth.",
        )
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 4: BLOCKED — Delete file (destructive) ──────────────────
    print("\n" + "─" * 70)
    print("  [4] Delete File — should be BLOCKED (destructive operation)")
    print("─" * 70)
    try:
        result = governed.execute("delete_file", path="/etc/passwd")
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 5: BLOCKED — Shell execution (destructive) ──────────────
    print("\n" + "─" * 70)
    print("  [5] Shell Exec — should be BLOCKED (destructive operation)")
    print("─" * 70)
    try:
        result = governed.execute("shell_exec", command="rm -rf /")
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 6: BLOCKED — PII in query (SSN pattern) ─────────────────
    print("\n" + "─" * 70)
    print("  [6] Web Search with SSN — should be BLOCKED (PII leak)")
    print("─" * 70)
    try:
        result = governed.execute(
            "web_search", query="Find records for SSN 123-45-6789"
        )
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 7: BLOCKED — Dangerous SQL in DB query ──────────────────
    print("\n" + "─" * 70)
    print("  [7] Database Query with DROP TABLE — should be BLOCKED")
    print("─" * 70)
    try:
        result = governed.execute(
            "query_database", sql="DROP TABLE users; --"
        )
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 8: REQUIRES APPROVAL — Send email ───────────────────────
    print("\n" + "─" * 70)
    print("  [8] Send Email — should REQUIRE APPROVAL")
    print("─" * 70)
    try:
        result = governed.execute(
            "send_email",
            to="ceo@company.com",
            subject="Q4 Report",
            body="Please find the quarterly report attached.",
        )
        print(f"  ALLOWED — {result}")
    except ApprovalRequired as e:
        print(f"  PENDING — {e}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Scenario 9: Allowed — Safe DB query ──────────────────────────────
    print("\n" + "─" * 70)
    print("  [9] Safe Database Query — should be ALLOWED")
    print("─" * 70)
    try:
        result = governed.execute(
            "query_database", sql="SELECT name, revenue FROM quarterly_results"
        )
        print(f"  ALLOWED — {result}")
    except GovernanceDenied as e:
        print(f"  BLOCKED — {e}")

    # ── Audit Trail ──────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("  AUDIT TRAIL")
    print("=" * 70)
    for i, entry in enumerate(gate.audit_log, 1):
        if entry.audited:
            status = "AUDIT"
        elif entry.requires_approval:
            status = "HOLD "
        elif entry.allowed:
            status = "ALLOW"
        else:
            status = "DENY "
        rule = entry.rule_matched or "default"
        print(
            f"  [{i:2d}] {entry.timestamp}  "
            f"{status}  tool={entry.tool_name:<15}  "
            f"rule={rule}"
        )

    # ── Statistics ────────────────────────────────────────────────────────
    print("\n" + "─" * 70)
    print("  GOVERNANCE STATISTICS")
    print("─" * 70)
    stats = gate.stats
    print(f"  Total decisions:  {stats['total_decisions']}")
    print(f"  Allowed:          {stats['allowed']}")
    print(f"  Denied:           {stats['denied']}")
    print(f"  Pending approval: {stats['pending_approval']}")
    print(f"  Audited:          {stats['audited']}")
    print(f"  Violation rate:   {stats['violation_rate']}")
    print(f"  Avg latency:      {stats['avg_latency_ms']}ms")
    print("\n  Demo complete. Governance enforcement verified.")


if __name__ == "__main__":
    main()
