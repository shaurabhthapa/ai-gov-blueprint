"""
Policy objects you can build in Python.

There are two ways to express a policy in this repo, on purpose:

  - governance.py loads rules from YAML and matches them with a small string
    parser. That's what governance_demo.py and the tests use.
  - This module builds the same kind of rules as typed objects in code. That's
    what the MAF middleware demo (maf_middleware_demo.py) uses.

They don't share an engine; each demo shows a different authoring style. These
classes back the in-code style.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PolicyAction(str, Enum):
    """What to do when a rule matches."""

    ALLOW = "allow"
    DENY = "deny"
    AUDIT = "audit"
    REQUIRE_APPROVAL = "require_approval"


class PolicyOperator(str, Enum):
    """How a condition compares a field to its value."""

    MATCHES = "matches"   # regex search
    EQUALS = "equals"     # exact string equality
    IN = "in"             # membership in a list


@dataclass
class PolicyCondition:
    """A single field/operator/value test against an activity."""

    field: str
    operator: PolicyOperator
    value: Any

    def evaluate(self, context: dict[str, Any]) -> bool:
        actual = context.get(self.field, "")
        if self.operator is PolicyOperator.MATCHES:
            return bool(re.search(str(self.value), str(actual)))
        if self.operator is PolicyOperator.EQUALS:
            return str(actual) == str(self.value)
        if self.operator is PolicyOperator.IN:
            return actual in self.value
        return False


@dataclass
class PolicyRule:
    """A named rule: when `condition` matches, apply `action`."""

    name: str
    condition: PolicyCondition
    action: PolicyAction
    message: str = ""
    priority: int = 0
    approvers: list[str] = field(default_factory=list)


@dataclass
class PolicyDefaults:
    """Fallback action when no rule matches."""

    action: PolicyAction = PolicyAction.ALLOW


@dataclass
class PolicyDocument:
    """A complete, versioned governance policy."""

    name: str
    version: str = "1.0"
    description: str = ""
    defaults: PolicyDefaults = field(default_factory=PolicyDefaults)
    rules: list[PolicyRule] = field(default_factory=list)

    def sorted_rules(self) -> list[PolicyRule]:
        """Rules ordered by priority (highest first)."""
        return sorted(self.rules, key=lambda r: r.priority, reverse=True)
