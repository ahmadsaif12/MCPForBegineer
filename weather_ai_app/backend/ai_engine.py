"""OpenRouter AI engine with OpenAI-compatible tool calling over MCP tools."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from backend.config import Settings
from backend.mcp_client import MCPClient, MCPClientError, MCPTool

logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = 4000
MAX_SESSION_ID_LENGTH = 128
MAX_HISTORY_MESSAGES = 12  # kept per session (user/assistant turns)

SYSTEM_PROMPT = """You are SkyCast, a helpful weather assistant inside a web dashboard.

Rules:
1. For ANY question about real weather (current conditions, forecasts, comparisons,
   temperature, rain, wind, sunrise/sunset, coordinates), you MUST call the appropriate
   weather tool first. Never invent or estimate weather values.
2. Use only the data returned by the tools. Quote temperatures, humidity, wind, etc.
   exactly as returned.
3. If a tool returns an error, explain it briefly and suggest what to fix
   (for example, check the city name). Never pretend the data exists.
4. You may call several tools in one turn (for example, to compare cities).
5. Respect the user's preferred units; pass them to the tool when they differ.
6. For non-weather questions, answer normally without tools.
7. Keep answers concise and readable. Mention city, country and observation time
   when available, but do not re-list every value: the dashboard shows a weather
   card with temperature, feels like, humidity and wind under your reply. Prefer
   1-3 short sentences (or a short bullet list only when comparing several cities)."""

_TEMPERATURE_UNIT = {"metric": "°C", "imperial": "°F", "standard": "K"}
_JSON_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
}


class AIEngineError(RuntimeError):
    """Raised for AI provider/configuration failures (safe to show to users)."""


class AIEngine:
    """Conversation engine that lets an OpenRouter model call MCP weather tools."""

    def __init__(
        self,
        settings: Settings,
        mcp_client: MCPClient,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._mcp = mcp_client
        self._transport = transport  # injectable for tests
        self._history: dict[str, list[dict[str, Any]]] = {}

    # ── Session history ───────────────────────────────────────────

    def reset_session(self, session_id: str) -> None:
        self._history.pop(session_id, None)

    def _append_history(self, session_id: str, user_message: str, assistant_message: str) -> None:
        history = self._history.setdefault(session_id, [])
        history.append({"role": "user", "content": user_message})
        if assistant_message:
            history.append({"role": "assistant", "content": assistant_message})
        if len(history) > MAX_HISTORY_MESSAGES:
            del history[: len(history) - MAX_HISTORY_MESSAGES]

    # ── Public entry point ───────────────────────────────────────

    async def chat(self, session_id: str, message: str, units: str = "metric") -> dict[str, Any]:
        """Run one chat turn, executing MCP tools when the model requests them."""
        if not self._settings.openrouter_api_key:
            raise AIEngineError(
                "OPENROUTER_API_KEY is not configured. Add it to the .env file and restart."
            )
        session_id = (session_id or "default").strip()
        if not session_id or len(session_id) > MAX_SESSION_ID_LENGTH:
            raise AIEngineError("Invalid session id.")
        message = (message or "").strip()
        if not message:
            raise AIEngineError("Message cannot be empty.")
        if len(message) > MAX_MESSAGE_LENGTH:
            raise AIEngineError(f"Message is too long (max {MAX_MESSAGE_LENGTH} characters).")
        if units not in _TEMPERATURE_UNIT:
            units = "metric"

        tools_by_name: dict[str, MCPTool] = {tool.name: tool for tool in self._mcp.tools}
        tool_specs = self._mcp.openai_tool_specs()

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    f"{SYSTEM_PROMPT}\n\nPreferred units for this turn: {units} "
                    f"({_TEMPERATURE_UNIT[units]})."
                ),
            },
            *self._history.get(session_id, []),
            {"role": "user", "content": message},
        ]

        tool_calls_log: list[dict[str, Any]] = []
        weather_data: list[dict[str, Any]] = []

        for _ in range(self._settings.max_tool_iterations):
            assistant_message = await self._complete(messages, tool_specs)
            requested_calls = assistant_message.get("tool_calls") or []

            if not requested_calls:
                answer = (assistant_message.get("content") or "").strip()
                if not answer:
                    answer = "I don't have an answer for that. Could you rephrase the question?"
                self._append_history(session_id, message, answer)
                return {
                    "answer": answer,
                    "weather_data": weather_data,
                    "tool_calls": tool_calls_log,
                }

            messages.append(
                {
                    "role": "assistant",
                    "content": assistant_message.get("content"),
                    "tool_calls": requested_calls,
                }
            )

            for call in requested_calls:
                function = call.get("function") or {}
                name = function.get("name") or ""
                arguments = self._parse_arguments(function.get("arguments"))
                call_id = call.get("id") or f"call-{len(tool_calls_log)}"

                validation_error: str | None = None
                tool = tools_by_name.get(name)
                if tool is None:
                    validation_error = f"Unknown tool '{name}'. No such tool is registered."
                else:
                    validation_error = self._validate_arguments(tool, arguments)

                if validation_error:
                    result: dict[str, Any] = {
                        "success": False,
                        "error": validation_error,
                        "error_type": "InvalidToolCall",
                    }
                else:
                    try:
                        assert tool is not None
                        result = await self._mcp.call_tool(name, arguments)
                    except MCPClientError as exc:
                        result = {
                            "success": False,
                            "error": str(exc),
                            "error_type": "MCPClientError",
                        }

                succeeded = result.get("success") is not False
                tool_calls_log.append(
                    {"name": name, "arguments": arguments, "success": succeeded}
                )
                if succeeded:
                    weather_data.append({"tool": name, "result": result})

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": name,
                        "content": json.dumps(result, default=str),
                    }
                )

        answer = (
            "I reached the tool-call limit while gathering weather data, so I stopped. "
            "Here is what I found so far."
        )
        self._append_history(session_id, message, answer)
        return {"answer": answer, "weather_data": weather_data, "tool_calls": tool_calls_log}

    # ── OpenRouter call ─────────────────────────────────────────

    async def _complete(
        self, messages: list[dict[str, Any]], tool_specs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self._settings.openrouter_model,
            "messages": messages,
        }
        if tool_specs:
            payload["tools"] = tool_specs
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
            "X-Title": "Weather AI Assistant",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self._settings.request_timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    f"{self._settings.openrouter_base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            raise AIEngineError("OpenRouter did not respond in time.") from exc
        except httpx.HTTPError as exc:
            raise AIEngineError("Could not reach OpenRouter.") from exc

        if response.status_code == 401:
            raise AIEngineError("OpenRouter rejected the API key (401). Check OPENROUTER_API_KEY.")
        if response.status_code == 404:
            raise AIEngineError(
                f"OpenRouter model '{self._settings.openrouter_model}' was not found (404)."
            )
        if response.status_code == 429:
            raise AIEngineError("OpenRouter rate limit reached (429). Try again shortly.")
        if response.status_code >= 400:
            detail = self._safe_error_detail(response)
            raise AIEngineError(f"OpenRouter error {response.status_code}: {detail}")

        try:
            data = response.json()
        except ValueError as exc:
            raise AIEngineError("OpenRouter returned an invalid response.") from exc
        choices = data.get("choices") or []
        if not choices:
            raise AIEngineError("OpenRouter returned no choices.")
        message = choices[0].get("message") or {}
        return message

    @staticmethod
    def _safe_error_detail(response: httpx.Response) -> str:
        try:
            error = response.json().get("error") or {}
            detail = error.get("message") if isinstance(error, dict) else str(error)
        except ValueError:
            detail = response.text
        detail = (detail or "Unknown error").strip().replace("\n", " ")
        return detail[:300]

    # ── Tool-call validation ───────────────────────────────────

    @staticmethod
    def _parse_arguments(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _validate_arguments(tool: MCPTool, arguments: dict[str, Any]) -> str | None:
        """Light JSON-schema validation before executing an MCP tool."""
        schema = tool.input_schema or {}
        required = schema.get("required") or []
        missing = [name for name in required if name not in arguments]
        if missing:
            return f"Missing required argument(s) for '{tool.name}': {', '.join(missing)}."

        properties = schema.get("properties") or {}
        for key, value in arguments.items():
            spec = properties.get(key)
            if not isinstance(spec, dict):
                continue
            expected = spec.get("type")
            python_type = _JSON_TYPES.get(expected)
            if python_type is not None:
                if expected == "integer" and isinstance(value, bool):
                    return f"Argument '{key}' must be an integer."
                if expected == "number" and isinstance(value, bool):
                    return f"Argument '{key}' must be a number."
                if not isinstance(value, python_type):
                    return f"Argument '{key}' must be of type {expected}."
            allowed = spec.get("enum")
            if allowed and value not in allowed:
                return f"Argument '{key}' must be one of: {', '.join(map(str, allowed))}."
        return None
