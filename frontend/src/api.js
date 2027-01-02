// Thin client for the FastAPI JSON API.
async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
  });

  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail;
    } catch {
      // Response was not JSON.
    }

    throw new Error(
      typeof detail === "string" && detail
        ? detail
        : `Request failed (${response.status})`
    );
  }

  if (response.status === 204) return null;
  return response.json();
}

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  // Authentication and account
  signup: (name, email, password) =>
    request("/api/auth/signup", json("POST", { name, email, password })),

  login: (email, password) =>
    request("/api/auth/login", json("POST", { email, password })),

  logout: () =>
    request("/api/auth/logout", { method: "POST" }),

  me: () => request("/api/auth/me"),

  dashboard: () => request("/api/account/dashboard"),

  // Existing drawing-checking features
  meta: () => request("/api/meta"),

  check(file, category, useHistory, imageKind = "drawing", previous = null) {
    const form = new FormData();
    form.append("file", file);
    if (previous) form.append("previous", previous);
    form.append("category", category);
    form.append("use_history", String(useHistory));
    form.append("image_kind", imageKind);
    return request("/api/check", { method: "POST", body: form });
  },

  runs: () => request("/api/runs"),
  acceptance: () => request("/api/metrics/acceptance"),
  reportUrl: (id) => `/api/runs/${id}/report.pdf`,
  pdfPageUrl: (id, page) => `/api/runs/${id}/pages/${page}.png`,

  confirmDrawing: (id, engineer) =>
    request(`/api/runs/${id}/confirm-drawing`, json("POST", { engineer })),

  run: (id) => request(`/api/runs/${id}`),

  deleteRun: (id) =>
    request(`/api/runs/${id}`, { method: "DELETE" }),

  setStatus: (id, findingId, status, note = "", reviewer = "") =>
    request(
      `/api/runs/${id}/findings/${encodeURIComponent(findingId)}`,
      json("PATCH", { status, note, reviewer })
    ),

  signOff: (id, engineer) =>
    request(`/api/runs/${id}/signoff`, json("POST", { engineer })),

  history: () => request("/api/history"),

  addHistory(file, drawingId, category) {
    const form = new FormData();
    form.append("file", file);
    form.append("drawing_id", drawingId);
    form.append("category", category);
    return request("/api/history", { method: "POST", body: form });
  },

  deleteHistory: (id) =>
    request(`/api/history/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  getAuditHistory: (id) =>
    request(`/api/runs/${id}/audit`),
};

export const formatTime = (seconds) =>
  seconds
    ? new Date(seconds * 1000).toLocaleString([], {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "";