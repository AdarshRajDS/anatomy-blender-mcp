import asyncio
import json
import os
import re
import sys
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mcp import ClientSession, StdioServerParameters, types as mcp_types
from mcp.client.stdio import stdio_client
from openai import AsyncOpenAI
from pydantic import BaseModel, Field


APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
STATIC_DIR = APP_DIR / "static"

load_dotenv(APP_DIR / ".env")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    used_tools: list[str]
    resources: list[dict[str, str]] = Field(default_factory=list)


class MCPChatbotConfig(BaseModel):
    lmstudio_base_url: str = os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234/v1")
    lmstudio_api_key: str = os.getenv("LMSTUDIO_API_KEY", "lm-studio")
    lmstudio_model: str = os.getenv("LMSTUDIO_MODEL", "qwen2.5-7b-instruct-1m")
    python_executable: str = os.getenv("PYTHON_EXECUTABLE", sys.executable)
    mcp_server_py: str = os.getenv("MCP_SERVER_PY", str(REPO_ROOT / "server.py"))
    host: str = os.getenv("CHATBOT_HOST", "127.0.0.1")
    port: int = int(os.getenv("CHATBOT_PORT", "8010"))


def make_json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): make_json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [make_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [make_json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "model_dump"):
        return make_json_safe(value.model_dump(exclude_none=True))
    if hasattr(value, "dict"):
        return make_json_safe(value.dict(exclude_none=True))
    return str(value)


def rewrite_local_urls(value: Any, app_origin: str) -> Any:
    if isinstance(value, dict):
        return {key: rewrite_local_urls(item, app_origin) for key, item in value.items()}
    if isinstance(value, list):
        return [rewrite_local_urls(item, app_origin) for item in value]
    if isinstance(value, str):
        return value.replace("http://localhost:8123", app_origin)
    return value


def result_to_text(payload: dict[str, Any]) -> str:
    structured_content = payload.get("structured_content")
    if structured_content:
        return json.dumps(structured_content, ensure_ascii=False)

    text_chunks: list[str] = []
    for item in payload.get("content", []):
        if item.get("type") == "text":
            text_chunks.append(item.get("text", ""))

    if text_chunks:
        return "\n".join(chunk for chunk in text_chunks if chunk)

    return json.dumps(payload, ensure_ascii=False)


def prettify_resource_key(key: str) -> str:
    cleaned = key.removesuffix("_url").replace("_", " ").strip()
    return cleaned.title() if cleaned else "Resource"


def extract_resource_links(payload: dict[str, Any]) -> list[dict[str, str]]:
    discovered: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def visit(value: Any, parent_key: str | None = None) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, key)
            return
        if isinstance(value, list):
            for item in value:
                visit(item, parent_key)
            return
        if not isinstance(value, str):
            return

        if not value.startswith(("http://", "https://")):
            return

        label = prettify_resource_key(parent_key or "resource")
        if value in seen_urls:
            return

        seen_urls.add(value)
        discovered.append({"label": label, "url": value})

    structured = payload.get("structured_content")
    if structured:
        visit(structured)

    for item in payload.get("content", []):
        if isinstance(item, dict):
            uri = item.get("uri")
            if isinstance(uri, str):
                visit(uri, item.get("type") or "resource")

    return discovered


def build_system_prompt() -> str:
    return (
        "You are a thin anatomy chatbot connected to local MCP tools and a local LM Studio model. "
        "Use MCP tools for any request that needs anatomy retrieval, export, package generation, or viewer URLs. "
        "Do not claim an export succeeded unless you actually called a tool. "
        "Use search_anatomy_catalog first when the requested anatomy name may be broad, ambiguous, lateral, or unfamiliar. "
        "If search_anatomy_catalog returns multiple likely entries, ask the user to choose instead of guessing. "
        "Prefer export_anatomy_package for study-oriented, large, or ambiguous anatomy requests such as brain, thalamus, nervous-system structures, or anything likely to be heavy. "
        "Avoid include_preview=true unless the user explicitly asks for a preview image, because previews make Blender exports slower. "
        "If export_anatomy_part times out, retry with export_anatomy_package before concluding the request failed. "
        "When a tool returns URLs or file paths, mention the most useful ones clearly. "
        "Prefer short labeled links like [Viewer](URL) and [Package](URL) instead of using the full raw URL as the link label. "
        "For general conversation that does not require anatomy data or exports, answer directly."
    )


def requires_mcp_tool(user_message: str) -> bool:
    normalized = user_message.lower()
    keywords = (
        "anatomy",
        "organ",
        "liver",
        "heart",
        "kidney",
        "thalamus",
        "brain",
        "viewer",
        "annotation",
        "annotations",
        "package",
        "export",
        "glb",
        "blend",
        "study",
    )
    return any(keyword in normalized for keyword in keywords)


def looks_like_plain_anatomy_query(user_message: str) -> bool:
    normalized = user_message.strip()
    if not normalized or len(normalized) > 80:
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9 ._-]+", normalized))


def structured_error(payload: dict[str, Any]) -> str | None:
    structured = payload.get("structured_content")
    if isinstance(structured, dict):
        error = structured.get("error")
        return str(error) if error else None
    return None


def exact_catalog_match(payload: dict[str, Any], query: str) -> dict[str, Any] | None:
    structured = payload.get("structured_content")
    if not isinstance(structured, dict):
        return None

    normalized_query = str(structured.get("normalized_query") or "").lower()
    candidates = [
        result
        for result in structured.get("results", [])
        if isinstance(result, dict) and result.get("match_reason") in {"exact_label", "resolved_query"}
    ]
    candidates = [
        result
        for result in candidates
        if result.get("match_reason") == "resolved_query"
        or str(result.get("label", "")).lower().replace("-", "_").replace(" ", "_") == normalized_query
    ]
    unique_candidates = {}
    for candidate in candidates:
        key = candidate.get("id") or candidate.get("label")
        unique_candidates[str(key)] = candidate

    if len(unique_candidates) == 1:
        return next(iter(unique_candidates.values()))
    return None


def preferred_catalog_options(results: list[dict[str, Any]], limit: int = 6) -> list[str]:
    object_results = [result for result in results if result.get("match_type") == "object"]
    lateral_results = [result for result in object_results if result.get("side") in {"left", "right"}]
    source = lateral_results or object_results or results
    labels = []
    seen = set()
    for result in source:
        label = str(result.get("label") or "")
        if not label or label in seen:
            continue
        seen.add(label)
        labels.append(label)
        if len(labels) >= limit:
            break
    return labels


def is_blender_timeout_payload(payload: dict[str, Any]) -> bool:
    structured = payload.get("structured_content")
    if isinstance(structured, dict) and structured.get("error") == "blender_timeout":
        return True

    for item in payload.get("content", []):
        text = item.get("text", "") if isinstance(item, dict) else ""
        if "blender_timeout" in text:
            return True

    return False


def is_mcp_tool_error_payload(payload: dict[str, Any]) -> bool:
    if bool(payload.get("is_error")):
        return True

    structured = payload.get("structured_content")
    if isinstance(structured, dict) and structured.get("error"):
        return True

    for item in payload.get("content", []):
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and parsed.get("error"):
            return True

    return False


def extract_timeout_query(payload: dict[str, Any], fallback_query: str) -> str:
    structured = payload.get("structured_content")
    if isinstance(structured, dict):
        return str(structured.get("part_query") or fallback_query)
    return fallback_query


class MCPBridge:
    def __init__(self, config: MCPChatbotConfig) -> None:
        self.config = config
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        if self._session is not None:
            return

        stack = AsyncExitStack()
        server_params = StdioServerParameters(
            command=self.config.python_executable,
            args=[self.config.mcp_server_py],
        )

        read_stream, write_stream = await stack.enter_async_context(stdio_client(server_params))
        session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()

        self._stack = stack
        self._session = session

    async def stop(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
        self._stack = None
        self._session = None

    async def list_tools(self) -> list[Any]:
        if self._session is None:
            raise RuntimeError("MCP session is not initialized")

        async with self._lock:
            result = await self._session.list_tools()
        return list(result.tools)

    async def get_openai_tools(self) -> list[dict[str, Any]]:
        tools = await self.list_tools()
        openai_tools: list[dict[str, Any]] = []

        for tool in tools:
            schema = getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}}
            schema = make_json_safe(schema)
            if not isinstance(schema, dict):
                schema = {"type": "object", "properties": {}}
            if "type" not in schema:
                schema["type"] = "object"
            if "properties" not in schema:
                schema["properties"] = {}

            openai_tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": schema,
                    },
                }
            )

        return openai_tools

    async def call_tool(self, name: str, arguments: dict[str, Any], app_origin: str) -> dict[str, Any]:
        if self._session is None:
            raise RuntimeError("MCP session is not initialized")

        async with self._lock:
            result = await self._session.call_tool(name, arguments)

        payload = self._serialize_call_tool_result(result)
        return rewrite_local_urls(payload, app_origin)

    def _serialize_call_tool_result(self, result: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "is_error": bool(getattr(result, "isError", False)),
            "structured_content": make_json_safe(getattr(result, "structuredContent", None)),
            "content": [],
        }

        for item in getattr(result, "content", []):
            if isinstance(item, mcp_types.TextContent):
                payload["content"].append({"type": "text", "text": item.text})
            elif isinstance(item, mcp_types.ImageContent):
                payload["content"].append(
                    {
                        "type": "image",
                        "mime_type": item.mimeType,
                        "data": item.data,
                    }
                )
            elif isinstance(item, mcp_types.EmbeddedResource):
                resource = item.resource
                entry: dict[str, Any] = {
                    "type": "resource",
                    "uri": getattr(resource, "uri", None),
                    "mime_type": getattr(resource, "mimeType", None),
                }
                if isinstance(resource, mcp_types.TextResourceContents):
                    entry["text"] = resource.text
                elif isinstance(resource, getattr(mcp_types, "BlobResourceContents", ())):
                    entry["blob"] = resource.blob
                payload["content"].append(entry)
            else:
                payload["content"].append({"type": "unknown", "value": make_json_safe(item)})

        return payload


class ConversationStore:
    def __init__(self) -> None:
        self._sessions: dict[str, list[dict[str, Any]]] = {}
        self._lock = asyncio.Lock()

    async def read(self, session_id: str) -> list[dict[str, Any]]:
        async with self._lock:
            return [dict(message) for message in self._sessions.get(session_id, [])]

    async def write(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        async with self._lock:
            self._sessions[session_id] = [dict(message) for message in messages]


config = MCPChatbotConfig()
lm_client = AsyncOpenAI(base_url=config.lmstudio_base_url, api_key=config.lmstudio_api_key)
conversation_store = ConversationStore()
mcp_bridge = MCPBridge(config)


async def run_chat_turn(
    session_messages: list[dict[str, Any]], app_origin: str
) -> tuple[list[dict[str, Any]], list[str], str, list[dict[str, str]]]:
    working_messages = [{"role": "system", "content": build_system_prompt()}, *session_messages]
    used_tools: list[str] = []
    resource_links: list[dict[str, str]] = []
    latest_user_message = next(
        (message["content"] for message in reversed(session_messages) if message.get("role") == "user"),
        "",
    )
    must_use_tool = requires_mcp_tool(latest_user_message)
    timeout_queries: list[str] = []
    successful_tool_payload: dict[str, Any] | None = None

    if looks_like_plain_anatomy_query(latest_user_message):
        search_payload = await mcp_bridge.call_tool(
            "search_anatomy_catalog",
            {"query": latest_user_message, "limit": 12},
            app_origin,
        )
        used_tools.append("search_anatomy_catalog")
        match = exact_catalog_match(search_payload, latest_user_message)
        if match is not None:
            export_payload = await mcp_bridge.call_tool(
                "export_anatomy_part",
                {"part_query": match["label"], "include_preview": False},
                app_origin,
            )
            used_tools.append("export_anatomy_part")
            if not is_mcp_tool_error_payload(export_payload):
                resources = extract_resource_links(export_payload)
                viewer = next((item["url"] for item in resources if item["label"] == "Viewer"), None)
                label = match["label"]
                reply = f"I found an exact exportable match for {label} and exported it."
                if viewer:
                    reply += f"\n\n[Viewer]({viewer})"
                history = [
                    *session_messages,
                    {"role": "assistant", "content": reply},
                ]
                return history, used_tools, reply, resources

            error = structured_error(export_payload) or "export_failed"
            reply = f"I found an exact catalog match for {match['label']}, but the MCP export failed with `{error}`."
            history = [
                *session_messages,
                {"role": "assistant", "content": reply},
            ]
            return history, used_tools, reply, []

        if not is_mcp_tool_error_payload(search_payload):
            structured = search_payload.get("structured_content")
            if isinstance(structured, dict) and structured.get("results"):
                labels = preferred_catalog_options(structured["results"])
                if labels:
                    reply = (
                        f"I found multiple exportable matches for `{latest_user_message}`. "
                        "Please choose one exact label: "
                        + ", ".join(labels)
                    )
                    history = [
                        *session_messages,
                        {"role": "assistant", "content": reply},
                    ]
                    return history, used_tools, reply, []

    for attempt in range(6):
        tools = await mcp_bridge.get_openai_tools()
        completion = await lm_client.chat.completions.create(
            model=config.lmstudio_model,
            messages=working_messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.2,
        )

        message = completion.choices[0].message
        tool_calls = list(message.tool_calls or [])

        if not tool_calls:
            if must_use_tool and attempt == 0:
                working_messages.append(
                    {
                        "role": "system",
                        "content": (
                            "This request requires MCP. You must call the most relevant MCP tool before answering."
                        ),
                    }
                )
                continue
            if must_use_tool and successful_tool_payload is None:
                timeout_suffix = ""
                if timeout_queries:
                    timeout_suffix = f" The latest timeout was for '{timeout_queries[-1]}'."
                assistant_text = (
                    "I could not complete that through MCP yet. The request needs an MCP-backed export or lookup result,"
                    f" not a general answer.{timeout_suffix}"
                )
                working_messages.append({"role": "assistant", "content": assistant_text})
                return working_messages[1:], used_tools, assistant_text, resource_links
            assistant_text = message.content or "I could not produce a response."
            working_messages.append({"role": "assistant", "content": assistant_text})
            return working_messages[1:], used_tools, assistant_text, resource_links

        working_messages.append(
            {
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": tool_call.id,
                        "type": "function",
                        "function": {
                            "name": tool_call.function.name,
                            "arguments": tool_call.function.arguments,
                        },
                    }
                    for tool_call in tool_calls
                ],
            }
        )

        for tool_call in tool_calls:
            used_tools.append(tool_call.function.name)
            try:
                arguments = json.loads(tool_call.function.arguments or "{}")
            except json.JSONDecodeError as exc:
                tool_payload = {
                    "is_error": True,
                    "content": [{"type": "text", "text": f"Invalid tool arguments: {exc}"}],
                    "structured_content": None,
                }
            else:
                tool_payload = await mcp_bridge.call_tool(tool_call.function.name, arguments, app_origin)
                if not is_mcp_tool_error_payload(tool_payload) and not is_blender_timeout_payload(tool_payload):
                    successful_tool_payload = tool_payload
                    resource_links = extract_resource_links(tool_payload)

            working_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "name": tool_call.function.name,
                    "content": result_to_text(tool_payload),
                }
            )

            if tool_call.function.name == "export_anatomy_part" and is_blender_timeout_payload(tool_payload):
                retry_query = extract_timeout_query(tool_payload, str(arguments.get("part_query", latest_user_message)))
                timeout_queries.append(retry_query)
                working_messages.append(
                    {
                        "role": "system",
                        "content": (
                            "The lightweight export timed out. Retry now with export_anatomy_package "
                            f"for part_query '{retry_query}' and no preview."
                        ),
                    }
                )
            elif tool_call.function.name == "export_anatomy_package" and is_blender_timeout_payload(tool_payload):
                retry_query = extract_timeout_query(tool_payload, str(arguments.get("part_query", latest_user_message)))
                timeout_queries.append(retry_query)
                working_messages.append(
                    {
                        "role": "system",
                        "content": (
                            "The study package export also timed out. Do not answer with general anatomy knowledge. "
                            "State clearly that the MCP export timed out and ask the user whether they want a narrower structure, "
                            "a higher timeout, or a different export strategy."
                        ),
                    }
                )

    if must_use_tool and successful_tool_payload is None:
        latest_timeout = timeout_queries[-1] if timeout_queries else latest_user_message
        fallback = (
            "The MCP export did not complete successfully. "
            f"The latest timeout was for '{latest_timeout}'. "
            "Try a narrower structure, increase the Blender timeout, or switch export strategy."
        )
    else:
        fallback = "I stopped after several MCP tool rounds without a final answer."
    working_messages.append({"role": "assistant", "content": fallback})
    return working_messages[1:], used_tools, fallback, resource_links


@asynccontextmanager
async def lifespan(_: FastAPI):
    await mcp_bridge.start()
    try:
        yield
    finally:
        await mcp_bridge.stop()


app = FastAPI(
    title="LM Studio MCP Chatbot",
    description="Thin chatbot that uses LM Studio for language generation and MCP for anatomy tools.",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/viewer", StaticFiles(directory=REPO_ROOT / "viewer"), name="viewer")
app.mount("/exports", StaticFiles(directory=REPO_ROOT / "exports"), name="exports")


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    tool_names = [tool.name for tool in await mcp_bridge.list_tools()]
    return {
        "status": "ok",
        "lmstudio_base_url": config.lmstudio_base_url,
        "lmstudio_model": config.lmstudio_model,
        "mcp_server_py": config.mcp_server_py,
        "tool_count": len(tool_names),
        "tools": tool_names,
    }


@app.get("/api/tools")
async def tools() -> dict[str, Any]:
    tool_definitions = await mcp_bridge.list_tools()
    return {
        "tools": [
            {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": make_json_safe(getattr(tool, "inputSchema", {})),
            }
            for tool in tool_definitions
        ]
    }


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: Request, payload: ChatRequest) -> ChatResponse:
    session_id = payload.session_id or str(uuid.uuid4())
    history = await conversation_store.read(session_id)
    history.append({"role": "user", "content": payload.message})

    try:
        messages, used_tools, reply, resources = await run_chat_turn(
            history, str(request.base_url).rstrip("/")
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await conversation_store.write(session_id, messages)
    return ChatResponse(session_id=session_id, reply=reply, used_tools=used_tools, resources=resources)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host=config.host, port=config.port, reload=False)
