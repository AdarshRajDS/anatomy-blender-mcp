# LM Studio MCP Chatbot

This folder contains a separate thin chatbot that:

- uses your local LM Studio model at `http://127.0.0.1:1234`
- connects to this repo's [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) as an MCP client
- exposes a small browser chat UI
- serves the repo's `/viewer` and `/exports` folders so returned anatomy URLs are clickable from the same app

## What this app does

The chatbot does not call Blender scripts directly.

Instead, it:

1. starts [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) as a subprocess
2. connects over MCP stdio using the official Python SDK
3. discovers available MCP tools like `export_anatomy_part` and `export_anatomy_package`
4. forwards those tools to LM Studio as function tools
5. executes anatomy actions only through MCP tool calls

That means this app is acting as an MCP client.

## Files

- [app.py](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/app.py:1): FastAPI app, LM Studio client, MCP client bridge
- [static/index.html](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/static/index.html:1): chat UI
- [static/app.js](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/static/app.js:1): browser-side chat logic
- [static/styles.css](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/static/styles.css:1): UI styling
- [start.ps1](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/start.ps1:1): simple launcher
- [.env.example](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/.env.example:1): configurable environment values

## Prerequisites

- LM Studio running locally with:
  - model: `qwen2.5-7b-instruct-1m`
  - OpenAI-compatible server enabled at `http://127.0.0.1:1234`
- Python environment with this folder's dependencies installed
- Root repo dependencies installed so [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) can start

## Install

From this folder:

```powershell
python -m pip install -r requirements.txt
```

From the repo root, if not already done:

```powershell
python -m pip install -r requirements.txt
```

## Run

From this folder:

```powershell
.\start.ps1
```

Then open:

```text
http://127.0.0.1:8010
```

## Optional environment overrides

Copy `.env.example` to `.env` in this folder and change values if needed.

Useful settings:

- `LMSTUDIO_BASE_URL`
- `LMSTUDIO_MODEL`
- `PYTHON_EXECUTABLE`
- `MCP_SERVER_PY`
- `CHATBOT_PORT`

## Example prompts

- `Export a liver study package and give me the viewer URL.`
- `Show me the liver in the lightweight viewer.`
- `Create a thalamus study package with original materials.`
- `Which MCP tools are available to you right now?`

## Notes

- The chatbot keeps a simple in-memory session history per browser session.
- The app rewrites local `http://localhost:8123/...` URLs from MCP tool results to its own host so you can click them directly from the chat.
- If the model refuses to use tools reliably, reduce creativity and keep prompts concrete, for example:
  - `Use your MCP tools to export the liver study package and tell me the returned URLs.`
