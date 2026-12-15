const WRITE_METHODS = new Set(["POST", "PATCH", "PUT", "DELETE"]);

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function newIdempotencyKey() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return `key_${Date.now()}_${Math.random().toString(16).slice(2, 12)}`.padEnd(16, "0");
}

async function request(method, path, options = {}) {
  const headers = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (WRITE_METHODS.has(method)) {
    headers["Idempotency-Key"] = options.idempotencyKey || newIdempotencyKey();
  }
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch (error) {
    throw new ApiError(0, "NETWORK_ERROR", "网络请求失败，请确认服务仍在运行", null);
  }
  if (response.status === 204) return null;
  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (error) {
      payload = null;
    }
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      payload?.code || "HTTP_ERROR",
      payload?.message || `请求失败（${response.status}）`,
      payload?.details || null,
    );
  }
  return payload;
}

export const api = {
  getHealth: () => request("GET", "/api/v1/health"),
  getSystemStatus: () => request("GET", "/api/v1/system/status"),
  getSettings: () => request("GET", "/api/v1/settings"),
  updateSettings: (partial) => request("PATCH", "/api/v1/settings", { body: partial }),
  listSessions: (query = "") =>
    request("GET", `/api/v1/sessions?limit=100${query ? `&q=${encodeURIComponent(query)}` : ""}`),
  createSession: () => request("POST", "/api/v1/sessions", { body: {} }),
  getSession: (sessionId) => request("GET", `/api/v1/sessions/${encodeURIComponent(sessionId)}`),
  listSessionMessages: (sessionId) =>
    request("GET", `/api/v1/sessions/${encodeURIComponent(sessionId)}/messages`),
  sendSessionMessage: (sessionId, content, attachments, attachmentIds = []) =>
    request("POST", `/api/v1/sessions/${encodeURIComponent(sessionId)}/messages`, {
      body: { content, attachments, attachment_ids: attachmentIds },
    }),
  uploadAttachment: (name, contentBase64, sessionId = null) =>
    request("POST", "/api/v1/attachments", {
      body: { name, content_base64: contentBase64, session_id: sessionId },
    }),
  getAttachment: (attachmentId) =>
    request("GET", `/api/v1/attachments/${encodeURIComponent(attachmentId)}`),
  transcribeSpeech: (audioBase64) =>
    request("POST", "/api/v1/speech/transcriptions", { body: { audio_base64: audioBase64 } }),
  setSessionPinned: (sessionId, pinned) =>
    request("PATCH", `/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      body: { pinned },
    }),
  renameSession: (sessionId, title) =>
    request("PATCH", `/api/v1/sessions/${encodeURIComponent(sessionId)}/title`, {
      body: { title },
    }),
  deleteSession: (sessionId, cancelRunning) =>
    request(
      "DELETE",
      `/api/v1/sessions/${encodeURIComponent(sessionId)}?cancel_running=${cancelRunning ? "true" : "false"}`,
    ),
  saveDraft: (sessionId, draft) =>
    request("PUT", `/api/v1/sessions/${encodeURIComponent(sessionId)}/draft`, { body: draft }),
  createTask: (sessionId, repoUrl, requirement) =>
    request("POST", `/api/v1/sessions/${encodeURIComponent(sessionId)}/tasks`, {
      body: { repo_url: repoUrl, requirement },
    }),
  getTask: (taskId) => request("GET", `/api/v1/tasks/${encodeURIComponent(taskId)}`),
  getRepoOverview: (repoUrl, forceRefresh = false) =>
    request(
      "GET",
      `/api/v1/repos/overview?repo_url=${encodeURIComponent(repoUrl)}${forceRefresh ? "&refresh=true" : ""}`,
    ),
  getRepoPreview: (repoUrl) =>
    request("GET", `/api/v1/repos/preview?repo_url=${encodeURIComponent(repoUrl)}`),
  listProjectSummaries: (limit = 30) =>
    request("GET", `/api/v1/repos/summaries?limit=${encodeURIComponent(limit)}`),
  getProjectSummary: (summaryId) =>
    request("GET", `/api/v1/repos/summaries/${encodeURIComponent(summaryId)}`),
  setProjectSummaryPinned: (summaryId, pinned) =>
    request("PATCH", `/api/v1/repos/summaries/${encodeURIComponent(summaryId)}`, {
      body: { pinned },
    }),
  renameProjectSummary: (summaryId, displayName) =>
    request("PATCH", `/api/v1/repos/summaries/${encodeURIComponent(summaryId)}/title`, {
      body: { display_name: displayName },
    }),
  deleteProjectSummary: (summaryId) =>
    request("DELETE", `/api/v1/repos/summaries/${encodeURIComponent(summaryId)}`),
  listFavorites: () => request("GET", "/api/v1/favorites"),
  addFavorite: (payload) => request("POST", "/api/v1/favorites", { body: payload }),
  removeFavorite: (favoriteId) =>
    request("DELETE", `/api/v1/favorites/${encodeURIComponent(favoriteId)}`),
  getRecommendations: ({ limit = 6, refresh = false } = {}) =>
    request(
      "GET",
      `/api/v1/recommendations?limit=${encodeURIComponent(limit)}${refresh ? "&refresh=true" : ""}`,
    ),
  getAiChatHistory: (repo, conversationId = null) =>
    request(
      "GET",
      `/api/v1/ai/chat/history?repo=${encodeURIComponent(repo)}${
        conversationId ? `&conversation_id=${encodeURIComponent(conversationId)}` : ""
      }`,
    ),
  listAiConversations: ({ mode = "latest", q = "", repo = "", page = 1, pageSize = 10 } = {}) => {
    const params = new URLSearchParams({
      mode,
      page: String(page),
      page_size: String(pageSize),
    });
    if (q) params.set("q", q);
    if (repo) params.set("repo", repo);
    return request("GET", `/api/v1/ai/conversations?${params.toString()}`);
  },
  stopTask: (taskId) =>
    request("POST", `/api/v1/tasks/${encodeURIComponent(taskId)}/stop`, { body: {} }),
  rerunTask: (taskId) =>
    request("POST", `/api/v1/tasks/${encodeURIComponent(taskId)}/rerun`, { body: {} }),
};

/**
 * AI 对话流式请求：POST + text/event-stream。
 * @param {object} payload 请求体（repo / content / quotes / attachments）
 * @param {{onEvent?: (type: string, data: object) => void, signal?: AbortSignal}} options
 */
export async function streamAiChat(payload, options = {}) {
  let response;
  try {
    response = await fetch("/api/v1/ai/chat/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": newIdempotencyKey(),
      },
      body: JSON.stringify(payload),
      signal: options.signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(0, "NETWORK_ERROR", "AI 请求失败，请确认服务仍在运行", null);
  }
  if (!response.ok) {
    let errorPayload = null;
    try {
      errorPayload = JSON.parse(await response.text());
    } catch (error) {
      errorPayload = null;
    }
    throw new ApiError(
      response.status,
      errorPayload?.code || "HTTP_ERROR",
      errorPayload?.message || `AI 请求失败（${response.status}）`,
      errorPayload?.details || null,
    );
  }
  if (!response.body) {
    throw new ApiError(0, "STREAM_UNSUPPORTED", "当前浏览器不支持流式响应", null);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const dispatch = (raw) => {
    const eventLine = raw.split("\n").find((line) => line.startsWith("event:"));
    const dataLines = raw
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart());
    if (!eventLine || !dataLines.length) return;
    let data = null;
    try {
      data = JSON.parse(dataLines.join("\n"));
    } catch (error) {
      return;
    }
    options.onEvent?.(eventLine.slice(6).trim(), data);
  };
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r/g, "");
      let index = buffer.indexOf("\n\n");
      while (index >= 0) {
        const chunk = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        if (chunk.trim()) dispatch(chunk);
        index = buffer.indexOf("\n\n");
      }
    }
    if (buffer.trim()) dispatch(buffer);
  } finally {
    reader.releaseLock();
  }
}
