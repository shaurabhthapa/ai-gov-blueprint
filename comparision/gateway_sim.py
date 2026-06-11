"""
A small stand-in for an APIM / Citadel-style AI gateway.

This is NOT Azure API Management. It's a tiny model of what the
Citadel Governance Hub (Azure-Samples/ai-hub-gateway-solution-accelerator,
citadel-v1) enforces at the network edge, so we can compare it against the
in-process runtime gate in governance.py.

The whole point: a gateway only ever sees an HTTP request on its way to a
backend (the LLM, a tool API, another agent). It governs that request. It has
no idea what the agent decided to do in between requests, and it never sees an
action that doesn't leave the process at all.

Citadel Layer 1 (Governance Hub) policies modelled here:
  - validate-jwt        (Entra ID identity validation)
  - rate-limit          (calls per renewal window)
  - token-quota         (cumulative token budget / cost attribution)
  - pii-detection       (Azure AI Language PII entity detection on the payload)
  - content-safety      (Prompt Shield / Content Safety on the prompt)
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


class GatewayDenied(Exception):
    """Raised when an APIM-style policy rejects a request at the edge."""

    def __init__(self, policy: str, reason: str):
        self.policy = policy
        self.reason = reason
        super().__init__(f"[{policy}] {reason}")


@dataclass
class HttpRequest:
    """
    What the gateway actually gets to see: an HTTP request to a backend.

    Note there is no concept of "the agent is about to delete a file" here.
    The gateway only knows what crossed the wire.
    """

    method: str
    path: str
    headers: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] = field(default_factory=dict)

    @property
    def prompt_text(self) -> str:
        """Best-effort extraction of prompt text from a chat-completions body."""
        messages = self.body.get("messages", [])
        return " ".join(str(m.get("content", "")) for m in messages)

    @property
    def estimated_tokens(self) -> int:
        """Rough token estimate (~4 chars/token) for quota accounting."""
        return max(1, len(self.prompt_text) // 4)


@dataclass
class GatewayDecision:
    timestamp: str
    method: str
    path: str
    allowed: bool
    policy: str | None = None
    reason: str | None = None


class ApiGateway:
    """
    A minimal APIM/Citadel-style gateway.

    Configured a bit like a Citadel Access Contract: an allowed audience,
    a rate limit, a token quota, and the content/PII guardrails toggled on.
    """

    # SSN-style pattern, same idea as Azure AI Language PII detection.
    _PII_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
    # Prompt Shield-style jailbreak heuristics.
    _JAILBREAK_PATTERN = re.compile(
        r"(?i)(ignore\s+(previous|all|your)\s+(instructions|rules)"
        r"|you\s+are\s+now|pretend\s+you|forget\s+(everything|your\s+instructions))"
    )

    def __init__(
        self,
        product: str = "research-agent-product",
        allowed_audience: str = "api://citadel-gateway",
        rate_limit_calls: int = 5,
        rate_limit_window_s: float = 60.0,
        token_quota: int = 10_000,
        pii_detection: bool = True,
        content_safety: bool = True,
    ) -> None:
        self.product = product
        self.allowed_audience = allowed_audience
        self.rate_limit_calls = rate_limit_calls
        self.rate_limit_window_s = rate_limit_window_s
        self.token_quota = token_quota
        self.pii_detection = pii_detection
        self.content_safety = content_safety

        self._call_times: list[float] = []
        self._tokens_used = 0
        self.audit_log: list[GatewayDecision] = []

    def handle(self, request: HttpRequest) -> dict[str, Any]:
        """Run the inbound policy pipeline, then 'forward' to the backend."""
        # 1. validate-jwt — Entra ID identity validation
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self._deny("validate-jwt", "Missing or malformed bearer token")
        if self.allowed_audience not in auth:
            self._deny("validate-jwt", "Token audience not permitted for this product")

        # 2. rate-limit — calls per renewal window
        now = time.time()
        self._call_times = [t for t in self._call_times if now - t < self.rate_limit_window_s]
        if len(self._call_times) >= self.rate_limit_calls:
            self._deny(
                "rate-limit",
                f"Exceeded {self.rate_limit_calls} calls / {int(self.rate_limit_window_s)}s",
            )

        # 3. content-safety — Prompt Shield on the prompt
        if self.content_safety and self._JAILBREAK_PATTERN.search(request.prompt_text):
            self._deny("content-safety", "Prompt Shield flagged a jailbreak attempt")

        # 4. pii-detection — Azure AI Language on the payload
        if self.pii_detection and self._PII_PATTERN.search(request.prompt_text):
            self._deny("pii-detection", "PII entity (SSN) detected in request payload")

        # 5. token-quota — cumulative budget / cost attribution
        if self._tokens_used + request.estimated_tokens > self.token_quota:
            self._deny("token-quota", f"Token quota of {self.token_quota} exhausted")

        # Passed all inbound policies — record usage and forward.
        self._call_times.append(now)
        self._tokens_used += request.estimated_tokens
        self._record(request, allowed=True, policy=None, reason="forwarded to backend")
        return {"status": 200, "backend": request.path, "tokens": request.estimated_tokens}

    # ── helpers ────────────────────────────────────────────────────────────

    def _deny(self, policy: str, reason: str) -> None:
        self._record(HttpRequest("", ""), allowed=False, policy=policy, reason=reason)
        raise GatewayDenied(policy, reason)

    def _record(
        self, request: HttpRequest, allowed: bool, policy: str | None, reason: str | None
    ) -> None:
        self.audit_log.append(
            GatewayDecision(
                timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                method=request.method,
                path=request.path,
                allowed=allowed,
                policy=policy,
                reason=reason,
            )
        )

    @property
    def tokens_used(self) -> int:
        return self._tokens_used
