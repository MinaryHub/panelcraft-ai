/** REST API client for the PanelCraft AI backend */

import { getLang } from "./i18n.js";

// ---------------------------------------------------------------------------
// Server address. The web UI and the desktop app are served by the backend itself
// (same origin → empty base). The Android app bundles only the UI, so it talks to a
// PanelCraft AI server whose URL the user enters once (Tools → Server connection).
// ---------------------------------------------------------------------------

const API_BASE_KEY = "panelcraft_api_base";

/** True inside the Capacitor Android/iOS shell (UI files bundled in the app). */
export function isNativeShell() {
  return Boolean(globalThis.Capacitor?.isNativePlatform?.());
}

export function normalizeServerUrl(raw) {
  const v = String(raw || "").trim().replace(/\/+$/, "");
  if (!v) return "";
  const url = new URL(/^https?:\/\//i.test(v) ? v : `https://${v}`);
  if (!/^https?:$/.test(url.protocol)) throw new Error("http(s) only");
  return url.origin + url.pathname.replace(/\/+$/, "");
}

export function getApiBase() {
  try {
    return localStorage.getItem(API_BASE_KEY) || "";
  } catch {
    return "";
  }
}

export function setApiBase(url) {
  try {
    if (url) localStorage.setItem(API_BASE_KEY, url);
    else localStorage.removeItem(API_BASE_KEY);
  } catch {
    // ignore
  }
}

/** Prefix an absolute API path ("/api/...", "/mcp") with the configured server, if any. */
export function apiUrl(path) {
  return getApiBase() + path;
}

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Turn a FastAPI/pydantic 422 entry into a readable message, e.g. "Row 3 · quantity: …". */
function formatValidationIssue(d) {
  const loc = (d.loc || []).filter((x) => x !== "body");
  const ko = getLang() === "ko";
  let where = loc.join(".");
  if (loc[0] === "loads" && Number.isInteger(loc[1])) {
    where = `${ko ? `${loc[1] + 1}번째 행` : `Row ${loc[1] + 1}`}${loc[2] ? ` · ${loc.slice(2).join(".")}` : ""}`;
  }
  const msg = String(d.msg || "").replace(/^Value error, /, "");
  return where ? `${where}: ${msg}` : msg;
}

async function request(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    "X-Lang": getLang(),
    // Ask for designs without embedded SVG drawings; views fetch the one they show.
    "X-Design-Lite": "1",
    ...(options.headers || {}),
  };

  let res;
  try {
    res = await fetch(apiUrl(url), { ...options, headers });
  } catch {
    throw new ApiError(
      getLang() === "ko"
        ? "네트워크 오류 — PanelCraft AI 백엔드가 실행 중인지 확인하세요."
        : "Network error — check that the PanelCraft AI backend is running.",
      0
    );
  }
  if (!res.ok) {
    let msg = await res.text();
    try {
      const parsed = JSON.parse(msg);
      if (parsed.detail) {
        msg = Array.isArray(parsed.detail)
          ? parsed.detail.map(formatValidationIssue).join("; ")
          : String(parsed.detail);
      }
    } catch {
      // keep raw
    }
    throw new ApiError(`(${res.status}) ${msg}`, res.status);
  }
  return res.json();
}

export const api = {
  // Interactive 2D Mounting Plate Layout Drag & Reset
  saveLayoutPositions: (projectId, positions) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/layout/positions`, {
      method: "POST",
      body: JSON.stringify({ positions }),
    }),
  resetLayoutPositions: (projectId) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/layout/reset`, { method: "POST" }),

  // Model Context Protocol (MCP) Streamable HTTP Client
  getMcpInfo: () => request("/mcp"),
  callMcpRpc: (rpcPayload) =>
    request("/mcp", { method: "POST", body: JSON.stringify(rpcPayload) }),

  // Version, Auto-Update & GitHub Community
  getVersionInfo: () => request("/api/version"),
  getUpdateConfig: () => request("/api/update/config"),
  saveUpdateConfig: (cfg) =>
    request("/api/update/config", { method: "POST", body: JSON.stringify(cfg) }),
  checkUpdates: (cfg = null) =>
    request("/api/update/check", {
      method: "POST",
      body: cfg ? JSON.stringify(cfg) : undefined,
    }),

  // Multi-Tenant Organizations
  listTenants: () => request("/api/tenants"),
  createTenant: (tenant) =>
    request("/api/tenants", { method: "POST", body: JSON.stringify(tenant) }),

  // Standard & Company EPLAN .ema Circuit Macro Library & Audit Logs
  listMacros: () => request("/api/macros"),
  listCustomMacros: (tenantId = null) =>
    request(tenantId ? `/api/macros/custom?tenant_id=${encodeURIComponent(tenantId)}` : "/api/macros/custom"),
  saveCustomMacro: (payload) =>
    request("/api/macros/custom", { method: "POST", body: JSON.stringify(payload) }),
  deleteCustomMacro: (macroId) =>
    request(`/api/macros/custom/${encodeURIComponent(macroId)}`, { method: "DELETE" }),
  exportEmaUrl: (projectId, macroFile = null) =>
    apiUrl(
      `/api/projects/${encodeURIComponent(projectId)}/export/eplan_ema?${new URLSearchParams(
        macroFile ? { macro_file: macroFile, lang: getLang() } : { lang: getLang() }
      )}`
    ),
  applyMacro: (projectId, macroId) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/macros/${encodeURIComponent(macroId)}`, {
      method: "POST",
    }),
  listAuditLogs: (tenantId = null) =>
    request(tenantId ? `/api/audit?tenant_id=${encodeURIComponent(tenantId)}` : "/api/audit"),

  // Projects (Tenant-Scoped)
  listProjects: (tenantId = null) =>
    request(tenantId ? `/api/projects?tenant_id=${encodeURIComponent(tenantId)}` : "/api/projects"),
  getDesign: (projectId) => request(`/api/projects/${encodeURIComponent(projectId)}/design`),
  saveProject: (project) =>
    request("/api/projects", {
      method: "POST",
      body: JSON.stringify(project),
    }),
  deleteProject: (projectId) =>
    request(`/api/projects/${encodeURIComponent(projectId)}`, { method: "DELETE" }),

  // Excel / CSV Importers & Custom Company Catalog (Tenant-Scoped)
  importLoadsFile: (projectId, file, mode = "replace") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    return request(`/api/projects/${encodeURIComponent(projectId)}/import/loads`, {
      method: "POST",
      body: fd,
    });
  },
  listCustomCatalog: (tenantId = null) =>
    request(tenantId ? `/api/catalog/custom?tenant_id=${encodeURIComponent(tenantId)}` : "/api/catalog/custom"),
  importCatalogFile: (file, tenantId = "TENANT-KBAT") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tenant_id", tenantId);
    return request("/api/import/catalog", {
      method: "POST",
      body: fd,
    });
  },
  deleteCustomCatalogItem: (itemId, tenantId = null) =>
    request(
      tenantId
        ? `/api/catalog/custom/${encodeURIComponent(itemId)}?tenant_id=${encodeURIComponent(tenantId)}`
        : `/api/catalog/custom/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  templateUrl: (kind) => apiUrl(`/api/templates/${encodeURIComponent(kind)}?lang=${getLang()}`),

  // External / Local LLM Gateway & Copilot
  getLlmConfig: () => request("/api/llm/config"),
  saveLlmConfig: (cfg) =>
    request("/api/llm/config", { method: "POST", body: JSON.stringify(cfg) }),
  testLlmConfig: (cfg) =>
    request("/api/llm/test", { method: "POST", body: JSON.stringify(cfg) }),

  parseCopilot: (payload) =>
    request("/api/copilot/parse", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  parsePdfCopilot: (file, projectName = "", tenantId = "TENANT-KBAT") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tenant_id", tenantId);
    if (projectName) fd.append("project_name", projectName);
    return request("/api/copilot/parse-pdf", {
      method: "POST",
      body: fd,
    });
  },
  generateInterlock: (projectId, requirementText) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/copilot/interlock`, {
      method: "POST",
      body: JSON.stringify({ requirement_text: requirementText }),
    }),

  // Revisions, Status Promotion, Rollback & ECN Diff
  listRevisions: (projectId) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/revisions`),
  createRevision: (projectId, payload) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/revisions`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateRevisionStatus: (projectId, revId, status) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  restoreRevision: (projectId, revId) =>
    request(`/api/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revId)}/restore`, {
      method: "POST",
    }),
  diffRevisions: (projectId, baseId, targetId) =>
    request(
      `/api/projects/${encodeURIComponent(projectId)}/revisions/diff?base_id=${encodeURIComponent(baseId)}&target_id=${encodeURIComponent(targetId)}`
    ),

  // Artifact Exporters
  exportUrl: (projectId, fmt, params = {}) => {
    const base = `/api/projects/${encodeURIComponent(projectId)}/export/${fmt}`;
    const qs = new URLSearchParams(
      Object.entries({ ...params, lang: getLang() }).filter(([, v]) => v !== null && v !== undefined && v !== false)
    ).toString();
    return apiUrl(`${base}?${qs}`);
  },
  health: () => request("/api/health"),
};
