"""
ChatGPTClone MCP Server
=======================

Exposes the ChatGPTClone chatbot as an MCP (Model Context Protocol) server,
so any MCP client (Claude Desktop, Cursor, OpenCode, ...) can use it.

Run:
    python mcp_server.py

It talks over stdio, which is the standard transport for local MCP servers.

Requires a .env file next to this script with:
    OPENAI_API_KEY=...      (your OpenRouter / OpenAI key)
    OPENAI_BASE_URL=https://openrouter.ai/api/v1
    OPENAI_MODEL=qwen/qwen3-30b-a3b
"""

import os
from datetime import datetime

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from openai import OpenAI

from database import init_db, save_message, get_messages, clear_messages

# Load .env sitting next to this file (not dependent on current directory)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

# Initialize database
init_db()

# OpenRouter API client (same config as the Flask app).
# "not-set" placeholder so non-LLM tools still work when no key is configured.
client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY") or "not-set",
    base_url=os.getenv(
        "OPENAI_BASE_URL",
        "https://openrouter.ai/api/v1"
    )
)

MODEL = os.getenv("OPENAI_MODEL")

# Create the MCP server
mcp = FastMCP("ChatGPTClone MCP Server")


@mcp.tool()
def chat(message: str) -> str:
    """
    Send a message to the AI assistant and get a response.

    The full saved conversation history is included as context,
    and both the user message and the assistant answer are saved
    to the local SQLite chat history (shared with the web app).

    Args:
        message: The user's message. Must not be empty.
    """
    message = (message or "").strip()

    if not message:
        raise ValueError("Message cannot be empty.")

    if not MODEL:
        raise ValueError("OPENAI_MODEL is missing in .env")

    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is missing in .env")

    # Prepare conversation: system prompt + saved history + new message
    messages = [
        {
            "role": "system",
            "content": "You are a helpful AI assistant."
        }
    ]

    messages.extend(get_messages())

    messages.append({
        "role": "user",
        "content": message
    })

    response = client.chat.completions.create(
        model=MODEL,
        messages=messages
    )

    answer = (response.choices[0].message.content or "").strip()

    if not answer:
        raise ValueError("AI returned an empty response.")

    # Save only after successful API response
    save_message("user", message)
    save_message("assistant", answer)

    return answer


@mcp.tool()
def get_current_time() -> str:
    """Return the current server date and time (ISO 8601)."""
    return datetime.now().isoformat(timespec="seconds")


@mcp.tool()
def get_chat_history() -> list[dict]:
    """
    Return the saved chat history.

    Each item is {"role": "user" | "assistant", "content": "..."},
    ordered oldest first.
    """
    return get_messages()


@mcp.tool()
def clear_chat_history() -> str:
    """Delete all saved chat history from the local database."""
    clear_messages()
    return "Chat history cleared."


if __name__ == "__main__":
    mcp.run()
