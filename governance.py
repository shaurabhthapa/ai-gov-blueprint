"""
The governance gate.

Every tool call goes through here first. The gate checks the call against the
rules loaded from the YAML policy and blocks anything that isn't allowed before
the tool runs. Decisions are deterministic and written to an audit log.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from agent import AgentActivity, ResearchAssistantAgent


class GovernanceDenied(Exception):
    """Raised when a tool call is blocked by governance policy."""

    def __init__(self, rule_name: str, description: str):
        self.rule_name = rule_name
        self.description = description
        super().__init__(
            f"Action denied by policy rule '{rule_name}': {description}"
        )


class ApprovalRequired(Exception):
    """Raised when a tool call requires human approval."""

    def __init__(self, rule_name: str, approvers: list[str]):
        self.rule_name = rule_name
        self.approvers = approvers
        super().__init__(
            f"Action requires approval from {approvers} (rule: '{rule_name}')"
        )


@dataclass
class GovernanceDecision:
    """Record of a governance evaluation."""

    timestamp: str
    agent_id: str
    tool_name: str
    allowed: bool
    rule_matched: str | None = None
    reason: str | None = None
    latency_ms: float = 0.0
    audited: bool = False
    requires_approval: bool = False


@dataclass
class PolicyRule:
    """A parsed policy rule."""

    name: str
    condition: str
    action: str  # "deny", "allow", "audit", "require_approval"
    description: str = ""
    priority: int = 0
    approvers: list[str] = field(default_factory=list)
    rate_limit: dict[str, Any] | None = None


class GovernanceGate:
    """
    Loads a YAML policy and decides what each tool call is allowed to do.

    Call evaluate() for every action. It checks the rules in priority order and
    either lets the call through, blocks it, asks for approval, or just logs it.
    Every decision lands in the audit log.
    """

    def __init__(self, policy_path: str | Path):
        self.policy_path = Path(policy_path)
        self.rules: list[PolicyRule] = []
        self.audit_log: list[GovernanceDecision] = []
        self._call_counts: dict[str, list[float]] = {}
        self._load_policy()

    def _load_policy(self) -> None:
        """Load and parse the YAML governance policy."""
        with open(self.policy_path) as f:
            doc = yaml.safe_load(f)

        self.policy_name = doc.get("name", "unnamed")
        self.default_action = doc.get("default_action", "deny")

        for rule_data in doc.get("rules", []):
            rule = PolicyRule(
                name=rule_data["name"],
                condition=rule_data["condition"],
                action=rule_data["action"],
                description=rule_data.get("description", ""),
                priority=rule_data.get("priority", 0),
                approvers=rule_data.get("approvers", []),
                rate_limit=rule_data.get("rate_limit"),
            )
            self.rules.append(rule)

        # Sort by priority (highest first)
        self.rules.sort(key=lambda r: r.priority, reverse=True)

    def evaluate(self, activity: AgentActivity) -> GovernanceDecision:
        """
        Evaluate an agent activity against the governance policy.

        Returns a GovernanceDecision. If denied, raises GovernanceDenied.
        """
        start = time.perf_counter()

        for rule in self.rules:
            if self._matches(rule, activity):
                latency = (time.perf_counter() - start) * 1000

                if rule.action == "deny":
                    decision = GovernanceDecision(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        agent_id=activity.agent_id,
                        tool_name=activity.tool_name,
                        allowed=False,
                        rule_matched=rule.name,
                        reason=rule.description,
                        latency_ms=latency,
                    )
                    self.audit_log.append(decision)
                    raise GovernanceDenied(rule.name, rule.description)

                elif rule.action == "require_approval":
                    decision = GovernanceDecision(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        agent_id=activity.agent_id,
                        tool_name=activity.tool_name,
                        allowed=False,
                        rule_matched=rule.name,
                        reason=f"Requires approval from {rule.approvers}",
                        latency_ms=latency,
                        requires_approval=True,
                    )
                    self.audit_log.append(decision)
                    raise ApprovalRequired(rule.name, rule.approvers)

                elif rule.action == "audit":
                    # Log the interaction for compliance, but allow it through.
                    decision = GovernanceDecision(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        agent_id=activity.agent_id,
                        tool_name=activity.tool_name,
                        allowed=True,
                        rule_matched=rule.name,
                        reason=rule.description,
                        latency_ms=latency,
                        audited=True,
                    )
                    self.audit_log.append(decision)
                    return decision

                elif rule.action == "allow":
                    # Check rate limits if present
                    if rule.rate_limit:
                        self._check_rate_limit(activity.tool_name, rule)
                    break

        # No rule matched: fall back to the policy's default_action.
        latency = (time.perf_counter() - start) * 1000
        if self.default_action == "deny":
            decision = GovernanceDecision(
                timestamp=datetime.now(timezone.utc).isoformat(),
                agent_id=activity.agent_id,
                tool_name=activity.tool_name,
                allowed=False,
                rule_matched=None,
                reason="No rule matched; default_action is deny",
                latency_ms=latency,
            )
            self.audit_log.append(decision)
            raise GovernanceDenied("default", "No rule matched and default_action is deny")

        decision = GovernanceDecision(
            timestamp=datetime.now(timezone.utc).isoformat(),
            agent_id=activity.agent_id,
            tool_name=activity.tool_name,
            allowed=True,
            rule_matched=None,
            reason="No rule matched; default_action is allow",
            latency_ms=latency,
        )
        self.audit_log.append(decision)
        return decision

    def _matches(self, rule: PolicyRule, activity: AgentActivity) -> bool:
        """Check if a rule condition matches the activity."""
        condition = rule.condition

        # Handle "action.type in [...]" conditions
        if "action.type in" in condition:
            match = re.search(r"\[(.+?)\]", condition)
            if match:
                items = [s.strip().strip("'\"") for s in match.group(1).split(",")]
                return activity.action_type in items

        # Handle "action.type == '...'" conditions
        if "action.type ==" in condition:
            match = re.search(r"==\s*['\"](.+?)['\"]", condition)
            if match:
                return activity.action_type == match.group(1)

        # Handle "input_text matches '...'" conditions
        if "input_text matches" in condition:
            match = re.search(r"matches\s+['\"](.+?)['\"]", condition)
            if match:
                pattern = match.group(1)
                return bool(re.search(pattern, activity.input_text))

        return False

    def _check_rate_limit(self, tool_name: str, rule: PolicyRule) -> None:
        """Enforce rate limiting on a tool."""
        now = time.time()
        window = rule.rate_limit["window_seconds"]
        max_calls = rule.rate_limit["max_calls"]

        if tool_name not in self._call_counts:
            self._call_counts[tool_name] = []

        # Remove expired entries
        self._call_counts[tool_name] = [
            t for t in self._call_counts[tool_name] if now - t < window
        ]

        if len(self._call_counts[tool_name]) >= max_calls:
            raise GovernanceDenied(
                rule.name, f"Rate limit exceeded: {max_calls} calls per {window}s"
            )

        self._call_counts[tool_name].append(now)

    @property
    def stats(self) -> dict[str, Any]:
        """Return governance statistics."""
        total = len(self.audit_log)
        pending = sum(1 for d in self.audit_log if d.requires_approval)
        denied = sum(1 for d in self.audit_log if not d.allowed and not d.requires_approval)
        audited = sum(1 for d in self.audit_log if d.audited)
        allowed = sum(1 for d in self.audit_log if d.allowed)
        avg_latency = (
            sum(d.latency_ms for d in self.audit_log) / total if total else 0
        )
        return {
            "total_decisions": total,
            "allowed": allowed,
            "denied": denied,
            "pending_approval": pending,
            "audited": audited,
            "violation_rate": f"{denied / total:.0%}" if total else "0%",
            "avg_latency_ms": f"{avg_latency:.2f}",
        }


class GovernedAgent:
    """
    Ties a ResearchAssistantAgent together with a GovernanceGate.

    Every tool call runs through the gate first. If the gate says no, the call
    never reaches the tool. This is a real code check, not a prompt instruction.
    """

    def __init__(self, agent: ResearchAssistantAgent, gate: GovernanceGate):
        self.agent = agent
        self.gate = gate

    def execute(self, tool_name: str, **kwargs: Any) -> Any:
        """Run a tool call, but only after the gate approves it."""
        activity = self.agent.create_activity(tool_name, **kwargs)

        # This raises if the policy blocks the call, so we stop here.
        self.gate.evaluate(activity)

        # Got past the gate, so the call is allowed.
        return self.agent.execute_tool(activity)
