"""The Claude connection a tool call is running for (api/mcp_routes.py), or None for the agent's own
chat and routine runs. Set per /mcp request; tasks started inside copy it."""
from contextvars import ContextVar

MCP_CONNECTION: ContextVar[str | None] = ContextVar("mcp_connection", default=None)
