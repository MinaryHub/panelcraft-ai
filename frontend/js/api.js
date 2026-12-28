/** REST API client for PanelCraft AI backend (with JWT Auth & RBAC support) */

import { tr } from "./i18n.js";

const TOKEN_KEY = "panelcraft_jwt";

export function getAuthToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function setAuthToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore
  }
}

/** Inside the Android app the page is bundled, so the company server has to be configured. */
export function isNativeApp() {
  return Boolean(globalThis.Capacitor?.isNativePlatform?.());
}

const SERVER_KEY = "panelcraft_server";

export function getServerUrl() {
  if (!isNativeApp()) return "";
  try {
    return localStorage.getItem(SERVER_KEY) || "";
  } catch {
    return "";
  }
}

export function setServerUrl(url) {
  const clean = url.trim().replace(/\/+$/, "");
  if (!/^https:\/\/[^/\s]+$/.test(clean)) throw new Error("서버 주소는 https:// 로 시작해야 합니다. (Server address must start with https://)");
  localStorage.setItem(SERVER_KEY, clean);
}

function errorText(status, body) {
  try {
    const { detail } = JSON.parse(body);
    if (Array.isArray(detail)) return detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join(" / ");
    if (detail) return String(detail);
  } catch {
    // not JSON
  }
  return `(${status}) ${body.slice(0, 200)}`;
}

async function send(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const token = getAuthToken();
  const headers = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };
  let res;
  try {
    res = await fetch(getServerUrl() + url, { ...options, headers });
  } catch {
    const err = new Error(tr("The server cannot be reached. Check the connection.", "서버에 연결할 수 없습니다. 연결 상태를 확인하세요."));
    err.offline = true;
    throw err;
  }
  if (!res.ok) {
    const err = new Error(errorText(res.status, await res.text()));
    err.status = res.status;
    if (res.status === 401 && !url.startsWith("/api/auth/login")) {
      document.dispatchEvent(new CustomEvent("panelcraft:signed-out", { detail: err.message }));
    }
    throw err;
  }
  return res;
}

async function request(url, options = {}) {
  return (await send(url, options)).json();
}

/** Download through fetch: a plain link cannot carry the access token. */
export async function download(url) {
  const res = await send(url);
  const disposition = res.headers.get("Content-Disposition") || "";
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1];
  const name = utf8 ? decodeURIComponent(utf8) : /filename="([^"]+)"/i.exec(disposition)?.[1] || "download";
  const href = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = href;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 60_000);
  return name;
}

export const api = {
  // Authentication & RBAC
  login: (email, password) =>
    request("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  register: (payload) =>
    request("/api/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  authMe: () => request("/api/auth/me"),
  listUsers: (tenantId = null) =>
    request(tenantId ? `/api/auth/users?tenant_id=${encodeURIComponent(tenantId)}` : "/api/auth/users"),

  createUser: (payload) => request("/api/auth/users", { method: "POST", body: JSON.stringify(payload) }),
  updateUser: (userId, changes) =>
    request(`/api/auth/users/${encodeURIComponent(userId)}`, { method: "PATCH", body: JSON.stringify(changes) }),
  deleteUser: (userId) => request(`/api/auth/users/${encodeURIComponent(userId)}`, { method: "DELETE" }),
  changePassword: (currentPassword, newPassword) =>
    request("/api/auth/password", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),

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
    macroFile
      ? `/api/projects/${encodeURIComponent(projectId)}/export/eplan_ema?macro_file=${encodeURIComponent(macroFile)}`
      : `/api/projects/${encodeURIComponent(projectId)}/export/eplan_ema`,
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
  /** Like saveProject, but refused when the number is already in use. */
  createProject: (project) => request("/api/projects?create=true", { method: "POST", body: JSON.stringify(project) }),
  /** mode: "new" keeps a project that has the same number, "replace" overwrites it */
  openProjectFile: (file, tenantId, mode) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tenant_id", tenantId);
    fd.append("mode", mode);
    return request("/api/projects/open", { method: "POST", body: fd });
  },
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
  importCatalogFile: (file, tenantId) => {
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
  // Photos of real products, one per manufacturer and part number of the organization
  getPartPhoto: async (photoId) => (await send(`/api/parts/photos/${encodeURIComponent(photoId)}`)).blob(),
  savePartPhoto: (tenantId, manufacturer, partNumber, blob) => {
    const fd = new FormData();
    fd.append("file", blob, "photo.jpg");
    fd.append("tenant_id", tenantId);
    fd.append("manufacturer", manufacturer);
    fd.append("part_number", partNumber);
    return request("/api/parts/photos", { method: "POST", body: fd });
  },
  /** Photos from the manufacturers' sites, fetched by the server. parts: [{ manufacturer, part_number }] */
  fetchMakerPhotos: (tenantId, parts) => request("/api/parts/photos/makers", { method: "POST", body: JSON.stringify({ tenant_id: tenantId, parts }) }),
  deletePartPhoto: (photoId) => request(`/api/parts/photos/${encodeURIComponent(photoId)}`, { method: "DELETE" }),
  templateUrl: (kind) => `/api/templates/${encodeURIComponent(kind)}`,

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
  parsePdfCopilot: (file, projectName, tenantId, projectId = null) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("tenant_id", tenantId);
    if (projectName) fd.append("project_name", projectName);
    if (projectId) fd.append("project_id", projectId);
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
  updateRevisionStatus: (projectId, revId, status, waiverReason = "") =>
    request(`/api/projects/${encodeURIComponent(projectId)}/revisions/${encodeURIComponent(revId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, waiver_reason: waiverReason }),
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
      Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== false)
    ).toString();
    return qs ? `${base}?${qs}` : base;
  },
};
