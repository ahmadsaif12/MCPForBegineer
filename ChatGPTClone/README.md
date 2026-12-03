# ChatGPTClone

An AI chatbot project with **two ways to use it**:

1. **Web app** (Flask) — chat in the browser.
2. **MCP server** (FastMCP) — expose the same chatbot to any
   [MCP](https://modelcontextprotocol.io) client (Claude Desktop, Cursor,
   OpenCode, ...).

Both share the same SQLite chat history (`chat_history.db`) and the same
`.env` configuration.

## Setup

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file next to `app.py`:

```env
OPENAI_API_KEY=your-key-here
OPENAI_BASE_URL=https://openrouter.ai/api/v1
OPENAI_MODEL=qwen/qwen3-30b-a3b
```

## 1. Run as a web app

```bash
python app.py
```

Open http://127.0.0.1:6001

## 2. Run as an MCP server

```bash
python mcp_server.py
```

The server speaks MCP over **stdio**. Register it with your MCP client:

```json
{
  "mcpServers": {
    "chatgptclone": {
      "command": "/path/to/venv/bin/python",
      "args": ["/path/to/ChatGPTClone/mcp_server.py"]
    }
  }
}
```

### Tools provided

| Tool                | What it does                                                              |
|---------------------|---------------------------------------------------------------------------|
| `chat`              | Send a message; get an AI reply. History is included and saved.           |
| `get_chat_history`  | Return saved chat history (`role` + `content`, oldest first).             |
| `clear_chat_history`| Delete all saved chat history.                                            |

### Project structure

```
ChatGPTClone/
├── app.py            # Flask web app (web UI entry point)
├── mcp_server.py     # MCP server entry point (FastMCP)
├── database.py       # SQLite chat history (shared by both)
├── templates/        # index.html
├── static/           # app.js, style.css
├── requirements.txt
└── .env              # API keys (not committed)
```
