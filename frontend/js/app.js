/** PanelCraft AI — Main Workspace Controller (EN default / KO toggle, Auto-Updater, GitHub Community, PWA) */

import { api, download, getServerUrl, isNativeApp, setAuthToken } from "./api.js";
import { askConfirm, askForm } from "./dialog.js";
import { html } from "./html.js";
import { applyStaticTranslations, getLang, setLang, t } from "./i18n.js";
import { changePassword, renderUserAdmin, showLoginGate } from "./components/accountView.js";
import { renderBomView } from "./components/bomView.js";
import { renderIoPlcView } from "./components/ioPlcView.js";
import { renderLayoutView } from "./components/layoutView.js";
import { renderLoadsView } from "./components/loadTable.js";
import { renderRevisionsView } from "./components/revisionView.js";
import { renderSchematicView } from "./components/schematicView.js";
import { renderVerifyView } from "./components/verifyView.js";

const state = {
  tenants: [],
  activeTenantId: null,
  projects: [],
  activeProjectId: null,
  design: null,
  activeTab: "loads",
  llmConfig: null,
  versionInfo: null,
  me: null,
  authRequired: false,
};

const tr = (en, ko) => (getLang() === "ko" ? ko : en);

const elTenantSelect = document.getElementById("tenantSelect");
const elProjectSelect = document.getElementById("projectSelect");
const elQuickVendor = document.getElementById("quickVendorSelect");
const elQuickPlc = document.getElementById("quickPlcSelect");
const elSummaryStrip = document.getElementById("summaryStrip");
const elViewContainer = document.getElementById("viewContainer");
const elBadgeIo = document.getElementById("badgeIoCount");
const elBadgeRule = document.getElementById("badgeRuleStatus");
const elSyncDot = document.getElementById("syncDot");
const elSyncText = document.getElementById("syncText");
const elLlmLabel = document.getElementById("llmStatusLabel");
const elVersionPill = document.getElementById("btnOpenUpdate");
const elToast = document.getElementById("toast");

let toastTimer = null;
function showToast(msg) {
  elToast.textContent = msg;
  elToast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    elToast.hidden = true;
  }, Math.max(3000, msg.length * 60));
}

/** Findings the user has to read (import warnings, AI draft notes): stays until closed. */
function showNotice(title, lines) {
  const panel = document.getElementById("noticePanel");
  panel.hidden = !lines.length;
  document.getElementById("noticeTitle").textContent = title;
  document.getElementById("noticeList").innerHTML = html`${lines.map((line) => html`<li>${line}</li>`)}`;
}
document.getElementById("btnCloseNotice").addEventListener("click", () => {
  document.getElementById("noticePanel").hidden = true;
});

function setSyncState(syncing) {
  elSyncDot.classList.toggle("syncing", syncing);
  elSyncText.textContent = syncing ? t("syncing") : t("syncDone");
}

function updateLlmBadge(cfg) {
  if (!cfg) return;
  if (cfg.provider === "builtin") {
    elLlmLabel.textContent = t("llmBuiltin");
  } else if (cfg.provider === "ollama") {
    elLlmLabel.textContent = `Ollama (${cfg.model})`;
  } else {
    elLlmLabel.textContent = `API (${cfg.model})`;
  }
}

function syncLangButtons() {
  const lang = getLang();
  document.getElementById("btnLangEn").classList.toggle("active", lang === "en");
  document.getElementById("btnLangKo").classList.toggle("active", lang === "ko");
  applyStaticTranslations();
  updateLlmBadge(state.llmConfig);
}

function renderSummaryStrip() {
  if (!state.design) return;
  const { power_summary: s, bom_total_krw, plc_channels, rule_checks, panel_layout } = state.design;
  const errCnt = rule_checks.filter((r) => r.severity === "ERROR").length;
  const warnCnt = rule_checks.filter((r) => r.severity === "WARNING").length;
  const unpriced = state.design.bom.filter((b) => b.unit_price_krw <= 0).length;

  elSummaryStrip.innerHTML = html`
    <div class="metric-tile">
      <div class="metric-label">${t("kpiPowerTitle")}</div>
      <div class="metric-value">${s.total_connected_kw} kW · ${s.main_breaker_rating_a}AT</div>
      <div class="metric-sub">${s.main_breaker_part} (${s.main_wire_sq} SQ)</div>
    </div>
    <div class="metric-tile">
      <div class="metric-label">${t("kpiSmpsTitle")}</div>
      <div class="metric-value">${s.total_dc24v_current_a}A · ${panel_layout.utilization_pct}%</div>
      <div class="metric-sub">${t("kpiHeat")} ${s.total_heat_loss_w}W · ${s.enclosure_part}</div>
    </div>
    <div class="metric-tile">
      <div class="metric-label">${t("kpiIoTitle")}</div>
      <div class="metric-value">${plc_channels.length} pt</div>
      <div class="metric-sub">${state.design.project.settings.plc_vendor} · ${state.design.plc_modules.length} ${t("kpiSlots")}</div>
    </div>
    <div class="metric-tile">
      <div class="metric-label">${t("kpiBomTitle")}</div>
      <div class="metric-value" style="color:var(--accent-blue)">₩${bom_total_krw.toLocaleString()}</div>
      <div class="metric-sub">${state.design.bom.length} ${t("kpiItems")} · ${state.design.project.settings.preferred_vendor}
        ${unpriced ? html`<div style="color:var(--err-red);font-weight:600">${tr(`${unpriced} item(s) without a price not included`, `단가 없는 ${unpriced}건 제외`)}</div>` : ""}</div>
    </div>
    <div class="metric-tile">
      <div class="metric-label">${t("kpiVerifyTitle")}</div>
      <div class="metric-value" style="color:${errCnt > 0 ? "var(--err-red)" : warnCnt > 0 ? "var(--warn-amber)" : "var(--ok-green)"}">
        ${errCnt > 0 ? `${errCnt} ERROR` : warnCnt > 0 ? `${warnCnt} WARN` : "ALL PASS"}
      </div>
      <div class="metric-sub">${state.design.project.settings.standard_profile} ${t("kpiStdChecked")}</div>
    </div>
  `;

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

let renderNo = 0;

const focusKey = (el) => (el?.id ? `#${CSS.escape(el.id)}` : el?.dataset?.field ? `[data-field="${el.dataset.field}"][data-idx="${el.dataset.idx}"]` : "");

/** True while the user has typed something in the view that is not saved yet; rendering now would erase it. */
function isTyping() {
  const el = document.activeElement;
  return elViewContainer.contains(el) && ["INPUT", "TEXTAREA"].includes(el.tagName) && el.type !== "file" && el.type !== "checkbox" && el.value !== el.defaultValue;
}

async function renderActiveView() {
  const no = ++renderNo;
  if (!state.design) {
    elSummaryStrip.replaceChildren();
    elViewContainer.innerHTML = html`<div class="panel"><div class="panel-body">${tr("No project yet. Create one with “+ Project” or from a specification.", "프로젝트가 없습니다. ‘+ 프로젝트’로 만들거나 사양서에서 초안을 만드세요.")}</div></div>`;
    return;
  }
  renderSummaryStrip();

  elQuickVendor.value = state.design.project.settings.preferred_vendor;
  elQuickPlc.value = state.design.project.settings.plc_vendor;

  // Built off-screen so that a slow view never replaces the one the user has switched to meanwhile
  const view = document.createElement("div");
  switch (state.activeTab) {
    case "loads":
      await renderLoadsView(view, state.design, handleUpdateProject, handleReloadDesign, showToast, showNotice);
      break;
    case "bom":
      renderBomView(view, state.design);
      break;
    case "io":
      renderIoPlcView(view, state.design, showToast);
      break;
    case "schematic":
      renderSchematicView(view, state.design);
      break;
    case "layout":
      renderLayoutView(view, state.design, handleReloadDesign, showToast);
      break;
    case "verify":
      renderVerifyView(view, state.design);
      break;
    case "revisions":
      await renderRevisionsView(view, state.design, handleReloadDesign, showToast, state.me);
      break;
  }
  if (no !== renderNo) return;
  const focused = elViewContainer.contains(document.activeElement) ? focusKey(document.activeElement) : "";
  elViewContainer.replaceChildren(view);
  if (focused) view.querySelector(focused)?.focus();
}

async function refreshTenantList(selectTenantId = null) {
  state.tenants = await api.listTenants();
  elTenantSelect.innerHTML = html`${state.tenants.map((org) => html`<option value="${org.id}">${org.name}</option>`)}`;
  const targetTenant = selectTenantId || state.tenants.find((org) => org.id === state.activeTenantId)?.id || state.tenants[0]?.id;
  if (targetTenant) {
    state.activeTenantId = targetTenant;
    elTenantSelect.value = targetTenant;
    await refreshProjectList();
  }
}

async function refreshProjectList(selectId = null) {
  state.projects = await api.listProjects(state.activeTenantId);
  elProjectSelect.innerHTML = html`${state.projects.map((p) => html`<option value="${p.id}">${p.name} (${p.id})</option>`)}`;

  const targetId =
    (selectId && state.projects.some((p) => p.id === selectId) ? selectId : null) ||
    (state.activeProjectId && state.projects.some((p) => p.id === state.activeProjectId) ? state.activeProjectId : null) ||
    state.projects[0]?.id;
  if (targetId) {
    elProjectSelect.value = targetId;
    await loadProject(targetId);
  } else {
    state.activeProjectId = null;
    state.design = null;
    await renderActiveView();
  }
}

async function loadProject(projectId) {
  setSyncState(true);
  try {
    state.activeProjectId = projectId;
    state.design = await api.getDesign(projectId);
    await renderActiveView();
  } catch (err) {
    showToast(err.message);
  } finally {
    setSyncState(false);
  }
}

async function handleReloadDesign(precomputedDesign = null) {
  if (precomputedDesign) {
    state.design = precomputedDesign;
    await renderActiveView();
    return;
  }
  if (state.activeProjectId) {
    await loadProject(state.activeProjectId);
  }
}

let saveQueue = Promise.resolve();
let pendingSaves = 0;

/** change(project) edits a copy of the latest project. Edits run one after another, so quick edits never overwrite each other. */
function handleUpdateProject(change) {
  pendingSaves += 1;
  setSyncState(true);
  saveQueue = saveQueue.then(async () => {
    try {
      const next = structuredClone(state.design.project);
      change(next);
      state.design = await api.saveProject(next);
      const { id, name } = state.design.project;
      const opt = [...elProjectSelect.options].find((o) => o.value === id);
      if (opt) opt.textContent = `${name} (${id})`;
      if (pendingSaves === 1) {
        if (isTyping()) document.activeElement.addEventListener("blur", () => pendingSaves || renderActiveView(), { once: true });
        else await renderActiveView();
      }
      showToast(tr("Saved. Every deliverable is updated.", "저장했습니다. 모든 산출물에 반영되었습니다."));
    } catch (err) {
      showToast(err.message);
      if (err.status !== 401 && state.activeProjectId) await loadProject(state.activeProjectId);
    } finally {
      pendingSaves -= 1;
      setSyncState(pendingSaves > 0);
    }
  });
  return saveQueue;
}

// --- Language Switcher (Default: EN) ---

document.getElementById("btnLangEn").addEventListener("click", () => {
  setLang("en");
  syncLangButtons();
  renderActiveView();
});

document.getElementById("btnLangKo").addEventListener("click", () => {
  setLang("ko");
  syncLangButtons();
  renderActiveView();
});

// --- Topbar & Sidebar Events ---

elTenantSelect.addEventListener("change", async () => {
  state.activeTenantId = elTenantSelect.value;
  state.activeProjectId = null;
  await refreshProjectList();
  await refreshUserAdmin();
});

document.getElementById("btnNewProject").addEventListener("click", async () => {
  const org = state.tenants.find((x) => x.id === state.activeTenantId);
  if (!org) return;
  const created = await askForm({
    title: tr("New project", "새 프로젝트"),
    fields: [
      { name: "name", label: tr("Project name", "프로젝트 이름"), required: true },
      { name: "client", label: tr("Client", "고객사") },
      { name: "id", label: tr("Project ID", "프로젝트 ID"), value: `PRJ-${Date.now().toString(36).toUpperCase()}`, required: true, hint: tr("Letters, digits, - and _. Used in file names.", "영문·숫자·-·_ 만 쓸 수 있고 파일 이름에 들어갑니다.") },
    ],
    submitLabel: tr("Create", "만들기"),
    onSubmit: async (v) => {
      if (state.projects.some((p) => p.id === v.id.trim())) throw new Error(tr("This ID is already used.", "이미 사용 중인 ID입니다."));
      return api.saveProject({
        id: v.id.trim(),
        name: v.name.trim(),
        client: v.client.trim(),
        tenant_id: org.id,
        settings: {
          standard_profile: org.default_standard,
          power_system: org.default_standard === "UL 508A" ? "3P_480V_60Hz" : "3P_380V_60Hz",
          preferred_vendor: org.default_vendor,
          plc_vendor: org.default_plc,
        },
      });
    },
  });
  if (created) await refreshProjectList(created.project.id);
});

document.getElementById("btnDeleteProject").addEventListener("click", async () => {
  const project = state.design?.project;
  if (!project) return;
  const ok = await askConfirm(tr("Delete this project?", "이 프로젝트를 삭제할까요?"), `${project.name} (${project.id})`, tr("Delete", "삭제"));
  if (!ok) return;
  try {
    await api.deleteProject(project.id);
    state.activeProjectId = null;
    await refreshProjectList();
    showToast(tr(`Deleted: ${project.name}`, `삭제했습니다: ${project.name}`));
  } catch (err) {
    showToast(err.message);
  }
});

elProjectSelect.addEventListener("change", () => loadProject(elProjectSelect.value));

elQuickVendor.addEventListener("change", () => {
  if (!state.design) return;
  const value = elQuickVendor.value;
  handleUpdateProject((project) => {
    project.settings.preferred_vendor = value;
  });
});

elQuickPlc.addEventListener("change", () => {
  if (!state.design) return;
  const value = elQuickPlc.value;
  handleUpdateProject((project) => {
    project.settings.plc_vendor = value;
  });
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeTab = btn.dataset.tab;
    renderActiveView().catch((err) => showToast(err.message));
  });
});

// Dropdown helpers (Export & Community)
function setupDropdown(btnId, menuId) {
  const btn = document.getElementById(btnId);
  const menu = document.getElementById(menuId);
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = menu.hidden;
    document.querySelectorAll(".dropdown-menu").forEach((m) => (m.hidden = true));
    menu.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  });
  return menu;
}

const menuExport = setupDropdown("btnExportMenu", "exportMenuList");
setupDropdown("btnCommunityMenu", "communityMenuList");

document.addEventListener("click", (event) => {
  document.querySelectorAll(".dropdown-menu").forEach((m) => (m.hidden = true));
  const link = event.target.closest?.('a[href^="/api/"]');
  if (link) {
    event.preventDefault();
    startDownload(link.getAttribute("href"));
  }
});

async function startDownload(url) {
  setSyncState(true);
  try {
    const name = await download(url);
    showToast(tr(`Downloaded ${name}`, `${name} 파일을 내려받았습니다.`));
  } catch (err) {
    showToast(err.message);
  } finally {
    setSyncState(pendingSaves > 0);
  }
}

menuExport.querySelectorAll("[data-export]").forEach((link) => {
  link.addEventListener("click", (e) => {
    e.preventDefault();
    if (!state.activeProjectId) return;
    menuExport.hidden = true;
    startDownload(api.exportUrl(state.activeProjectId, link.dataset.export));
  });
});

// --- AI Copilot & RFP PDF Modal ---

const copilotModal = document.getElementById("copilotModal");
const inpName = document.getElementById("copilotProjectName");
const inpPrompt = document.getElementById("copilotPrompt");
const inpPdfFile = document.getElementById("copilotPdfFile");

const closeCopilotModal = () => {
  copilotModal.hidden = true;
};

document.getElementById("btnOpenCopilot").addEventListener("click", () => {
  copilotModal.hidden = false;
  inpPrompt.focus();
});
document.getElementById("btnCloseCopilot").addEventListener("click", closeCopilotModal);
document.getElementById("btnCancelCopilot").addEventListener("click", closeCopilotModal);

document.querySelectorAll("[data-preset]").forEach((chip) => {
  chip.addEventListener("click", () => {
    inpPrompt.value = chip.dataset.preset;
    inpName.value = `${chip.textContent} Panel`;
  });
});

async function createDraft(parse) {
  setSyncState(true);
  try {
    const parsed = await parse();
    const saved = await api.saveProject(parsed.suggested_project);
    closeCopilotModal();
    await refreshProjectList(saved.project.id);
    showNotice(
      tr(`Draft from the specification (${parsed.engine_used}). Check every item against the original.`, `사양서 초안 (${parsed.engine_used}) — 모든 항목을 원문과 대조하세요.`),
      parsed.extracted_notes
    );
  } catch (err) {
    showToast(err.message);
  } finally {
    setSyncState(false);
  }
}

document.getElementById("btnRunCopilot").addEventListener("click", () => {
  const prompt = inpPrompt.value.trim();
  if (!prompt) {
    showToast(tr("Enter the specification or choose an example.", "사양을 입력하거나 예시를 선택하세요."));
    return;
  }
  createDraft(() => api.parseCopilot({ prompt, tenant_id: state.activeTenantId, project_name: inpName.value.trim() || null }));
});

document.getElementById("btnParsePdf").addEventListener("click", () => {
  const file = inpPdfFile.files?.[0];
  if (!file) {
    showToast(tr("Choose a PDF or text file first.", "PDF 또는 텍스트 파일을 먼저 선택하세요."));
    return;
  }
  createDraft(() => api.parsePdfCopilot(file, inpName.value.trim(), state.activeTenantId));
});

// --- External / Local LLM Gateway Modal ---

const llmModal = document.getElementById("llmModal");
const selProvider = document.getElementById("llmProvider");
const inpBaseUrl = document.getElementById("llmBaseUrl");
const inpModel = document.getElementById("llmModel");
const inpApiKey = document.getElementById("llmApiKey");
const elEndpointFields = document.getElementById("llmEndpointFields");
const elApiKeyField = document.getElementById("llmApiKeyField");
const elLlmTestRes = document.getElementById("llmTestResult");

function syncLlmModalFields() {
  const p = selProvider.value;
  elEndpointFields.style.display = p === "builtin" ? "none" : "grid";
  elApiKeyField.style.display = p === "openai_compat" ? "flex" : "none";
}

function readLlmForm() {
  return {
    provider: selProvider.value,
    base_url: inpBaseUrl.value.trim() || "http://localhost:11434",
    model: inpModel.value.trim() || "qwen2.5:14b",
    api_key: inpApiKey.value.trim(),
    temperature: 0.1,
    timeout_sec: 25,
  };
}

selProvider.addEventListener("change", syncLlmModalFields);

document.getElementById("btnOpenLlmConfig").addEventListener("click", async () => {
  let cfg;
  try {
    cfg = await api.getLlmConfig();
  } catch (err) {
    showToast(err.message);
    return;
  }
  state.llmConfig = cfg;
  selProvider.value = cfg.provider;
  inpBaseUrl.value = cfg.base_url;
  inpModel.value = cfg.model;
  inpApiKey.value = "";
  inpApiKey.placeholder = cfg.api_key_set ? tr("Saved. Leave empty to keep it.", "저장됨 (그대로 두면 유지)") : "sk-...";
  elLlmTestRes.hidden = true;
  syncLlmModalFields();
  llmModal.hidden = false;
});

document.getElementById("btnCloseLlm").addEventListener("click", () => (llmModal.hidden = true));

document.getElementById("btnTestLlm").addEventListener("click", async () => {
  elLlmTestRes.hidden = false;
  elLlmTestRes.textContent = "Testing connection...";
  try {
    const res = await api.testLlmConfig(readLlmForm());
    elLlmTestRes.innerHTML = html`<strong style="color:${res.ok ? "var(--ok-green)" : "var(--err-red)"}">${res.ok ? "OK" : "Failed"}</strong> — ${res.message}`;
  } catch (err) {
    elLlmTestRes.textContent = err.message;
  }
});

document.getElementById("btnSaveLlm").addEventListener("click", async () => {
  try {
    const saved = await api.saveLlmConfig(readLlmForm());
    state.llmConfig = saved;
    updateLlmBadge(saved);
    llmModal.hidden = true;
    showToast(tr("LLM settings saved.", "LLM 설정을 저장했습니다."));
  } catch (err) {
    showToast(err.message);
  }
});

// --- App Version, Auto-Update & GitHub Community Modal ---

const updateModal = document.getElementById("updateModal");
const inpUpdRepo = document.getElementById("updGithubRepo");
const selUpdChannel = document.getElementById("updChannel");
const chkUpdAuto = document.getElementById("updAutoCheck");
const elUpdOutput = document.getElementById("updateCheckOutput");

function populateGitHubLinks(info) {
  if (!info?.github_links) return;
  const g = info.github_links;
  elVersionPill.textContent = `v${info.app_version}`;
  document.getElementById("lnkGhBug").href = g.new_bug_url;
  document.getElementById("lnkGhFeature").href = g.new_feature_url;
  document.getElementById("lnkGhDiscuss").href = g.discussions_url;
  document.getElementById("lnkGhReleases").href = g.releases_url;

  document.getElementById("updateRuntimeBar").innerHTML = html`
    <span class="tag-pill">Version: v${info.app_version}</span>
    <span class="tag-pill">OS: ${info.os} (${info.arch})</span>
    <span class="tag-pill">Python ${info.python_version}</span>
    <span class="tag-pill">Platforms: Win · macOS · Linux · Android</span>
  `;

  document.getElementById("updateCommunityLinks").innerHTML = html`
    <a class="btn btn-secondary btn-sm" href="${g.new_bug_url}" target="_blank" rel="noopener">Report Bug (Issue)</a>
    <a class="btn btn-secondary btn-sm" href="${g.new_feature_url}" target="_blank" rel="noopener">Feature Request</a>
    <a class="btn btn-secondary btn-sm" href="${g.discussions_url}" target="_blank" rel="noopener">GitHub Discussions</a>
    <a class="btn btn-secondary btn-sm" href="${g.releases_url}" target="_blank" rel="noopener">All Releases</a>
  `;

  // `code` and **bold** only; the text itself goes through the escaping template
  const fmtMd = (txt) =>
    String(txt)
      .split(/(\*\*[^*]+\*\*|`[^`]+`)/)
      .map((part) =>
        part.startsWith("**") && part.length > 4
          ? html`<strong>${part.slice(2, -2)}</strong>`
          : part.startsWith("`") && part.length > 2
            ? html`<code class="mono" style="background:var(--bg-hover);padding:1px 4px;border-radius:3px;font-size:11.5px">${part.slice(1, -1)}</code>`
            : part
      );

  document.getElementById("changelogBox").innerHTML = html`${(info.changelog || []).map(
    (entry) => html`
      <div style="margin-bottom:10px">
        <strong class="mono">v${entry.version}</strong> <span style="color:var(--ink-muted)">(${entry.date})</span>
        <ul style="margin:4px 0 0 18px;padding:0">
          ${entry.items.map((it) => html`<li style="margin-bottom:3px">${fmtMd(it)}</li>`)}
        </ul>
      </div>`
  )}`;
}

async function openUpdateModal() {
  const info = await api.getVersionInfo();
  state.versionInfo = info;
  populateGitHubLinks(info);
  inpUpdRepo.value = info.update_config.github_repo;
  selUpdChannel.value = info.update_config.channel;
  chkUpdAuto.checked = info.update_config.auto_check_on_startup;
  elUpdOutput.hidden = true;
  updateModal.hidden = false;
}

elVersionPill.addEventListener("click", openUpdateModal);
document.getElementById("lnkCheckUpdate").addEventListener("click", (e) => {
  e.preventDefault();
  openUpdateModal();
});
document.getElementById("btnBannerOpenUpdate").addEventListener("click", openUpdateModal);
document.getElementById("btnCloseUpdate").addEventListener("click", () => (updateModal.hidden = true));

function readUpdateForm() {
  return {
    github_repo: inpUpdRepo.value.trim() || "panelcraft-ai/panelcraft-ai",
    channel: selUpdChannel.value,
    auto_check_on_startup: chkUpdAuto.checked,
  };
}

document.getElementById("btnSaveUpdateCfg").addEventListener("click", async () => {
  try {
    await api.saveUpdateConfig(readUpdateForm());
    const info = await api.getVersionInfo();
    state.versionInfo = info;
    populateGitHubLinks(info);
    showToast(tr("Update settings saved.", "업데이트 설정을 저장했습니다."));
  } catch (err) {
    showToast(err.message);
  }
});

document.getElementById("btnCheckUpdateNow").addEventListener("click", async () => {
  elUpdOutput.hidden = false;
  elUpdOutput.textContent = "Checking GitHub Releases...";
  try {
    const res = await api.checkUpdates(readUpdateForm());
    const assetsHtml = res.assets.length
      ? html`<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">
          ${res.assets.map((a) => html`<a class="btn btn-primary btn-sm" href="${a.download_url}" target="_blank" rel="noopener">${a.platform}: ${a.name} (${a.size_mb}MB)</a>`)}
         </div>`
      : "";
    elUpdOutput.innerHTML = html`
      <div><strong style="color:${res.update_available ? "var(--accent-blue)" : res.status === "up_to_date" ? "var(--ok-green)" : "var(--warn-amber)"}">${res.message}</strong></div>
      <div style="font-size:11.5px;color:var(--ink-muted);margin-top:3px">Checked: ${res.checked_at} · <a href="${res.release_url}" target="_blank" rel="noopener">Open Releases Page</a></div>
      ${assetsHtml}
    `;
  } catch (err) {
    elUpdOutput.textContent = err.message;
  }
});

// --- New Manufacturer Organization Modal ---

const tenantModal = document.getElementById("tenantModal");
document.getElementById("btnNewTenant").addEventListener("click", () => {
  tenantModal.hidden = false;
  document.getElementById("tntName").focus();
});
document.getElementById("btnCloseTenant").addEventListener("click", () => (tenantModal.hidden = true));
document.getElementById("btnCancelTenant").addEventListener("click", () => (tenantModal.hidden = true));
document.getElementById("btnSaveTenant").addEventListener("click", async () => {
  const name = document.getElementById("tntName").value.trim();
  if (!name) {
    showToast("Please enter a manufacturer / organization name.");
    return;
  }
  const slug = name.replace(/[^A-Za-z0-9]/g, "").slice(0, 6).toUpperCase() || "ORG";
  let created;
  try {
    created = await api.createTenant({
    id: `TENANT-${slug}-${crypto.getRandomValues(new Uint32Array(1))[0].toString(36).toUpperCase()}`,
    name,
    industry: document.getElementById("tntIndustry").value.trim() || "Industrial Automation",
    titleblock_company: name.toUpperCase(),
    default_standard: document.getElementById("tntStandard").value,
    default_vendor: document.getElementById("tntVendor").value,
    default_plc: document.getElementById("tntPlc").value,
    });
  } catch (err) {
    showToast(err.message);
    return;
  }
  tenantModal.hidden = true;
  document.getElementById("tntName").value = "";
  await refreshTenantList(created.id);
  showToast(`Created organization workspace: ${created.name}`);
});

// --- SaaS Authentication & RBAC Modal ---

const authModal = document.getElementById("authModal");
const elAuthBadge = document.getElementById("authBadgeLabel");
const elAuthStatus = document.getElementById("authStatusBox");
const elAuthRegExtra = document.getElementById("authRegisterExtra");
const btnToggleReg = document.getElementById("btnToggleReg");
const btnAuthSubmit = document.getElementById("btnAuthSubmit");
const btnLogout = document.getElementById("btnLogout");
let isRegisterMode = false;

async function refreshAuthStatus() {
  const me = await api.authMe();
  state.authRequired = me.auth_required;
  state.me = me.authenticated ? me.user : null;
  if (!state.me) setAuthToken("");
  const user = state.me;
  elAuthBadge.textContent = user ? `${user.full_name} (${user.role})` : tr("Local mode", "로컬 모드");
  btnLogout.hidden = !user;
  document.getElementById("btnChangePassword").hidden = !user;
  document.getElementById("authLocalOnly").hidden = me.auth_required;
  btnToggleReg.hidden = me.auth_required;
  btnAuthSubmit.hidden = me.auth_required;
  // Only the platform administrator (or the local user) can change these; the server enforces it as well
  document.getElementById("btnNewTenant").hidden = !me.platform_admin;
  document.getElementById("btnSaveLlm").disabled = !me.platform_admin;
  document.getElementById("btnTestLlm").disabled = !me.platform_admin;
  document.getElementById("btnSaveUpdateCfg").disabled = !me.platform_admin;
  elAuthStatus.innerHTML = user
    ? html`
        <div><strong>${tr("Signed in:", "로그인:")}</strong> ${user.full_name} (<span class="mono">${user.email}</span>) · <span class="tag-pill">${user.role.toUpperCase()}</span></div>
        <div style="margin-top:4px;font-size:11.5px;color:var(--ink-muted)">DB: ${me.db?.backend || "-"}</div>`
    : html`
        <div><strong>${tr("Local mode without sign-in", "로그인 없는 로컬 모드")}</strong> — ${tr(
          "only this computer can connect, with full permissions. For a team, run the server with PANELCRAFT_AUTH_REQUIRED=true.",
          "이 컴퓨터에서만 접속할 수 있고 모든 권한이 있습니다. 여러 사람이 쓰려면 PANELCRAFT_AUTH_REQUIRED=true 로 서버를 실행하세요."
        )}</div>
        <div style="margin-top:4px;font-size:11.5px;color:var(--ink-muted)">DB: ${me.db?.backend || "-"}</div>`;
}

async function refreshUserAdmin() {
  const box = document.getElementById("userAdmin");
  if (authModal.hidden || (state.authRequired && state.me?.role !== "admin")) {
    box.replaceChildren();
    return;
  }
  await renderUserAdmin(box, { tenants: state.tenants, tenantId: state.activeTenantId, me: state.me, showToast });
}

document.getElementById("btnOpenAuth").addEventListener("click", async () => {
  isRegisterMode = false;
  elAuthRegExtra.hidden = true;
  btnAuthSubmit.textContent = "Sign In";
  btnToggleReg.textContent = "Register New Account";
  try {
    await refreshAuthStatus();
    authModal.hidden = false;
    await refreshUserAdmin();
  } catch (err) {
    showToast(err.message);
  }
});
document.getElementById("btnCloseAuth").addEventListener("click", () => (authModal.hidden = true));
document.getElementById("btnChangePassword").addEventListener("click", async () => {
  if (await changePassword()) showToast(tr("Password changed.", "비밀번호를 변경했습니다."));
});

btnToggleReg.addEventListener("click", () => {
  isRegisterMode = !isRegisterMode;
  elAuthRegExtra.hidden = !isRegisterMode;
  btnAuthSubmit.textContent = isRegisterMode ? "Create Account & Sign In" : "Sign In";
  btnToggleReg.textContent = isRegisterMode ? "Back to Sign In" : "Register New Account";
});

document.querySelectorAll("[data-demo-login]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const [email, password] = btn.dataset.demoLogin.split("|");
    try {
      const res = await api.login(email, password);
      setAuthToken(res.access_token);
      await refreshAuthStatus();
      authModal.hidden = true;
      showToast(`Signed in as ${res.user.full_name} (${res.user.role})`);
    } catch (err) {
      showToast(err.message);
    }
  });
});

btnAuthSubmit.addEventListener("click", async () => {
  const email = document.getElementById("authEmail").value.trim();
  const password = document.getElementById("authPassword").value;
  if (!email || !password) {
    showToast("Please enter email and password.");
    return;
  }
  try {
    const res = isRegisterMode
      ? await api.register({
          email,
          password,
          full_name: document.getElementById("authFullName").value.trim() || email.split("@")[0],
          role: document.getElementById("authRole").value,
          tenant_id: state.activeTenantId,
        })
      : await api.login(email, password);
    setAuthToken(res.access_token);
    await refreshAuthStatus();
    authModal.hidden = true;
    showToast(`Welcome, ${res.user.full_name} (${res.user.role})!`);
  } catch (err) {
    showToast(err.message);
  }
});

btnLogout.addEventListener("click", async () => {
  setAuthToken("");
  authModal.hidden = true;
  if (state.authRequired) window.location.reload(); // drops every loaded project from memory
  else await refreshAuthStatus();
});

// --- Model Context Protocol (MCP) Server & Live Tool Playground ---

const mcpModal = document.getElementById("mcpModal");
const elMcpMeta = document.getElementById("mcpMetaBox");
const elMcpConfigCode = document.getElementById("mcpConfigCode");
const elMcpToolSelect = document.getElementById("mcpToolSelect");
const elMcpToolDesc = document.getElementById("mcpToolDesc");
const elMcpArgsInput = document.getElementById("mcpArgsInput");
const elMcpOutput = document.getElementById("mcpOutputCode");
let mcpInfoCache = null;

function defaultArgsForMcpTool(toolName) {
  const pid = state.activeProjectId;
  const presets = {
    list_tenants: {},
    list_projects: { tenant_id: state.activeTenantId },
    get_panel_design_summary: { project_id: pid },
    create_project_from_rfp: {
      spec_text: "3P 380V, 2x 1.5kW VFD conveyors, 2x 750W servos, 12 pneumatic solenoids, PLe safety circuit",
      project_name: "MCP Auto-Designed Cell Panel",
      tenant_id: state.activeTenantId,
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

document.getElementById("btnOpenMcp").addEventListener("click", async () => {
  try {
    mcpInfoCache = await api.getMcpInfo();
    elMcpMeta.innerHTML = html`
      <div><strong>Server:</strong> <span class="mono">${mcpInfoCache.name}</span> v${mcpInfoCache.version} · Protocol <span class="tag-pill">${mcpInfoCache.protocol_version}</span></div>
      <div style="margin-top:4px;font-size:12px;color:var(--ink-secondary)">
        <strong>Streamable HTTP:</strong> <span class="mono">${mcpInfoCache.transports.streamable_http}</span> &nbsp;|&nbsp;
        <strong>Stdio:</strong> <span class="mono">${mcpInfoCache.transports.stdio_command.join(" ")}</span>
      </div>
      <div style="margin-top:4px;font-size:12px;color:var(--ok-green)">
        <strong>Registered:</strong> ${mcpInfoCache.tools_count} Engineering Tools · ${mcpInfoCache.resources_count} Resources · ${mcpInfoCache.prompts_count} Prompts
      </div>
    `;
    elMcpConfigCode.textContent = JSON.stringify(mcpInfoCache.client_configs.claude_desktop_stdio, null, 2);
    elMcpToolSelect.innerHTML = html`${mcpInfoCache.tools.map((tool) => html`<option value="${tool.name}">${tool.name}</option>`)}`;
    elMcpToolSelect.value = "get_panel_design_summary";
    updateMcpToolSelection();
    elMcpOutput.textContent = "// Click 'Execute tools/call' to send a live JSON-RPC 2.0 request to POST /mcp";
    mcpModal.hidden = false;
  } catch (err) {
    showToast(err.message);
  }
});

document.getElementById("btnCloseMcp").addEventListener("click", () => (mcpModal.hidden = true));
elMcpToolSelect.addEventListener("change", updateMcpToolSelection);

document.getElementById("btnMcpCfgStdio").addEventListener("click", () => {
  if (!mcpInfoCache) return;
  elMcpConfigCode.textContent = JSON.stringify(mcpInfoCache.client_configs.claude_desktop_stdio, null, 2);
});
document.getElementById("btnMcpCfgHttp").addEventListener("click", () => {
  if (!mcpInfoCache) return;
  elMcpConfigCode.textContent = JSON.stringify(mcpInfoCache.client_configs.streamable_http, null, 2);
});
document.getElementById("btnCopyMcpCfg").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(elMcpConfigCode.textContent);
    showToast("Copied MCP client configuration JSON.");
  } catch {
    showToast("Select and copy the MCP JSON block.");
  }
});

document.getElementById("btnRunMcpTool").addEventListener("click", async () => {
  const toolName = elMcpToolSelect.value;
  let parsedArgs = {};
  try {
    parsedArgs = JSON.parse(elMcpArgsInput.value || "{}");
  } catch (e) {
    showToast(`Invalid JSON arguments: ${e.message}`);
    return;
  }
  elMcpOutput.textContent = "Executing MCP JSON-RPC 2.0 tools/call ...";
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
      showToast(`MCP tool '${toolName}' applied to workspace.`);
    }
  } catch (err) {
    elMcpOutput.textContent = `ERROR: ${err.message}`;
  }
});

// Register PWA Service Worker (Android / Desktop installable)
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// Start: sign in if the server requires it, then load the workspace
let askingForLogin = null;

function requireLogin(message = "") {
  askingForLogin ??= showLoginGate(message).then(async () => {
    askingForLogin = null;
    await startWorkspace();
  });
  return askingForLogin;
}

document.addEventListener("panelcraft:signed-out", (event) => {
  setAuthToken("");
  if (state.authRequired) requireLogin(event.detail);
});

async function startWorkspace() {
  if (isNativeApp() && !getServerUrl()) {
    requireLogin(); // first start of the Android app: the company server has to be entered
    return;
  }
  try {
    await refreshAuthStatus();
  } catch (err) {
    // No server reachable: in the Android app the address may still have to be entered
    state.authRequired = true;
    requireLogin(err.message);
    return;
  }
  if (state.authRequired && !state.me) {
    requireLogin();
    return;
  }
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
          if (!u.update_available) return;
          document.getElementById("updateBannerText").textContent = `Update available: PanelCraft AI v${u.latest_version} (current v${u.current_version})`;
          document.getElementById("updateBanner").hidden = false;
        })
        .catch(() => {});
    }
    await refreshTenantList();
  } catch (err) {
    showToast(err.message);
  }
}

syncLangButtons();
startWorkspace();
