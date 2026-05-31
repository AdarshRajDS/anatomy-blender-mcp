const messagesEl = document.getElementById("messages");
const chatForm = document.getElementById("chat-form");
const messageInput = document.getElementById("message");
const sendButton = document.getElementById("send-button");
const toolList = document.getElementById("tool-list");
const statusCard = document.getElementById("status-card");

const sessionKey = "mcp-lmstudio-chat-session";
let sessionId = window.localStorage.getItem(sessionKey) || null;

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll("\"", "&quot;")
    .replaceAll("'", "&#39;");
}

function sanitizeUrl(rawUrl) {
  if (!rawUrl) {
    return null;
  }

  let candidate = rawUrl.trim();
  while (candidate && /[),.;!?]$/.test(candidate)) {
    candidate = candidate.slice(0, -1);
  }

  try {
    const parsed = new URL(candidate, window.location.origin);
    if (!["http:", "https:"].includes(parsed.protocol)) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

function splitUrlAndTrailingText(rawUrl) {
  let url = rawUrl;
  let trailingText = "";

  while (url && /[),.;!?]$/.test(url)) {
    trailingText = url.slice(-1) + trailingText;
    url = url.slice(0, -1);
  }

  return { url, trailingText };
}

function linkHtml(label, rawUrl) {
  const safeUrl = sanitizeUrl(rawUrl);
  if (!safeUrl) {
    return escapeHtml(label);
  }

  const escapedUrl = escapeHtml(safeUrl);
  return `<a href="${escapedUrl}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`;
}

function renderRichText(text) {
  const linkPattern = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<]+)/g;
  let html = "";
  let cursor = 0;

  for (const match of text.matchAll(linkPattern)) {
    html += escapeHtml(text.slice(cursor, match.index));

    if (match[1] && match[2]) {
      html += linkHtml(match[1], match[2]);
    } else {
      const { url, trailingText } = splitUrlAndTrailingText(match[3]);
      html += linkHtml(url, url);
      html += escapeHtml(trailingText);
    }

    cursor = match.index + match[0].length;
  }

  html += escapeHtml(text.slice(cursor));
  return html.replaceAll("\n", "<br>");
}

function addMessage(role, text, meta = "", resources = []) {
  const wrapper = document.createElement("article");
  wrapper.className = `message ${role}`;

  const badge = document.createElement("span");
  badge.className = "badge";
  badge.textContent = role === "user" ? "You" : "Assistant";

  const body = document.createElement("div");
  body.className = "body";
  body.innerHTML = renderRichText(text);

  wrapper.appendChild(badge);
  wrapper.appendChild(body);

  if (meta) {
    const metaEl = document.createElement("p");
    metaEl.className = "meta";
    metaEl.textContent = meta;
    wrapper.appendChild(metaEl);
  }

  if (resources.length) {
    const resourcesEl = document.createElement("div");
    resourcesEl.className = "resources";

    const titleEl = document.createElement("p");
    titleEl.className = "resources-title";
    titleEl.textContent = "Verified resources";
    resourcesEl.appendChild(titleEl);

    for (const resource of resources) {
      const safeUrl = sanitizeUrl(resource.url);
      if (!safeUrl) {
        continue;
      }

      const link = document.createElement("a");
      link.className = "resource-link";
      link.href = safeUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = resource.label || safeUrl;
      resourcesEl.appendChild(link);
    }

    if (resourcesEl.children.length > 1) {
      wrapper.appendChild(resourcesEl);
    }
  }

  messagesEl.appendChild(wrapper);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

async function loadHealth() {
  const response = await fetch("/api/health");
  const data = await response.json();

  statusCard.innerHTML = `
    <strong>Ready</strong>
    <p>Model: ${data.lmstudio_model}</p>
    <p>Tools: ${data.tool_count}</p>
  `;
}

async function loadTools() {
  const response = await fetch("/api/tools");
  const data = await response.json();

  toolList.innerHTML = "";
  for (const tool of data.tools) {
    const li = document.createElement("li");
    li.textContent = tool.description ? `${tool.name} - ${tool.description}` : tool.name;
    toolList.appendChild(li);
  }
}

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = messageInput.value.trim();
  if (!message) {
    return;
  }

  addMessage("user", message);
  messageInput.value = "";
  sendButton.disabled = true;
  sendButton.textContent = "Working...";

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        session_id: sessionId,
      }),
    });

    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Chat request failed");
    }

    sessionId = data.session_id;
    window.localStorage.setItem(sessionKey, sessionId);

    const meta = data.used_tools.length
      ? `MCP tools used: ${Array.from(new Set(data.used_tools)).join(", ")}`
      : "No MCP tool was needed.";

    addMessage("assistant", data.reply, meta, data.resources || []);
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`, "The request did not complete.");
  } finally {
    sendButton.disabled = false;
    sendButton.textContent = "Send";
  }
});

addMessage(
  "assistant",
  "Ask for an organ export, a study package, or a viewer link. The app will route anatomy actions through MCP tools."
);

Promise.all([loadHealth(), loadTools()]).catch((error) => {
  statusCard.innerHTML = `
    <strong>Startup issue</strong>
    <p>${error.message}</p>
  `;
});
