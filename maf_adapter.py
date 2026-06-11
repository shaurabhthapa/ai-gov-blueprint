"""
A small MAF-style middleware pipeline.

This is the wiring that lets you drop the governance checks into an agent as
middleware:

    kernel = AgentKernel()
    kernel.add_agent_middleware(AuditTrailMiddleware())          # outermost
    kernel.add_agent_middleware(GovernancePolicyMiddleware(...)) # policy
    kernel.add_function_middleware(CapabilityGuardMiddleware(...)) # tool guard

Think of it like an onion. The agent middleware wrap the function middleware,
which wrap the actual tool call. Any layer can stop the whole thing by raising
MiddlewareTermination, and nothing past it runs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from agent import AgentActivity, ResearchAssistantAgent
from policy_schema import PolicyAction, PolicyDocument


class MiddlewareTermination(Exception):
    """Raised by a middleware to stop the pipeline before tool execution."""

    def __init__(self, middleware: str, reason: str):
        self.middleware = middleware
        self.reason = reason
        super().__init__(f"[{middleware}] {reason}")


@dataclass
class InvocationContext:
    """State carried through the middleware pipeline for one invocation."""

    activity: AgentActivity
    agent_name: str
    result: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


# A pipeline step: receives the context, returns the (possibly mutated) context.
Next = Callable[[InvocationContext], Awaitable[InvocationContext]]


class Middleware:
    """Base class for both agent- and function-level middleware."""

    async def process(self, ctx: InvocationContext, call_next: Next) -> InvocationContext:
        return await call_next(ctx)


# ── Agent-level middleware ────────────────────────────────────────────────


class AuditTrailMiddleware(Middleware):
    """Outermost middleware. Logs every invocation and how it turned out."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    async def process(self, ctx: InvocationContext, call_next: Next) -> InvocationContext:
        start = time.perf_counter()
        base = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "agent": ctx.agent_name,
            "action": ctx.activity.action_type,
        }
        try:
            result = await call_next(ctx)
            self.entries.append(
                {
                    **base,
                    "outcome": "allowed",
                    "rule": ctx.metadata.get("rule", "default"),
                    "latency_ms": round((time.perf_counter() - start) * 1000, 3),
                }
            )
            return result
        except MiddlewareTermination as exc:
            self.entries.append(
                {
                    **base,
                    "outcome": "blocked",
                    "rule": f"{exc.middleware}",
                    "latency_ms": round((time.perf_counter() - start) * 1000, 3),
                }
            )
            raise

    def get_recent_entries(self, limit: int = 10) -> list[dict[str, Any]]:
        return self.entries[-limit:]


class GovernancePolicyMiddleware(Middleware):
    """Evaluates typed PolicyDocument rules against the activity's input text."""

    def __init__(self, policies: list[PolicyDocument]):
        self.policies = policies

    async def process(self, ctx: InvocationContext, call_next: Next) -> InvocationContext:
        context = {
            "input_text": ctx.activity.input_text,
            "action.type": ctx.activity.action_type,
        }
        for policy in self.policies:
            for rule in policy.sorted_rules():
                if not rule.condition.evaluate(context):
                    continue

                if rule.action is PolicyAction.DENY:
                    raise MiddlewareTermination("GovernancePolicy", rule.message or rule.name)

                if rule.action is PolicyAction.REQUIRE_APPROVAL:
                    raise MiddlewareTermination(
                        "GovernancePolicy",
                        f"{rule.message or rule.name} (approvers: {rule.approvers})",
                    )

                if rule.action is PolicyAction.AUDIT:
                    ctx.metadata["rule"] = rule.name
                    ctx.metadata["audited"] = True
                    continue  # log and keep evaluating

                if rule.action is PolicyAction.ALLOW:
                    ctx.metadata["rule"] = rule.name
                    break
        return await call_next(ctx)


# ── Function-level middleware ─────────────────────────────────────────────


class CapabilityGuardMiddleware(Middleware):
    """Restricts which tools an agent may call based on an allowlist (role)."""

    def __init__(self, allowed_tools: list[str]):
        self.allowed_tools = set(allowed_tools)

    async def process(self, ctx: InvocationContext, call_next: Next) -> InvocationContext:
        # A "chat" activity is an LLM message, not a tool call, so skip the guard.
        if ctx.activity.action_type != "chat":
            if ctx.activity.action_type not in self.allowed_tools:
                raise MiddlewareTermination(
                    "CapabilityGuard",
                    f"Tool '{ctx.activity.action_type}' not permitted for this role",
                )
        return await call_next(ctx)


class RogueDetectionMiddleware(Middleware):
    """Flags when the same sensitive tool gets hammered in a short window."""

    def __init__(self, window_seconds: float = 5.0, max_repeats: int = 3):
        self.window_seconds = window_seconds
        self.max_repeats = max_repeats
        self._history: dict[str, list[float]] = {}

    async def process(self, ctx: InvocationContext, call_next: Next) -> InvocationContext:
        now = time.time()
        key = f"{ctx.agent_name}:{ctx.activity.action_type}"
        recent = [t for t in self._history.get(key, []) if now - t < self.window_seconds]
        recent.append(now)
        self._history[key] = recent
        if len(recent) > self.max_repeats:
            raise MiddlewareTermination(
                "RogueDetection",
                f"Anomalous burst: '{ctx.activity.action_type}' called "
                f"{len(recent)}x in {self.window_seconds}s",
            )
        return await call_next(ctx)


# ── Kernel + Agent ────────────────────────────────────────────────────────


class AgentKernel:
    """MAF-style kernel that composes agent- and function-level middleware."""

    def __init__(self) -> None:
        self._agent_middleware: list[Middleware] = []
        self._function_middleware: list[Middleware] = []

    def add_agent_middleware(self, middleware: Middleware) -> None:
        self._agent_middleware.append(middleware)

    def add_function_middleware(self, middleware: Middleware) -> None:
        self._function_middleware.append(middleware)

    async def invoke(self, activity: AgentActivity, agent_name: str, executor: Next) -> InvocationContext:
        ctx = InvocationContext(activity=activity, agent_name=agent_name)

        # Wrap from the inside out: agent middleware end up outside the function
        # middleware, which end up outside the executor.
        chain: Next = executor
        for mw in reversed(self._agent_middleware + self._function_middleware):
            chain = self._wrap(mw, chain)
        return await chain(ctx)

    @staticmethod
    def _wrap(middleware: Middleware, call_next: Next) -> Next:
        async def step(ctx: InvocationContext) -> InvocationContext:
            return await middleware.process(ctx, call_next)

        return step


class Agent:
    """A governed MAF agent backed by the research assistant's tools."""

    def __init__(self, name: str, instructions: str, kernel: AgentKernel):
        self.name = name
        self.instructions = instructions
        self.kernel = kernel
        self._backend = ResearchAssistantAgent(agent_id=name)

    async def invoke(self, message: str) -> Any:
        """Send a chat message (scanned for prompt injection)."""
        activity = AgentActivity(
            tool_name="chat", arguments={"message": message}, agent_id=self.name
        )
        return await self._run(activity)

    async def invoke_tool(self, tool_name: str, **kwargs: Any) -> Any:
        """Invoke a named tool through the governance pipeline."""
        activity = self._backend.create_activity(tool_name, **kwargs)
        return await self._run(activity)

    async def _run(self, activity: AgentActivity) -> Any:
        async def executor(ctx: InvocationContext) -> InvocationContext:
            if ctx.activity.action_type == "chat":
                ctx.result = {"reply": f"[{self.name}] handled: {ctx.activity.input_text[:60]}"}
            else:
                ctx.result = self._backend.execute_tool(ctx.activity)
            return ctx

        ctx = await self.kernel.invoke(activity, self.name, executor)
        return ctx.result
