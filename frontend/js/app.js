/** PanelCraft AI — Main Workspace Controller (EN default / KO toggle, Auto-Updater, GitHub Community, PWA) */

import { api, getApiBase, isNativeShell, normalizeServerUrl, setApiBase } from "./api.js";
import { applyStaticTranslations, getLang, setLang, t } from "./i18n.js";
import { captureViewState, confirmDialog, esc, restoreViewState, withBusy } from "./util.js";
import { downloadUrl, installFileHandling, saveBlob } from "./files.js";
import { renderBomView } from "./components/bomView.js";
import { renderIoPlcView } from "./components/ioPlcView.js";
import { renderLayoutView } from "./components/layoutView.js";
import { renderLoadsView, revealLoad } from "./components/loadTable.js";
import { renderRevisionsView } from "./components/revisionView.js";
import { renderSchematicView } from "./components/schematicView.js";
import { renderVerifyView } from "./components/verifyView.js";

const TABS = ["loads", "bom", "io", "schematic", "layout", "verify", "revisions"];
const LAST_PROJECT_KEY = "panelcraft_last_project";
const LAST_TENANT_KEY = "panelcraft_last_tenant";

const safeStorage = {
  get(k) {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set(k, v) {
    try {
      localStorage.setItem(k, v);
    } catch {
      // ignore
    }
  },
};

const initialTab = (() => {
  const h = location.hash.replace("#", "");
  return TABS.includes(h) ? h : "loads";
})();

const state = {
  tenants: [],
  activeTenantId: null,
  projects: [],
  activeProjectId: null,
  design: null,
  /** Latest locally-edited project not yet confirmed by the server (optimistic). */
  workingProject: null,
  activeTab: initialTab,
  llmConfig: null,
  versionInfo: null,
};

const $ = (id) => document.getElementById(id);
const elTenantSelect = $("tenantSelect");
const elProjectSelect = $("projectSelect");
const elQuickVendor = $("quickVendorSelect");
const elQuickPlc = $("quickPlcSelect");
const elSummaryStrip = $("summaryStrip");
const elViewContainer = $("viewContainer");
const elBadgeIo = $("badgeIoCount");
const elBadgeRule = $("badgeRuleStatus");
const elSyncDot = $("syncDot");
const elSyncText = $("syncText");
const elLlmLabel = $("llmStatusLabel");
const elVersionPill = $("btnOpenUpdate");
const elToast = $("toast");
const elToastText = $("toastText");
const elToastAction = $("toastAction");

// ---------------------------------------------------------------------------
// Toasts (typed, with optional action such as Undo)
// ---------------------------------------------------------------------------

let toastTimer = null;
/**
 * showToast(msg) | showToast(msg, "error") | showToast(msg, { type, actionLabel, onAction, duration })
 */
function showToast(msg, opts = {}) {
  const o = typeof opts === "string" ? { type: opts } : opts;
  const type = o.type || (/^\(\d{3}\)/.test(String(msg)) ? "error" : "info");
  elToastText.textContent = msg;
  elToast.className = `toast toast-${type}`;
  elToast.setAttribute("role", type === "error" ? "alert" : "status");
  if (o.actionLabel && o.onAction) {
    elToastAction.hidden = false;
    elToastAction.textContent = o.actionLabel;
    elToastAction.onclick = () => {
      elToast.hidden = true;
      o.onAction();
    };
  } else {
    elToastAction.hidden = true;
    elToastAction.onclick = null;
  }
  elToast.hidden = false;
  clearTimeout(toastTimer);
  const duration = o.duration ?? (type === "error" ? 7000 : o.actionLabel ? 6000 : 3200);
  toastTimer = setTimeout(() => (elToast.hidden = true), duration);
}
elToastText.addEventListener("click", () => (elToast.hidden = true));

// ---------------------------------------------------------------------------
// Sync indicator
// ---------------------------------------------------------------------------

let syncDepth = 0;
function setSyncState(syncing) {
  syncDepth = Math.max(0, syncDepth + (syncing ? 1 : -1));
  const busy = syncDepth > 0;
  elSyncDot.classList.toggle("syncing", busy);
  elSyncText.textContent = busy ? t("syncing") : t("syncDone");
  document.body.classList.toggle("is-syncing", busy);
}

function updateLlmBadge(cfg) {
  if (!cfg) return;
  if (cfg.provider === "builtin") elLlmLabel.textContent = t("llmBuiltin");
  else if (cfg.provider === "ollama") elLlmLabel.textContent = `Ollama · ${cfg.model}`;
  else elLlmLabel.textContent = `API · ${cfg.model}`;
}

function syncLangButtons() {
  const lang = getLang();
  for (const [id, code] of [["btnLangEn", "en"], ["btnLangKo", "ko"]]) {
    const b = $(id);
    b.classList.toggle("active", lang === code);
    b.setAttribute("aria-pressed", String(lang === code));
  }
  applyStaticTranslations();
  updateLlmBadge(state.llmConfig);
  if ($("themeMeta")) $("themeMeta").textContent = t(`theme${currentTheme()[0].toUpperCase()}${currentTheme().slice(1)}`);
  elSyncText.textContent = syncDepth > 0 ? t("syncing") : t("syncDone");
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

const TILE_TARGET = ["bom", "layout", "io", "bom", "verify"];

function renderSummaryStrip() {
  if (!state.design) return;
  const { power_summary: s, bom_total_krw, plc_channels, rule_checks, panel_layout, project } = state.design;
  const errCnt = rule_checks.filter((r) => r.severity === "ERROR").length;
  const warnCnt = rule_checks.filter((r) => r.severity === "WARNING").length;

  const tiles = [
    [t("kpiPowerTitle"), `${s.total_connected_kw} kW · ${s.main_breaker_rating_a}AT`, `${s.main_breaker_part} (${s.main_wire_sq} SQ)`, ""],
    [t("kpiSmpsTitle"), `${s.total_dc24v_current_a}A · ${panel_layout.utilization_pct}%`, `${t("kpiHeat")} ${s.total_heat_loss_w}W · ${s.enclosure_part}`, ""],
    [t("kpiIoTitle"), `${plc_channels.length} pt`, `${project.settings.plc_vendor} · ${state.design.plc_modules.length} ${t("kpiSlots")}`, ""],
    [t("kpiBomTitle"), `₩${bom_total_krw.toLocaleString()}`, `${state.design.bom.length} ${t("kpiItems")} · ${project.settings.preferred_vendor}`, "color:var(--accent-blue)"],
    [
      t("kpiVerifyTitle"),
      errCnt > 0 ? `${errCnt} ERROR` : warnCnt > 0 ? `${warnCnt} WARN` : t("allPass"),
      `${project.settings.standard_profile} ${t("kpiStdChecked")}`,
      `color:${errCnt > 0 ? "var(--err-red)" : warnCnt > 0 ? "var(--warn-amber)" : "var(--ok-green)"}`,
    ],
  ];

  elSummaryStrip.innerHTML = tiles
    .map(
      ([label, value, sub, style], i) => `
      <button type="button" class="metric-tile" data-goto="${TILE_TARGET[i]}">
        <span class="metric-label">${esc(label)}</span>
        <span class="metric-value" style="${style}">${esc(value)}</span>
        <span class="metric-sub" title="${esc(sub)}">${esc(sub)}</span>
      </button>`
    )
    .join("");

  elBadgeIo.textContent = String(plc_channels.length);
  elBadgeRule.className = "nav-badge";
  if (errCnt > 0) {
    elBadgeRule.textContent = `${errCnt} ERR`;
    elBadgeRule.classList.add("err");
  } else if (warnCnt > 0) {
    elBadgeRule.textContent = `${warnCnt} WARN`;
    elBadgeRule.classList.add("warn");
  } else {
    elBadgeRule.textContent = "PASS";
    elBadgeRule.classList.add("ok");
  }
}

elSummaryStrip.addEventListener("click", (e) => {
  const tile = e.target.closest("[data-goto]");
  if (tile) switchTab(tile.dataset.goto);
});

let renderSeq = 0;
async function renderActiveView({ keepState = true } = {}) {
  if (!state.design) return;
  const seq = ++renderSeq;
  const viewState = keepState ? captureViewState(elViewContainer) : null;
  renderSummaryStrip();

  elQuickVendor.value = state.design.project.settings.preferred_vendor;
  elQuickPlc.value = state.design.project.settings.plc_vendor;

  // Async views receive an isCurrent() guard so a slower, older render can
  // never overwrite a newer one.
  const isCurrent = () => seq === renderSeq;
  try {
    switch (state.activeTab) {
      case "loads":
        await renderLoadsView(elViewContainer, state.design, handleUpdateProject, handleReloadDesign, showToast, isCurrent);
        break;
      case "bom":
        renderBomView(elViewContainer, state.design);
        break;
      case "io":
        renderIoPlcView(elViewContainer, state.design, showToast);
        break;
      case "schematic":
        renderSchematicView(elViewContainer, state.design);
        break;
      case "layout":
        renderLayoutView(elViewContainer, state.design, handleReloadDesign, showToast);
        break;
      case "verify":
        renderVerifyView(elViewContainer, state.design, navigateToTarget);
        break;
      case "revisions":
        await renderRevisionsView(elViewContainer, state.design, handleReloadDesign, showToast, isCurrent);
        break;
    }
  } catch (err) {
    showToast(err.message, "error");
    return;
  }
  if (seq === renderSeq) restoreViewState(elViewContainer, viewState);
}

function setActiveTab(tab, { focus = false } = {}) {
  state.activeTab = tab;
  document.querySelectorAll(".nav-item").forEach((b) => {
    const on = b.dataset.tab === tab;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
    if (on && focus) b.focus();
    // On phones the step bar scrolls horizontally — keep the active step visible.
    if (on && b.parentElement.scrollWidth > b.parentElement.clientWidth) b.scrollIntoView({ block: "nearest", inline: "center" });
  });
  if (location.hash !== `#${tab}`) history.replaceState(null, "", `#${tab}`);
}

function switchTab(tab, { focus = false } = {}) {
  if (!TABS.includes(tab)) return Promise.resolve();
  setActiveTab(tab, { focus });
  window.scrollTo({ top: 0 });
  return renderActiveView({ keepState: false });
}

/**
 * Jump from a verification finding to the thing it is about:
 * a load row, a mounted device on the 2D plate, a PLC rack slot, or the enclosure.
 */
async function navigateToTarget(target) {
  if (!state.design || !target) return;
  const tgt = String(target).trim();
  const load = state.design.project.loads.find((l) => l.tag === tgt);
  const slot = /^PLC Slot (\d+)$/i.exec(tgt);
  const onPlate = (state.design.panel_layout?.components || []).some((c) => c.tag === tgt);
  let tab = "loads";
  let selector = null;
  if (load) {
    selector = `tr[data-row="${CSS.escape(load.id)}"]`;
    revealLoad(load.id); // large lists are paged/filtered — make sure the row is rendered
  }
  else if (slot) {
    tab = "io";
    selector = `.plc-slot[data-slot="${slot[1]}"]`;
  } else if (/^PLC$/i.test(tgt)) {
    tab = "io";
    selector = ".plc-rack";
  } else if (onPlate) {
    tab = "layout";
    selector = `.layout-comp[data-device="${CSS.escape(tgt)}"]`;
  } else if (tgt.startsWith("=")) {
    tab = "bom";
    selector = "#thermalPanel";
  }
  await switchTab(tab);
  if (!selector) return;
  // Drawings (2D layout) load asynchronously after the view renders — wait briefly.
  let el = elViewContainer.querySelector(selector);
  for (let i = 0; !el && i < 30; i++) {
    await new Promise((r) => setTimeout(r, 100));
    el = elViewContainer.querySelector(selector);
  }
  if (!el) return;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.remove("flash-highlight");
  void el.getBoundingClientRect(); // restart the animation
  el.classList.add("flash-highlight");
  setTimeout(() => el.classList.remove("flash-highlight"), 2600);
  if (load) el.querySelector('[data-field="tag"]')?.focus({ preventScroll: true });
}

// ---------------------------------------------------------------------------
// Tenants & Projects
// ---------------------------------------------------------------------------

async function refreshTenantList(selectTenantId = null) {
  state.tenants = await api.listTenants();
  elTenantSelect.innerHTML = state.tenants
    .map((org) => `<option value="${esc(org.id)}">${esc(org.name)}</option>`)
    .join("");
  const remembered = safeStorage.get(LAST_TENANT_KEY);
  const has = (id) => id && state.tenants.some((x) => x.id === id);
  const targetTenant =
    (has(selectTenantId) && selectTenantId) ||
    (has(state.activeTenantId) && state.activeTenantId) ||
    (has(remembered) && remembered) ||
    state.tenants[0]?.id;
  if (targetTenant) {
    state.activeTenantId = targetTenant;
    elTenantSelect.value = targetTenant;
    safeStorage.set(LAST_TENANT_KEY, targetTenant);
    await refreshProjectList();
  }
}

function projectLabel(p) {
  return `${p.name} (${p.id})`;
}

async function refreshProjectList(selectId = null, preloadedDesign = null) {
  state.projects = await api.listProjects(state.activeTenantId);
  elProjectSelect.innerHTML = state.projects
    .map((p) => `<option value="${esc(p.id)}">${esc(projectLabel(p))}</option>`)
    .join("");

  const has = (id) => id && state.projects.some((p) => p.id === id);
  const remembered = safeStorage.get(LAST_PROJECT_KEY);
  const targetId =
    (has(selectId) && selectId) ||
    (has(state.activeProjectId) && state.activeProjectId) ||
    (has(remembered) && remembered) ||
    state.projects[0]?.id;
  if (targetId) {
    elProjectSelect.value = targetId;
    await loadProject(targetId, preloadedDesign?.project?.id === targetId ? preloadedDesign : null);
  } else {
    state.design = null;
    elSummaryStrip.innerHTML = "";
    elViewContainer.innerHTML = `<div class="empty-state">${esc(t("noProjects"))}</div>`;
  }
}

async function loadProject(projectId, preloadedDesign = null) {
  setSyncState(true);
  try {
    if (editHistory.projectId !== projectId) resetHistory(projectId);
    state.activeProjectId = projectId;
    state.workingProject = null;
    safeStorage.set(LAST_PROJECT_KEY, projectId);
    // Reuse a design the server just computed (e.g. from a save) instead of recomputing it.
    state.design = preloadedDesign || (await api.getDesign(projectId));
    await renderActiveView({ keepState: false });
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    setSyncState(false);
  }
}

// ---------------------------------------------------------------------------
// Undo / Redo (U5): snapshots of the project before each change, per project.
// Covers inline edits, adds/removes, vendor/PLC switches and server-side changes
// that return a new design (macro insert, imports, layout moves, restores).
// ---------------------------------------------------------------------------

const HISTORY_LIMIT = 50;
const editHistory = { projectId: null, undo: [], redo: [] };

function resetHistory(projectId) {
  editHistory.projectId = projectId;
  editHistory.undo = [];
  editHistory.redo = [];
  updateHistoryButtons();
}

function pushHistory(previousProject) {
  if (!previousProject || previousProject.id !== editHistory.projectId) return;
  editHistory.undo.push(structuredClone(previousProject));
  if (editHistory.undo.length > HISTORY_LIMIT) editHistory.undo.shift();
  editHistory.redo = [];
  updateHistoryButtons();
}

function updateHistoryButtons() {
  const u = document.getElementById("btnUndo");
  const r = document.getElementById("btnRedo");
  if (u) u.disabled = editHistory.undo.length === 0;
  if (r) r.disabled = editHistory.redo.length === 0;
}

function stepHistory(direction) {
  if (!state.design) return;
  const from = direction < 0 ? editHistory.undo : editHistory.redo;
  const to = direction < 0 ? editHistory.redo : editHistory.undo;
  const target = from.pop();
  if (!target) return;
  to.push(structuredClone(state.workingProject || state.design.project));
  updateHistoryButtons();
  handleUpdateProject(target, { recordHistory: false, silent: true }).then(() =>
    showToast(direction < 0 ? t("toastUndone") : t("toastRedone"))
  );
}

async function handleReloadDesign(precomputedDesign = null) {
  if (precomputedDesign) {
    if (state.design && precomputedDesign.project?.id === state.design.project.id) pushHistory(state.design.project);
    state.design = precomputedDesign;
    state.workingProject = null;
    await renderActiveView();
    return;
  }
  if (state.activeProjectId) {
    setSyncState(true);
    try {
      state.design = await api.getDesign(state.activeProjectId);
      state.workingProject = null;
      await renderActiveView();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setSyncState(false);
    }
  }
}

// Serialized, coalescing save queue.
// Each edit is applied to the latest *local* project (so rapid consecutive
// edits never overwrite each other with stale copies), and only the newest
// pending state is sent once the previous request has completed.
let saveChain = Promise.resolve();
let saveSeq = 0;

function handleUpdateProject(update, { silent = false, recordHistory = true } = {}) {
  if (!state.design) return Promise.resolve();
  const base = state.workingProject || state.design.project;
  if (recordHistory) pushHistory(base);
  let next;
  if (typeof update === "function") {
    next = structuredClone(base);
    update(next);
  } else {
    next = update;
  }
  state.workingProject = next;
  const seq = ++saveSeq;
  setSyncState(true);

  saveChain = saveChain.then(async () => {
    try {
      if (seq !== saveSeq) return; // superseded — a newer queued save carries this edit too
      const sent = state.workingProject;
      const design = await api.saveProject(sent);
      if (seq !== saveSeq) return;
      state.design = design;
      state.workingProject = null;
      const opt = [...elProjectSelect.options].find((o) => o.value === sent.id);
      if (opt) opt.textContent = projectLabel(sent);
      await renderActiveView();
      if (!silent) showToast(t("toastSsotUpdated"), "success");
    } catch (err) {
      showToast(err.message, "error");
      if (seq === saveSeq) {
        state.workingProject = null;
        await handleReloadDesign(); // resync UI with server truth
      }
    } finally {
      setSyncState(false);
    }
  });
  return saveChain;
}

// ---------------------------------------------------------------------------
// Language switcher (Default: EN)
// ---------------------------------------------------------------------------

function changeLang(lang) {
  if (lang === getLang()) return;
  setLang(lang);
  syncLangButtons();
  // Server-generated texts (rule checks, BOM categories, I/O comments) are localized too.
  handleReloadDesign();
}

$("btnLangEn").addEventListener("click", () => changeLang("en"));
$("btnLangKo").addEventListener("click", () => changeLang("ko"));

// ---------------------------------------------------------------------------
// Topbar & Sidebar events
// ---------------------------------------------------------------------------

elTenantSelect.addEventListener("change", async () => {
  state.activeTenantId = elTenantSelect.value;
  state.activeProjectId = null;
  safeStorage.set(LAST_TENANT_KEY, state.activeTenantId);
  try {
    await refreshProjectList();
    showToast(t("toastSwitchedOrg", { name: elTenantSelect.selectedOptions[0]?.textContent || "" }));
  } catch (err) {
    showToast(err.message, "error");
  }
});

elProjectSelect.addEventListener("change", () => loadProject(elProjectSelect.value));
$("btnUndo").addEventListener("click", () => stepHistory(-1));
$("btnRedo").addEventListener("click", () => stepHistory(1));

// Warn before leaving while an edit is still being saved.
window.addEventListener("beforeunload", (e) => {
  if (state.workingProject || syncDepth > 0) {
    e.preventDefault();
    e.returnValue = "";
  }
});

elQuickVendor.addEventListener("change", () => {
  const v = elQuickVendor.value;
  handleUpdateProject((p) => (p.settings.preferred_vendor = v));
});

elQuickPlc.addEventListener("change", () => {
  const v = elQuickPlc.value;
  handleUpdateProject((p) => (p.settings.plc_vendor = v));
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

window.addEventListener("hashchange", () => {
  const h = location.hash.replace("#", "");
  if (TABS.includes(h) && h !== state.activeTab) switchTab(h);
});

// Dropdown helpers (Export & Tools) with keyboard support
function closeAllMenus() {
  document.querySelectorAll(".dropdown-menu").forEach((m) => (m.hidden = true));
  document.querySelectorAll("[aria-haspopup='menu']").forEach((b) => b.setAttribute("aria-expanded", "false"));
}

function setupDropdown(btnId, menuId) {
  const btn = $(btnId);
  const menu = $(menuId);
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = menu.hidden;
    closeAllMenus();
    menu.hidden = !willOpen;
    btn.setAttribute("aria-expanded", String(willOpen));
    if (willOpen) menu.querySelector("a")?.focus();
  });
  menu.addEventListener("keydown", (e) => {
    const items = [...menu.querySelectorAll("a")];
    const idx = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      items[(idx + 1) % items.length]?.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      items[(idx - 1 + items.length) % items.length]?.focus();
    } else if (e.key === "Escape") {
      e.stopPropagation();
      closeAllMenus();
      btn.focus();
    }
  });
  return menu;
}

const menuExport = setupDropdown("btnExportMenu", "exportMenuList");
setupDropdown("btnToolsMenu", "toolsMenuList");
document.addEventListener("click", closeAllMenus);

menuExport.querySelectorAll("[data-export]").forEach((link) => {
  link.addEventListener("click", (e) => {
    e.preventDefault();
    closeAllMenus();
    if (!state.activeProjectId) return;
    const fmt = link.dataset.export;
    const url = api.exportUrl(state.activeProjectId, fmt);
    downloadUrl(url, { fallbackName: `${state.activeProjectId}_${fmt}`, newTab: fmt === "dossier_html" }).catch((err) =>
      showToast(err.message, "error")
    );
    // In the app shell downloadUrl() reports progress and the saved location itself.
    if (!isNativeShell()) showToast(t("toastDownloadStarted"), "success");
  });
});

// ---------------------------------------------------------------------------
// Generic modal handling: Esc, backdrop click, focus trap & restore
// ---------------------------------------------------------------------------

let lastFocusBeforeModal = null;

function openModal(el, focusSel = null) {
  closeAllMenus();
  lastFocusBeforeModal = document.activeElement;
  el.hidden = false;
  const target =
    (focusSel && el.querySelector(focusSel)) ||
    el.querySelector("input:not([type=hidden]):not([type=checkbox]), textarea, select, button:not([data-close-modal])");
  requestAnimationFrame(() => target?.focus());
}

function closeModal(el) {
  if (el.hidden) return;
  if (el.dataset.required === "1") return; // e.g. the first-run server connection
  el.hidden = true;
  if (lastFocusBeforeModal && document.contains(lastFocusBeforeModal)) lastFocusBeforeModal.focus();
}

document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
  backdrop.addEventListener("mousedown", (e) => {
    if (e.target === backdrop) closeModal(backdrop);
  });
  backdrop.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", () => closeModal(backdrop)));
  backdrop.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const focusables = [...backdrop.querySelectorAll("button, [href], input, select, textarea")].filter(
      (x) => !x.disabled && x.offsetParent !== null
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  });
});

// Global keyboard shortcuts
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const open = [...document.querySelectorAll(".modal-backdrop")].filter((m) => !m.hidden).pop();
    if (open) {
      closeModal(open);
      return;
    }
    closeAllMenus();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.code === "KeyZ" || e.code === "KeyY")) {
    const el = document.activeElement;
    const typing = el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) && el.type !== "checkbox";
    const modalOpen = [...document.querySelectorAll(".modal-backdrop")].some((m) => !m.hidden);
    if (!typing && !modalOpen) {
      e.preventDefault();
      stepHistory(e.code === "KeyY" || e.shiftKey ? 1 : -1);
      return;
    }
  }
  if (e.altKey && !e.ctrlKey && !e.metaKey) {
    const m = /^Digit([1-7])$/.exec(e.code);
    if (m) {
      e.preventDefault();
      switchTab(TABS[Number(m[1]) - 1], { focus: true });
    } else if (e.code === "KeyL") {
      e.preventDefault();
      changeLang(getLang() === "en" ? "ko" : "en");
    }
  }
});

// ---------------------------------------------------------------------------
// Project Manager (U6): search, open, duplicate, delete
// ---------------------------------------------------------------------------

const projectsModal = $("projectsModal");
const elProjectsBody = $("projectsBody");
const elProjectsSearch = $("projectsSearch");

function paintProjects() {
  const q = elProjectsSearch.value.trim().toLowerCase();
  const rows = state.projects.filter(
    (p) => !q || [p.name, p.client, p.id].some((v) => String(v || "").toLowerCase().includes(q))
  );
  elProjectsBody.innerHTML = rows.length
    ? rows
        .map((p) => {
          const current = p.id === state.activeProjectId;
          return `<tr class="${current ? "row-current" : ""}">
            <td><strong>${esc(p.name)}</strong><div class="muted mono">${esc(p.id)}${current ? ` · ${esc(t("projectsCurrent"))}` : ""}</div></td>
            <td>${esc(p.client || "-")}</td>
            <td class="num">${p.loads.length}</td>
            <td class="row-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-proj-open="${esc(p.id)}" ${current ? "disabled" : ""}>${esc(t("projectsOpen"))}</button>
              <button type="button" class="btn btn-secondary btn-sm" data-proj-dup="${esc(p.id)}">${esc(t("projectsDuplicate"))}</button>
              <button type="button" class="btn btn-secondary btn-sm" data-proj-exp="${esc(p.id)}">${esc(t("projectsExport"))}</button>
              <button type="button" class="btn-icon btn-row-delete" data-proj-del="${esc(p.id)}" aria-label="${esc(t("btnDelete"))} ${esc(p.name)}" title="${esc(t("btnDelete"))}">✕</button>
            </td>
          </tr>`;
        })
        .join("")
    : `<tr><td colspan="4" class="empty-cell">${esc(t("projectsEmpty"))}</td></tr>`;
}

$("btnManageProjects").addEventListener("click", (e) => {
  e.preventDefault();
  elProjectsSearch.value = "";
  paintProjects();
  openModal(projectsModal, "#projectsSearch");
});
elProjectsSearch.addEventListener("input", paintProjects);
$("btnProjectsNew").addEventListener("click", () => {
  closeModal(projectsModal);
  openModal(copilotModal, "#copilotPrompt");
});

function uniqueProjectId(baseId) {
  const ids = new Set(state.projects.map((p) => p.id));
  for (let n = 2; n < 1000; n++) {
    const candidate = `${baseId}-C${n}`;
    if (!ids.has(candidate)) return candidate;
  }
  return `${baseId}-${Date.now().toString(36).toUpperCase()}`;
}

elProjectsBody.addEventListener("click", async (e) => {
  const openBtn = e.target.closest("[data-proj-open]");
  const dupBtn = e.target.closest("[data-proj-dup]");
  const delBtn = e.target.closest("[data-proj-del]");
  const expBtn = e.target.closest("[data-proj-exp]");
  if (expBtn) {
    const p = state.projects.find((x) => x.id === expBtn.dataset.projExp);
    if (p) exportProject(p.id === state.activeProjectId && state.design ? state.design.project : p);
    return;
  }
  if (openBtn) {
    closeModal(projectsModal);
    elProjectSelect.value = openBtn.dataset.projOpen;
    await loadProject(openBtn.dataset.projOpen);
  } else if (dupBtn) {
    await withBusy(dupBtn, async () => {
      const src = state.projects.find((p) => p.id === dupBtn.dataset.projDup);
      if (!src) return;
      const copy = structuredClone(src);
      copy.id = uniqueProjectId(src.id);
      copy.name = `${src.name} ${t("copySuffix")}`;
      try {
        const saved = await api.saveProject(copy);
        await refreshProjectList(state.activeProjectId);
        paintProjects();
        showToast(t("toastDuplicated", { name: saved.project.name }), "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  } else if (delBtn) {
    const p = state.projects.find((x) => x.id === delBtn.dataset.projDel);
    if (!p) return;
    if (!(await confirmDialog(t("confirmDeleteProject", { name: p.name, id: p.id }), { okLabel: t("btnDelete"), danger: true }))) return;
    try {
      await api.deleteProject(p.id);
      if (p.id === state.activeProjectId) state.activeProjectId = null;
      await refreshProjectList(state.activeProjectId);
      paintProjects();
      showToast(t("toastDeleted", { name: p.name }), "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }
});

// ---------------------------------------------------------------------------
// Theme (System / Light / Dark), shortcuts help, first-run welcome
// ---------------------------------------------------------------------------

const THEME_KEY = "panelcraft_theme";
const THEMES = ["system", "light", "dark"];
function currentTheme() {
  const v = safeStorage.get(THEME_KEY);
  return THEMES.includes(v) ? v : "system";
}
function applyTheme(theme) {
  if (theme === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
  const dark = theme === "dark" || (theme === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#0f1626" : "#0b1b3f");
  $("themeMeta").textContent = t(`theme${theme[0].toUpperCase()}${theme.slice(1)}`);
}
$("lnkTheme").addEventListener("click", (e) => {
  e.preventDefault();
  e.stopPropagation(); // keep the menu open so the user can cycle
  const next = THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length];
  safeStorage.set(THEME_KEY, next);
  applyTheme(next);
});
window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => applyTheme(currentTheme()));

const shortcutsModal = $("shortcutsModal");
$("lnkShortcuts").addEventListener("click", (e) => {
  e.preventDefault();
  openModal(shortcutsModal);
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "?" || e.ctrlKey || e.metaKey || e.altKey) return;
  const el = document.activeElement;
  if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
  if ([...document.querySelectorAll(".modal-backdrop")].some((m) => !m.hidden)) return;
  e.preventDefault();
  openModal(shortcutsModal);
});

const WELCOME_KEY = "panelcraft_welcomed";
function maybeShowWelcome() {
  if (safeStorage.get(WELCOME_KEY)) return;
  $("welcomeCard").hidden = false;
}
function dismissWelcome() {
  safeStorage.set(WELCOME_KEY, "1");
  $("welcomeCard").hidden = true;
}
$("btnWelcomeDismiss").addEventListener("click", dismissWelcome);
$("btnWelcomeDraft").addEventListener("click", () => {
  dismissWelcome();
  openModal($("copilotModal"), "#copilotPrompt");
});

// ---------------------------------------------------------------------------
// Server connection (Android/iOS shell only — the web & desktop UIs are same-origin)
// ---------------------------------------------------------------------------

const serverModal = $("serverModal");
const elServerUrl = $("serverUrl");
const elServerResult = $("serverResult");

function updateServerMeta() {
  const base = getApiBase();
  $("serverMeta").textContent = base ? new URL(base).host : "—";
}

async function probeServer(base) {
  const res = await fetch(`${base}/api/health`, { headers: { Accept: "application/json" } });
  if (!res.ok) throw new Error(String(res.status));
  const body = await res.json();
  if (body?.service !== "panelcraft-ai") throw new Error("not panelcraft");
  return body;
}

function openServerModal({ required = false } = {}) {
  elServerUrl.value = getApiBase();
  elServerResult.hidden = true;
  $("btnServerClose").hidden = required; // first run: must connect before using the app
  serverModal.dataset.required = required ? "1" : "";
  openModal(serverModal, "#serverUrl");
}

async function testServer() {
  let base;
  try {
    base = normalizeServerUrl(elServerUrl.value);
    if (!base) throw new Error();
  } catch {
    elServerResult.hidden = false;
    elServerResult.textContent = t("serverInvalid");
    return null;
  }
  elServerResult.hidden = false;
  elServerResult.textContent = "…";
  try {
    const h = await probeServer(base);
    elServerResult.innerHTML = `<strong style="color:var(--ok-green)">${esc(t("serverOk", { version: h.version || "?" }))}</strong>`;
    return base;
  } catch {
    elServerResult.innerHTML = `<strong style="color:var(--err-red)">${esc(t("serverBad"))}</strong>`;
    return null;
  }
}

$("btnServerTest").addEventListener("click", (e) => withBusy(e.currentTarget, testServer));
async function saveServer() {
  const base = await testServer();
  if (!base) return;
  setApiBase(base);
  location.reload();
}
$("btnServerSave").addEventListener("click", (e) => withBusy(e.currentTarget, saveServer));
$("serverForm").addEventListener("submit", (e) => {
  e.preventDefault();
  saveServer();
});
$("lnkServer").addEventListener("click", (e) => {
  e.preventDefault();
  openServerModal();
});

// ---------------------------------------------------------------------------
// Project backup: export / import a single project as JSON
// ---------------------------------------------------------------------------

const EXPORT_FORMAT = "panelcraft-project";

function downloadJson(filename, data) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  saveBlob(blob, filename).catch((err) => showToast(err.message, "error"));
}

function exportProject(project) {
  const safe = String(project.id).replace(/[^A-Za-z0-9._-]+/g, "_");
  downloadJson(`${safe}.panelcraft.json`, {
    format: EXPORT_FORMAT,
    format_version: 1,
    app_version: state.versionInfo?.app_version || "",
    exported_at: new Date().toISOString(),
    project,
  });
  showToast(t("toastExported", { name: project.name }), "success");
}

$("btnProjectImport").addEventListener("click", () => $("projectImportFile").click());
$("projectImportFile").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file) return;
  try {
    if (file.size > 20 * 1024 * 1024) throw new Error(t("toastImportInvalid"));
    const data = JSON.parse(await file.text());
    const project = data?.format === EXPORT_FORMAT ? data.project : null;
    if (!project || typeof project !== "object" || !Array.isArray(project.loads) || !project.settings) throw new Error(t("toastImportInvalid"));
    const copy = structuredClone(project);
    copy.tenant_id = state.activeTenantId || copy.tenant_id;
    if (state.projects.some((p) => p.id === copy.id)) copy.id = uniqueProjectId(copy.id);
    const saved = await api.saveProject(copy);
    closeModal(projectsModal);
    await refreshProjectList(saved.project.id, saved);
    showToast(t("toastImported", { name: saved.project.name }), "success");
  } catch (err) {
    showToast(err instanceof SyntaxError ? t("toastImportInvalid") : err.message, "error");
  }
});

// ---------------------------------------------------------------------------
// Last-resort error reporting: never fail silently
// ---------------------------------------------------------------------------

let lastUnexpected = 0;
function reportUnexpected(err) {
  console.error(err);
  const now = Date.now();
  if (now - lastUnexpected < 4000) return;
  lastUnexpected = now;
  showToast(t("toastUnexpected"), "error");
}
window.addEventListener("error", (e) => {
  // Resource load errors (img/script) bubble here without e.error — ignore those.
  if (e.error) reportUnexpected(e.error);
});
window.addEventListener("unhandledrejection", (e) => reportUnexpected(e.reason));

// ---------------------------------------------------------------------------
// AI Copilot & RFP PDF Modal
// ---------------------------------------------------------------------------

const copilotModal = $("copilotModal");
const inpName = $("copilotProjectName");
const inpPrompt = $("copilotPrompt");
const inpPdfFile = $("copilotPdfFile");

$("btnOpenCopilot").addEventListener("click", () => openModal(copilotModal, "#copilotPrompt"));

copilotModal.querySelectorAll("[data-preset]").forEach((chip) => {
  chip.addEventListener("click", () => {
    inpPrompt.value = chip.dataset.preset;
    inpName.value = `${chip.textContent.trim()} Panel`;
    inpPrompt.focus();
  });
});

async function createDraftFromParsed(parsed, okMsg) {
  const savedDesign = await api.saveProject(parsed.suggested_project);
  closeModal(copilotModal);
  setActiveTab("loads");
  window.scrollTo({ top: 0 });
  // One save (which already computes the design) + one project list → a single render.
  await refreshProjectList(savedDesign.project.id, savedDesign);
  showToast(okMsg, "success");
}

const btnRunCopilot = $("btnRunCopilot");
async function runCopilot() {
  const prompt = inpPrompt.value.trim();
  if (!prompt) {
    showToast(t("toastEnterSpec"), "error");
    inpPrompt.focus();
    return;
  }
  await withBusy(btnRunCopilot, async () => {
    setSyncState(true);
    try {
      const parsed = await api.parseCopilot({
        prompt,
        tenant_id: state.activeTenantId || "TENANT-KBAT",
        project_name: inpName.value.trim() || "AI Control Panel Draft",
      });
      await createDraftFromParsed(
        parsed,
        t("toastDraftCreated", { engine: parsed.engine_used, pct: Math.round(parsed.confidence * 100) })
      );
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setSyncState(false);
    }
  });
}
btnRunCopilot.addEventListener("click", runCopilot);
inpPrompt.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    runCopilot();
  }
});

$("btnParsePdf").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    const file = inpPdfFile.files?.[0];
    if (!file) {
      showToast(t("toastSelectRfp"), "error");
      return;
    }
    setSyncState(true);
    try {
      const parsed = await api.parsePdfCopilot(file, inpName.value.trim(), state.activeTenantId || "TENANT-KBAT");
      await createDraftFromParsed(
        parsed,
        t("toastRfpParsed", { engine: parsed.engine_used, count: parsed.suggested_project.loads.length })
      );
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setSyncState(false);
    }
  })
);

// Drag & drop an RFP file onto the upload box
const copilotDrop = $("copilotDrop");
["dragenter", "dragover"].forEach((ev) =>
  copilotDrop.addEventListener(ev, (e) => {
    e.preventDefault();
    copilotDrop.classList.add("drag-over");
  })
);
["dragleave", "drop"].forEach((ev) =>
  copilotDrop.addEventListener(ev, () => copilotDrop.classList.remove("drag-over"))
);
copilotDrop.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer?.files?.length) inpPdfFile.files = e.dataTransfer.files;
});

// ---------------------------------------------------------------------------
// External / Local LLM Gateway Modal
// ---------------------------------------------------------------------------

const llmModal = $("llmModal");
const selProvider = $("llmProvider");
const inpBaseUrl = $("llmBaseUrl");
const inpModel = $("llmModel");
const inpApiKey = $("llmApiKey");
const elEndpointFields = $("llmEndpointFields");
const elApiKeyField = $("llmApiKeyField");
const elLlmTestRes = $("llmTestResult");

function syncLlmModalFields() {
  const p = selProvider.value;
  elEndpointFields.hidden = p === "builtin";
  elApiKeyField.hidden = p !== "openai_compat";
}

function readLlmForm() {
  return {
    provider: selProvider.value,
    base_url: inpBaseUrl.value.trim() || "http://localhost:11434",
    model: inpModel.value.trim() || "qwen2.5:14b",
    // Empty keeps the key stored on the server (it is never sent back to the browser).
    api_key: inpApiKey.value.trim(),
    clear_api_key: $("llmClearKey").checked,
    temperature: 0.1,
    timeout_sec: 25,
  };
}

selProvider.addEventListener("change", syncLlmModalFields);

$("lnkOpenLlm").addEventListener("click", async (e) => {
  e.preventDefault();
  try {
    const cfg = await api.getLlmConfig();
    state.llmConfig = cfg;
    selProvider.value = cfg.provider;
    inpBaseUrl.value = cfg.base_url;
    inpModel.value = cfg.model;
    inpApiKey.value = "";
    inpApiKey.placeholder = cfg.has_api_key ? t("llmKeySaved", { key: cfg.api_key || "…" }) : "sk-...";
    $("llmClearKey").checked = false;
    $("llmClearKeyRow").hidden = !cfg.has_api_key;
    elLlmTestRes.hidden = true;
    syncLlmModalFields();
    openModal(llmModal, "#llmProvider");
  } catch (err) {
    showToast(err.message, "error");
  }
});

$("btnTestLlm").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    elLlmTestRes.hidden = false;
    elLlmTestRes.textContent = t("toastTestingLlm");
    try {
      const res = await api.testLlmConfig(readLlmForm());
      elLlmTestRes.innerHTML = `<strong style="color:${res.ok ? "var(--ok-green)" : "var(--err-red)"}">${res.ok ? t("llmOk") : t("llmFailed")}</strong> — ${esc(res.message)}`;
    } catch (err) {
      elLlmTestRes.textContent = err.message;
    }
  })
);

$("btnSaveLlm").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    try {
      const saved = await api.saveLlmConfig(readLlmForm());
      state.llmConfig = saved;
      updateLlmBadge(saved);
      closeModal(llmModal);
      showToast(t("toastLlmSaved"), "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  })
);

// ---------------------------------------------------------------------------
// App Version, Auto-Update & GitHub Community Modal
// ---------------------------------------------------------------------------

const updateModal = $("updateModal");
const inpUpdRepo = $("updGithubRepo");
const selUpdChannel = $("updChannel");
const chkUpdAuto = $("updAutoCheck");
const elUpdOutput = $("updateCheckOutput");

const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "#");

function populateGitHubLinks(info) {
  if (!info?.github_links) return;
  const g = info.github_links;
  elVersionPill.textContent = `v${info.app_version}`;
  $("menuVersionMeta").textContent = `v${info.app_version}`;
  $("lnkGhBug").href = safeUrl(g.new_bug_url);
  $("lnkGhFeature").href = safeUrl(g.new_feature_url);
  $("lnkGhDiscuss").href = safeUrl(g.discussions_url);
  $("lnkGhReleases").href = safeUrl(g.releases_url);

  $("updateRuntimeBar").innerHTML = `
    <span class="tag-pill">${esc(t("rtVersion"))}: v${esc(info.app_version)}</span>
    <span class="tag-pill">OS: ${esc(info.os)} (${esc(info.arch)})</span>
    <span class="tag-pill">Python ${esc(info.python_version)}</span>
    <span class="tag-pill">${esc(t("rtPlatforms"))}</span>
  `;

  $("updateCommunityLinks").innerHTML = `
    <a class="btn btn-secondary btn-sm" href="${esc(safeUrl(g.new_bug_url))}" target="_blank" rel="noopener">${esc(t("lnkBugShort"))}</a>
    <a class="btn btn-secondary btn-sm" href="${esc(safeUrl(g.new_feature_url))}" target="_blank" rel="noopener">${esc(t("lnkFeatureShort"))}</a>
    <a class="btn btn-secondary btn-sm" href="${esc(safeUrl(g.discussions_url))}" target="_blank" rel="noopener">${esc(t("lnkDiscussShort"))}</a>
    <a class="btn btn-secondary btn-sm" href="${esc(safeUrl(g.releases_url))}" target="_blank" rel="noopener">${esc(t("lnkReleasesShort"))}</a>
  `;

  const fmtMd = (txt) =>
    esc(txt)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, '<code class="mono inline-code">$1</code>');

  $("changelogBox").innerHTML = (info.changelog || [])
    .map(
      (entry) => `
      <div style="margin-bottom:10px">
        <strong class="mono">v${esc(entry.version)}</strong> <span style="color:var(--ink-muted)">(${esc(entry.date)})</span>
        <ul style="margin:4px 0 0 18px;padding:0">
          ${entry.items.map((it) => `<li style="margin-bottom:3px">${fmtMd(it)}</li>`).join("")}
        </ul>
      </div>`
    )
    .join("");
}

async function openUpdateModal() {
  try {
    const info = await api.getVersionInfo();
    state.versionInfo = info;
    populateGitHubLinks(info);
    inpUpdRepo.value = info.update_config.github_repo;
    selUpdChannel.value = info.update_config.channel;
    chkUpdAuto.checked = info.update_config.auto_check_on_startup;
    elUpdOutput.hidden = true;
    openModal(updateModal, "#btnCheckUpdateNow");
  } catch (err) {
    showToast(err.message, "error");
  }
}

elVersionPill.addEventListener("click", openUpdateModal);
$("lnkCheckUpdate").addEventListener("click", (e) => {
  e.preventDefault();
  openUpdateModal();
});
$("btnBannerOpenUpdate").addEventListener("click", openUpdateModal);
$("btnBannerDismiss").addEventListener("click", () => ($("updateBanner").hidden = true));

function readUpdateForm() {
  return {
    github_repo: inpUpdRepo.value.trim() || "MinaryHub/panelcraft-ai",
    channel: selUpdChannel.value,
    auto_check_on_startup: chkUpdAuto.checked,
  };
}

$("btnSaveUpdateCfg").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    try {
      await api.saveUpdateConfig(readUpdateForm());
      const info = await api.getVersionInfo();
      state.versionInfo = info;
      populateGitHubLinks(info);
      showToast(t("toastUpdateCfgSaved"), "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  })
);

$("btnCheckUpdateNow").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    elUpdOutput.hidden = false;
    elUpdOutput.textContent = t("toastCheckingUpdates");
    try {
      const res = await api.checkUpdates(readUpdateForm());
      const assetsHtml = res.assets.length
        ? `<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">
            ${res.assets.map((a) => `<a class="btn btn-primary btn-sm" href="${esc(safeUrl(a.download_url))}" target="_blank" rel="noopener">${esc(a.platform)}: ${esc(a.name)} (${esc(a.size_mb)}MB)</a>`).join("")}
           </div>`
        : "";
      elUpdOutput.innerHTML = `
        <div><strong style="color:${res.update_available ? "var(--accent-blue)" : res.status === "up_to_date" ? "var(--ok-green)" : "var(--warn-amber)"}">${esc(res.message)}</strong></div>
        <div style="font-size:11.5px;color:var(--ink-muted);margin-top:3px">${esc(t("checkedAt"))}: ${esc(res.checked_at)} · <a href="${esc(safeUrl(res.release_url))}" target="_blank" rel="noopener">${esc(t("openReleases"))}</a></div>
        ${assetsHtml}
      `;
    } catch (err) {
      elUpdOutput.textContent = err.message;
    }
  })
);

// ---------------------------------------------------------------------------
// New Manufacturer Organization Modal
// ---------------------------------------------------------------------------

const tenantModal = $("tenantModal");
$("btnNewTenant").addEventListener("click", (e) => {
  e.preventDefault();
  openModal(tenantModal, "#tntName");
});
$("tntName").addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("btnSaveTenant").click();
});
$("btnSaveTenant").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    const name = $("tntName").value.trim();
    if (!name) {
      showToast(t("toastEnterOrgName"), "error");
      $("tntName").focus();
      return;
    }
    const slug = name.replace(/[^A-Za-z0-9]/g, "").slice(0, 6).toUpperCase() || "ORG";
    try {
      const created = await api.createTenant({
        id: `TENANT-${slug}${Math.floor(10 + Math.random() * 89)}`,
        name,
        industry: $("tntIndustry").value.trim() || "Industrial Automation",
        titleblock_company: name.toUpperCase(),
        default_standard: $("tntStandard").value,
        default_vendor: $("tntVendor").value,
        default_plc: $("tntPlc").value,
      });
      closeModal(tenantModal);
      $("tntName").value = "";
      await refreshTenantList(created.id);
      showToast(t("toastOrgCreated", { name: created.name }), "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  })
);

// ---------------------------------------------------------------------------
// Model Context Protocol (MCP) Server & Live Tool Playground
// ---------------------------------------------------------------------------

const mcpModal = $("mcpModal");
const elMcpMeta = $("mcpMetaBox");
const elMcpConfigCode = $("mcpConfigCode");
const elMcpToolSelect = $("mcpToolSelect");
const elMcpToolDesc = $("mcpToolDesc");
const elMcpArgsInput = $("mcpArgsInput");
const elMcpOutput = $("mcpOutputCode");
let mcpInfoCache = null;

function defaultArgsForMcpTool(toolName) {
  const pid = state.activeProjectId || "PRJ-BAT01";
  const tid = state.activeTenantId || "TENANT-KBAT";
  const presets = {
    list_tenants: {},
    list_projects: { tenant_id: tid },
    get_panel_design_summary: { project_id: pid },
    create_project_from_rfp: {
      spec_text: "3P 380V, 2x 1.5kW VFD conveyors, 2x 750W servos, 12 pneumatic solenoids, PLe safety circuit",
      project_name: "MCP Auto-Designed Cell Panel",
      tenant_id: tid,
    },
    add_load_unit: {
      project_id: pid,
      tag: "PUMP_MCP1",
      name: "Coolant Circulation Pump",
      load_type: "motor_dol",
      power_kw: 2.2,
      quantity: 1,
    },
    apply_circuit_macro: { project_id: pid, macro_id: "MACRO-HEATER-PID" },
    switch_panel_vendor_or_standard: { project_id: pid, preferred_vendor: "Schneider Electric" },
    run_engineering_verification: { project_id: pid },
    get_bom_and_io_schedule: { project_id: pid },
    generate_plc_interlock_st: {
      project_id: pid,
      requirement_text: "Stop all conveyors immediately on E-Stop or VFD overload fault and require manual reset.",
    },
    move_mounting_plate_component: { project_id: pid, reset: true },
    export_engineering_artifact: { project_id: pid, format: "eplan_aml" },
  };
  return presets[toolName] ?? { project_id: pid };
}

function updateMcpToolSelection() {
  if (!mcpInfoCache) return;
  const tool = mcpInfoCache.tools.find((x) => x.name === elMcpToolSelect.value);
  if (!tool) return;
  elMcpToolDesc.textContent = tool.description;
  elMcpArgsInput.value = JSON.stringify(defaultArgsForMcpTool(tool.name), null, 2);
}

function showMcpConfig(kind) {
  if (!mcpInfoCache) return;
  const cfg = kind === "http" ? mcpInfoCache.client_configs.streamable_http : mcpInfoCache.client_configs.claude_desktop_stdio;
  elMcpConfigCode.textContent = JSON.stringify(cfg, null, 2);
  $("btnMcpCfgStdio").classList.toggle("active", kind !== "http");
  $("btnMcpCfgHttp").classList.toggle("active", kind === "http");
}

$("lnkOpenMcp").addEventListener("click", async (e) => {
  e.preventDefault();
  try {
    mcpInfoCache = await api.getMcpInfo();
    elMcpMeta.innerHTML = `
      <div><strong>${esc(t("mcpServer"))}:</strong> <span class="mono">${esc(mcpInfoCache.name)}</span> v${esc(mcpInfoCache.version)} · ${esc(t("mcpProtocol"))} <span class="tag-pill">${esc(mcpInfoCache.protocol_version)}</span></div>
      <div style="margin-top:4px;font-size:12px;color:var(--ink-secondary)">
        <strong>Streamable HTTP:</strong> <span class="mono">${esc(mcpInfoCache.transports.streamable_http)}</span> &nbsp;|&nbsp;
        <strong>Stdio:</strong> <span class="mono">${esc(mcpInfoCache.transports.stdio_command.join(" "))}</span>
      </div>
      <div style="margin-top:4px;font-size:12px;color:var(--ok-green)">
        <strong>${esc(t("mcpRegistered"))}:</strong> ${mcpInfoCache.tools_count} ${esc(t("mcpToolsUnit"))} · ${mcpInfoCache.resources_count} ${esc(t("mcpResourcesUnit"))} · ${mcpInfoCache.prompts_count} ${esc(t("mcpPromptsUnit"))}
      </div>
    `;
    showMcpConfig("stdio");
    elMcpToolSelect.innerHTML = mcpInfoCache.tools
      .map((tool) => `<option value="${esc(tool.name)}">${esc(tool.name)}</option>`)
      .join("");
    elMcpToolSelect.value = "get_panel_design_summary";
    updateMcpToolSelection();
    elMcpOutput.textContent = t("mcpIdle");
    openModal(mcpModal, "#mcpToolSelect");
  } catch (err) {
    showToast(err.message, "error");
  }
});

elMcpToolSelect.addEventListener("change", updateMcpToolSelection);
$("btnMcpCfgStdio").addEventListener("click", () => showMcpConfig("stdio"));
$("btnMcpCfgHttp").addEventListener("click", () => showMcpConfig("http"));
$("btnCopyMcpCfg").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(elMcpConfigCode.textContent);
    showToast(t("toastCopiedMcp"), "success");
  } catch {
    showToast(t("toastCopyFallback"));
  }
});

$("btnRunMcpTool").addEventListener("click", (e) =>
  withBusy(e.currentTarget, async () => {
    const toolName = elMcpToolSelect.value;
    let parsedArgs = {};
    try {
      parsedArgs = JSON.parse(elMcpArgsInput.value || "{}");
    } catch (err) {
      showToast(t("toastInvalidJson", { msg: err.message }), "error");
      return;
    }
    elMcpOutput.textContent = t("mcpRunning");
    try {
      const rpcRes = await api.callMcpRpc({
        jsonrpc: "2.0",
        id: Date.now(),
        method: "tools/call",
        params: { name: toolName, arguments: parsedArgs },
      });
      elMcpOutput.textContent = JSON.stringify(rpcRes, null, 2);
      const mutating = [
        "create_project_from_rfp",
        "add_load_unit",
        "apply_circuit_macro",
        "switch_panel_vendor_or_standard",
        "move_mounting_plate_component",
      ];
      if (mutating.includes(toolName) && !rpcRes?.result?.isError) {
        await refreshProjectList(state.activeProjectId);
        showToast(t("toastMcpApplied", { tool: toolName }), "success");
      }
    } catch (err) {
      elMcpOutput.textContent = `ERROR: ${err.message}`;
    }
  })
);

// Register PWA Service Worker (Android / Desktop installable)
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// ---------------------------------------------------------------------------
// Initialize Workspace (English default, Multi-Tenant SaaS)
// ---------------------------------------------------------------------------

(async () => {
  document.querySelectorAll(".nav-item").forEach((b) => {
    const on = b.dataset.tab === state.activeTab;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  syncLangButtons();
  applyTheme(currentTheme());
  installFileHandling({ showToast });
  if (isNativeShell()) {
    $("lnkServer").hidden = false;
    updateServerMeta();
    if (!getApiBase()) {
      openServerModal({ required: true });
      return; // nothing to load until a server is configured
    }
  }
  maybeShowWelcome();
  try {
    const [llmCfg, verInfo] = await Promise.all([api.getLlmConfig(), api.getVersionInfo()]);
    state.llmConfig = llmCfg;
    state.versionInfo = verInfo;
    updateLlmBadge(llmCfg);
    populateGitHubLinks(verInfo);

    if (verInfo.update_config.auto_check_on_startup) {
      api
        .checkUpdates()
        .then((u) => {
          if (u.update_available) {
            $("updateBannerText").textContent = t("updateAvailable", { latest: u.latest_version, current: u.current_version });
            $("updateBanner").hidden = false;
          }
        })
        .catch(() => {});
    }
  } catch {
    // ignore startup metadata failure
  }
  try {
    await refreshTenantList();
  } catch (err) {
    elViewContainer.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
})();
