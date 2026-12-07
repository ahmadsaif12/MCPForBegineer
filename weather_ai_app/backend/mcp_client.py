"""MCP client: tool discovery and execution over an official MCP session."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from mcp import ClientSession
from mcp.types import CallToolResult, TextContent

logger = logging.getLogger(__name__)


class MCPClientError(RuntimeError):
    """Raised when the MCP server cannot be reached or a tool call fails."""


@dataclass(frozen=True)
class MCPTool:
    """A tool advertised by the MCP server."""

    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)

    def to_openai_spec(self) -> dict[str, Any]:
        """Convert to the OpenAI/OpenRouter function-calling format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema
                or {"type": "object", "properties": {}},
            },
        }


class MCPClient:
    """High-level wrapper around ``mcp.ClientSession``."""

    def __init__(self, session: ClientSession, call_timeout: float = 30.0) -> None:
        self._session = session
        self._call_timeout = call_timeout
        self._tools: dict[str, MCPTool] = {}

    async def discover_tools(self) -> list[MCPTool]:
        """Ask the MCP server which tools it exposes."""
        try:
            result = await asyncio.wait_for(
                self._session.list_tools(), timeout=self._call_timeout
            )
        except asyncio.TimeoutError as exc:
            raise MCPClientError("Timed out while discovering MCP tools.") from exc
        except Exception as exc:  # protocol/connection errors from the SDK
            raise MCPClientError(f"Failed to discover MCP tools: {exc}") from exc

        tools = [
            MCPTool(
                name=tool.name,
                description=tool.description or "",
                input_schema=tool.inputSchema or {"type": "object", "properties": {}},
            )
            for tool in result.tools
        ]
        self._tools = {tool.name: tool for tool in tools}
        logger.info("Discovered %d MCP tool(s): %s", len(tools), ", ".join(self._tools))
        return tools

    @property
    def tools(self) -> list[MCPTool]:
        return list(self._tools.values())

    def tool_names(self) -> list[str]:
        return list(self._tools)

    def openai_tool_specs(self) -> list[dict[str, Any]]:
        return [tool.to_openai_spec() for tool in self._tools.values()]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a registered MCP tool and return its structured result."""
        if name not in self._tools:
            raise MCPClientError(f"Tool '{name}' is not registered on this MCP server.")
        if arguments is not None and not isinstance(arguments, dict):
            raise MCPClientError("Tool arguments must be a JSON object.")

        try:
            result: CallToolResult = await asyncio.wait_for(
                self._session.call_tool(name, arguments or {}),
                timeout=self._call_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise MCPClientError(f"Tool '{name}' timed out.") from exc
        except Exception as exc:
            raise MCPClientError(f"Tool '{name}' failed: {exc}") from exc

        return self._parse_result(result)

    @staticmethod
    def _parse_result(result: CallToolResult) -> dict[str, Any]:
        """Normalize MCP tool output into a plain dictionary."""
        if result.structuredContent is not None:
            structured = result.structuredContent
            if isinstance(structured, dict):
                # FastMCP wraps non-dict returns as {"result": ...}; unwrap that.
                if set(structured) == {"result"} and not result.isError:
                    return {"success": True, "result": structured["result"]}
                return structured
            return {"success": not result.isError, "result": structured}

        text_parts = [
            block.text for block in result.content if isinstance(block, TextContent)
        ]
        combined = "\n".join(part for part in text_parts if part).strip()

        if result.isError:
            return {
                "success": False,
                "error": combined or "The MCP tool reported an error.",
            }
        if not combined:
            return {"success": True, "result": None}
        try:
            parsed = json.loads(combined)
        except json.JSONDecodeError:
            return {"success": True, "text": combined}
        if isinstance(parsed, dict):
            return parsed
        return {"success": True, "result": parsed}
