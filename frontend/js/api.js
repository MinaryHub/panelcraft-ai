/** REST client. */

import { serverMessage } from "./messages.js";
import { read, write } from "./storage.js";

const TOKEN_KEY = "panelcraft_jwt";
const SERVER_KEY = "panelcraft_server";

let token = read(TOKEN_KEY);

export const hasToken = () => Boolean(token);

export function setToken(value) {
  token = value;
  write(TOKEN_KEY, value);
}

/** The mobile app ships only this interface and has to be told where the server is. */
export const isMobileApp = Boolean(window.Capacitor?.isNativePlatform?.());
export const getServer = () => (isMobileApp ? read(SERVER_KEY) : "");
export const setServer = (url) => write(SERVER_KEY, url.replace(/\/+$/, ""));

export class ApiError extends Error {
  constructor(status, message) {
    super(serverMessage(message));
    this.status = status;
  }
}

/** FastAPI reports invalid fields as a list. */
function detailText(detail, fallback) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => `${(d.loc || []).filter((part) => part !== "body").join(" › ")}: ${d.msg}`).join("\n");
  }
  return fallback;
}

async function send(path, { method = "GET", json, form, headers = {} } = {}) {
  const sentToken = token;
  // The schematics are most of a design. They are loaded one by one when they are shown.
  const init = { method, headers: { "X-Sheet-Svg": "omit", ...headers } };
  if (sentToken) init.headers.Authorization = `Bearer ${sentToken}`;
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (form) {
    init.body = new FormData();
    for (const [name, value] of Object.entries(form)) if (value) init.body.append(name, value);
  }
  let res;
  try {
    res = await fetch(getServer() + path, init);
  } catch {
    throw new ApiError(0, "The server cannot be reached. Check the connection and try again.");
  }
  if (res.ok) return res;

  const text = await res.text();
  let detail = text;
  try {
    detail = JSON.parse(text).detail;
  } catch {
    // Not JSON, for example the error page of a proxy.
  }
  if (res.status === 401 && sentToken && sentToken === token) {
    setToken("");
    window.dispatchEvent(new CustomEvent("session-ended"));
  }
  throw new ApiError(res.status, detailText(detail, `Request failed (${res.status}).`));
}

const request = async (path, options) => (await send(path, options)).json();

function url(path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== ""));
  return query.size ? `${path}?${query}` : path;
}

/** Fetch a file. A plain link could not send the session token. */
async function download(path) {
  const res = await send(path);
  const name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("Content-Disposition") || "")?.[1];
  return { blob: await res.blob(), filename: name ? decodeURIComponent(name) : path.split("/").pop() };
}

const project = (id, rest = "") => `/api/projects/${encodeURIComponent(id)}${rest}`;
const post = (json) => ({ method: "POST", json });

export const api = {
  me: () => request("/api/auth/me"),
  login: (email, password) => request("/api/auth/login", post({ email, password })),
  register: (account) => request("/api/auth/register", post(account)),
  changePassword: (current_password, new_password) => request("/api/auth/password", post({ current_password, new_password })),
  members: (tenant_id) => request(url("/api/auth/users", { tenant_id })),
  addMember: (tenant_id, member) => request(url("/api/auth/users", { tenant_id }), post(member)),
  changeMember: (tenant_id, id, access) =>
    request(url(`/api/auth/users/${encodeURIComponent(id)}`, { tenant_id }), { method: "PATCH", json: access }),

  tenants: () => request("/api/tenants"),
  saveTenant: (tenant) => request("/api/tenants", post(tenant)),
  audit: (tenant_id) => request(url("/api/audit", { tenant_id, limit: 100 })),

  projects: (tenant_id) => request(url("/api/projects", { tenant_id })),
  design: (id) => request(project(id, "/design")),
  /** ``version`` is the updated_at the change is based on. The server answers 409 if there is a newer one. */
  saveProject: (data, version = null) =>
    request("/api/projects", { ...post(data), headers: version ? { "If-Match": `"${version}"` } : {} }),
  deleteProject: (id) => request(project(id), { method: "DELETE" }),
  applyMacro: (id, macroId) => request(project(id, `/macros/${encodeURIComponent(macroId)}`), { method: "POST" }),
  moveComponents: (id, positions) => request(project(id, "/layout/positions"), post({ positions })),
  resetLayout: (id) => request(project(id, "/layout/reset"), { method: "POST" }),
  importLoads: (id, file, mode) => request(project(id, "/import/loads"), { method: "POST", form: { file, mode } }),
  exportFile: (id, format, params) => download(url(project(id, `/export/${format}`), params)),

  revisions: (id) => request(project(id, "/revisions")),
  /** ``version`` is the updated_at of the design on the screen, so that nobody stores a design that was not seen. */
  createRevision: (id, revision, version) => request(project(id, "/revisions"), { ...post(revision), headers: { "If-Match": `"${version}"` } }),
  setRevisionStatus: (id, revision, status, release_reason = "") =>
    request(project(id, `/revisions/${encodeURIComponent(revision)}/status`), { method: "PATCH", json: { status, release_reason } }),
  restoreRevision: (id, revision) => request(project(id, `/revisions/${encodeURIComponent(revision)}/restore`), { method: "POST" }),
  compareRevisions: (id, base_id, target_id) => request(url(project(id, "/revisions/diff"), { base_id, target_id })),

  catalog: (tenant_id) => request(url("/api/catalog/custom", { tenant_id })),
  importCatalog: (tenant_id, file) => request("/api/import/catalog", { method: "POST", form: { file, tenant_id } }),
  deleteCatalogItem: (tenant_id, id) => request(url(`/api/catalog/custom/${encodeURIComponent(id)}`, { tenant_id }), { method: "DELETE" }),
  partPhotos: (tenant_id) => request(url("/api/parts/photos", { tenant_id })),
  partPhoto: async (id) => (await send(`/api/parts/photos/${encodeURIComponent(id)}`)).blob(),
  savePartPhoto: (tenant_id, manufacturer, part_number, file) =>
    request("/api/parts/photos", { method: "POST", form: { tenant_id, manufacturer, part_number, file } }),
  makerPhotos: (tenant_id, parts) => request("/api/parts/photos/makers", post({ tenant_id, parts })),
  deletePartPhoto: (id) => request(`/api/parts/photos/${encodeURIComponent(id)}`, { method: "DELETE" }),
  template: (kind) => download(`/api/templates/${kind}`),
  macros: () => request("/api/macros"),
  companyMacros: (tenant_id) => request(url("/api/macros/custom", { tenant_id })),
  saveCompanyMacro: (macro) => request("/api/macros/custom", post(macro)),
  deleteCompanyMacro: (id) => request(`/api/macros/custom/${encodeURIComponent(id)}`, { method: "DELETE" }),

  parseSpec: (spec) => request("/api/copilot/parse", post(spec)),
  parseSpecFile: (tenant_id, file, project_name) =>
    request("/api/copilot/parse-pdf", { method: "POST", form: { file, tenant_id, project_name } }),
  interlock: (id, requirement_text) => request(project(id, "/copilot/interlock"), post({ requirement_text })),
  llmConfig: (tenant_id) => request(url("/api/llm/config", { tenant_id })),
  saveLlmConfig: (tenant_id, config) => request(url("/api/llm/config", { tenant_id }), post(config)),
  testLlmConfig: (tenant_id, config) => request(url("/api/llm/test", { tenant_id }), post(config)),

  version: () => request("/api/version"),
  saveUpdateConfig: (config) => request("/api/update/config", post(config)),
  checkUpdates: (config) => request("/api/update/check", config ? post(config) : { method: "POST" }),
  mcpInfo: () => request("/mcp"),
  mcpCall: (name, args) =>
    request("/mcp", post({ jsonrpc: "2.0", id: Date.now(), method: "tools/call", params: { name, arguments: args } })),
};
