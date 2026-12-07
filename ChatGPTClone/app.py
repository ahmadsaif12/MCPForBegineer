
import asyncio
import json
import os
import sys

from flask import Flask, render_template, request, jsonify
from openai import OpenAI
from dotenv import load_dotenv

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from database import init_db, save_message, get_messages

load_dotenv()

app = Flask(__name__)

# Initialize database
init_db()

# OpenRouter API client
client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv(
        "OPENAI_BASE_URL",
        "https://openrouter.ai/api/v1"
    )
)

MODEL = os.getenv("OPENAI_MODEL")

# Path to this app's own MCP server (mcp_server.py)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MCP_SERVER = os.path.join(BASE_DIR, "mcp_server.py")

# Which MCP tools to expose to the LLM ("chat" is excluded: this app runs the LLM itself)
EXCLUDED_TOOLS = {"chat"}


def mcp_to_openai_tool(tool):
    """Convert an MCP tool definition to OpenAI function-calling format."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema or {"type": "object", "properties": {}}
        }
    }


async def chat_with_mcp(user_message):
    """
    Connect to the local MCP server over stdio, expose its tools to the LLM,
    run any tool calls, and return the final answer text.
    """
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[MCP_SERVER],
        cwd=BASE_DIR,
        env={**os.environ}
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 1. Discover tools from the MCP server
            mcp_tools = (await session.list_tools()).tools
            openai_tools = [
                mcp_to_openai_tool(t)
                for t in mcp_tools
                if t.name not in EXCLUDED_TOOLS
            ]

            # 2. Build conversation: system + saved history + new message
            messages = [
                {"role": "system", "content": "You are a helpful AI assistant."}
            ]
            messages.extend(get_messages())
            messages.append({"role": "user", "content": user_message})

            answer = ""

            # 3. LLM <-> MCP tool-calling loop
            for _ in range(5):
                kwargs = {"model": MODEL, "messages": messages}
                if openai_tools:
                    kwargs["tools"] = openai_tools
                    kwargs["tool_choice"] = "auto"

                response = client.chat.completions.create(**kwargs)
                msg = response.choices[0].message

                # No tool calls -> final answer
                if not msg.tool_calls:
                    answer = (msg.content or "").strip()
                    break

                # Record the assistant's tool-call message
                messages.append(msg.model_dump(exclude_none=True))

                # Execute each tool call via the MCP server
                for tool_call in msg.tool_calls:
                    try:
                        args = json.loads(tool_call.function.arguments or "{}")
                    except json.JSONDecodeError:
                        args = {}

                    result = await session.call_tool(
                        tool_call.function.name, args
                    )

                    tool_text = "\n".join(
                        c.text for c in result.content if c.type == "text"
                    ) or "(no output)"

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": tool_text
                    })

            if not answer:
                raise ValueError("AI returned an empty response.")

            return answer


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/history", methods=["GET"])
def history():
    return jsonify({"messages": get_messages()})


@app.route("/api/chat", methods=["POST"])
def chat():

    data = request.get_json(silent=True) or {}

    user_message = (data.get("message") or "").strip()

    if not user_message:
        return jsonify({
            "error": "Message cannot be empty."
        }), 400

    if not MODEL:
        return jsonify({
            "error": "OPENAI_MODEL is missing in .env"
        }), 500

    if not os.getenv("OPENAI_API_KEY"):
        return jsonify({
            "error": "OPENAI_API_KEY is missing in .env"
        }), 500

    try:
        # Run LLM + MCP tool-calling (connects to mcp_server.py internally)
        answer = asyncio.run(chat_with_mcp(user_message))

        # Save only after successful response
        save_message("user", user_message)
        save_message("assistant", answer)

        return jsonify({
            "assistant": answer
        })

    except Exception as e:

        app.logger.exception("OpenRouter API error")

        return jsonify({
            "error": str(e)
        }), 500


if __name__ == "__main__":
    app.run(
        debug=True,
        host="127.0.0.1",
        port=6001
    )
