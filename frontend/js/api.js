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
  listProjectSummaries: (limit = 30) =>
    request("GET", `/api/v1/repos/summaries?limit=${encodeURIComponent(limit)}`),
  getProjectSummary: (summaryId) =>
    request("GET", `/api/v1/repos/summaries/${encodeURIComponent(summaryId)}`),
  stopTask: (taskId) =>
    request("POST", `/api/v1/tasks/${encodeURIComponent(taskId)}/stop`, { body: {} }),
  rerunTask: (taskId) =>
    request("POST", `/api/v1/tasks/${encodeURIComponent(taskId)}/rerun`, { body: {} }),
};
