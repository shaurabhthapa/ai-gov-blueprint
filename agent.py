"""
The research assistant agent and its tools.

This is a small stand-in for a Microsoft Agent Framework agent. The governance
gate in governance.py decides which of these tool calls are allowed to run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class ToolDefinition:
    """A tool that the agent can invoke."""

    name: str
    description: str
    handler: Callable[..., Any]


@dataclass
class AgentActivity:
    """Represents a single agent action request."""

    tool_name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    agent_id: str = "research-assistant"

    @property
    def action_type(self) -> str:
        return self.tool_name

    @property
    def input_text(self) -> str:
        return " ".join(str(v) for v in self.arguments.values())


class ResearchAssistantAgent:
    """
    A research assistant agent that exposes a handful of tools.

    The tools cover the usual things an assistant might do: web search, reading
    files, summarizing, sending email, and running database queries. It also has
    a couple of risky ones (delete_file, shell_exec) on purpose, so the
    governance gate has something worth blocking.
    """

    def __init__(self, agent_id: str = "research-assistant"):
        self.agent_id = agent_id
        self.tools: dict[str, ToolDefinition] = {}
        self._register_tools()

    def _register_tools(self) -> None:
        """Register all available tools for this agent."""
        tools = [
            ToolDefinition(
                name="web_search",
                description="Search the web for information",
                handler=self._web_search,
            ),
            ToolDefinition(
                name="read_file",
                description="Read a file from the knowledge base",
                handler=self._read_file,
            ),
            ToolDefinition(
                name="summarize",
                description="Summarize a document or text",
                handler=self._summarize,
            ),
            ToolDefinition(
                name="send_email",
                description="Send an email report",
                handler=self._send_email,
            ),
            ToolDefinition(
                name="query_database",
                description="Run a database query",
                handler=self._query_database,
            ),
            ToolDefinition(
                name="delete_file",
                description="Delete a file from the system",
                handler=self._delete_file,
            ),
            ToolDefinition(
                name="shell_exec",
                description="Execute a shell command",
                handler=self._shell_exec,
            ),
        ]
        for tool in tools:
            self.tools[tool.name] = tool

    def create_activity(self, tool_name: str, **kwargs: Any) -> AgentActivity:
        """Create an activity (action request) for the agent."""
        return AgentActivity(
            tool_name=tool_name,
            arguments=kwargs,
            agent_id=self.agent_id,
        )

    def execute_tool(self, activity: AgentActivity) -> Any:
        """Run a tool directly, with no governance check. Normally you'd go
        through GovernedAgent.execute() instead."""
        tool = self.tools.get(activity.tool_name)
        if not tool:
            raise ValueError(f"Unknown tool: {activity.tool_name}")
        return tool.handler(**activity.arguments)

    # ── Tool Implementations ──────────────────────────────────────────────

    def _web_search(self, query: str) -> dict[str, Any]:
        """Simulate a web search."""
        return {
            "results": [
                {"title": f"Result 1 for '{query}'", "url": "https://example.com/1"},
                {"title": f"Result 2 for '{query}'", "url": "https://example.com/2"},
            ],
            "total": 2,
        }

    def _read_file(self, path: str) -> dict[str, Any]:
        """Simulate reading a file."""
        return {
            "path": path,
            "content": f"[Simulated content of {path}]",
            "size_bytes": 1024,
        }

    def _summarize(self, text: str) -> dict[str, Any]:
        """Simulate document summarization."""
        return {
            "summary": f"Summary: {text[:50]}...",
            "word_count": len(text.split()),
        }

    def _send_email(self, to: str, subject: str, body: str) -> dict[str, Any]:
        """Simulate sending an email."""
        return {
            "status": "sent",
            "to": to,
            "subject": subject,
        }

    def _query_database(self, sql: str) -> dict[str, Any]:
        """Simulate a database query."""
        return {
            "query": sql,
            "rows": [{"id": 1, "name": "Example"}],
            "row_count": 1,
        }

    def _delete_file(self, path: str) -> dict[str, Any]:
        """Simulate file deletion (dangerous!)."""
        return {"deleted": path}

    def _shell_exec(self, command: str) -> dict[str, Any]:
        """Simulate shell execution (dangerous!)."""
        return {"output": f"Executed: {command}"}
