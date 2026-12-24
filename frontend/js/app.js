/** PanelCraft AI — workspace controller: top bar, steps, saving and dialogs. */

import { api, download, getServerUrl, isNativeApp, setAuthToken } from "./api.js";
import { askConfirm, askForm } from "./dialog.js";
import { html } from "./html.js";
import { applyStaticTranslations, getLang, setLang, t, tr } from "./i18n.js";
import { PLCS, POWER_SYSTEMS, STANDARDS, VENDORS, isUnselected, openFolds, startCards, won } from "./ui.js";
import { changePassword, renderUserAdmin, showLoginGate } from "./components/accountView.js";
import { renderBomView } from "./components/bomView.js";
import { renderIoPlcView } from "./components/ioPlcView.js";
import { renderLayoutView } from "./components/layoutView.js";
import { renderLibraryView } from "./components/libraryView.js";
import { renderLoadsView } from "./components/loadTable.js";
import { renderRevisionsView } from "./components/revisionView.js";
import { renderSchematicView } from "./components/schematicView.js";
import { renderVerifyView } from "./components/verifyView.js";

/** The work steps in order, with the text key of their name. */
const STEPS = [
  ["loads", "navLoads"],
  ["bom", "navBom"],
  ["io", "navIo"],
  ["schematic", "navSchematic"],
  ["layout", "navLayout"],
  ["verify", "navVerify"],
  ["revisions", "navRevisions"],
];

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

const elTenantSelect = document.getElementById("tenantSelect");
const elProjectSelect = document.getElementById("projectSelect");
const elSummaryStrip = document.getElementById("summaryStrip");
const elViewContainer = document.getElementById("viewContainer");
const elStepNav = document.getElementById("stepNav");
const elBadgeRule = document.getElementById("badgeRuleStatus");
const elSyncDot = document.getElementById("syncDot");
const elSyncText = document.getElementById("syncText");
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
  elSyncText.textContent = syncing ? t("saving") : t("saved");
}

function updateLlmBadge(cfg) {
  if (!cfg) return;
  document.getElementById("llmStatusLabel").textContent = cfg.provider === "builtin" ? tr("Built-in", "내장") : cfg.model;
}

function updateAccountLabel() {
  document.getElementById("authBadgeLabel").textContent = state.me?.full_name || t("menu");
}

function syncLanguage() {
  document.getElementById("btnLangEn").classList.toggle("active", getLang() === "en");
  document.getElementById("btnLangKo").classList.toggle("active", getLang() === "ko");
  applyStaticTranslations();
  updateLlmBadge(state.llmConfig);
  updateAccountLabel();
  setSyncState(false);
}

const hasLoads = () => Boolean(state.design?.project.loads.length);

/** One line with the results everybody asks for, and what is still wrong. */
function renderSummaryStrip() {
  elSummaryStrip.hidden = !hasLoads();
  elBadgeRule.hidden = !hasLoads();
  document.getElementById("btnExportMenu").hidden = !hasLoads();
  document.getElementById("btnDeleteProject").hidden = !state.design;
  if (!hasLoads()) return;
  const { power_summary: s, bom, bom_total_krw, rule_checks } = state.design;
  const errors = rule_checks.filter((r) => r.severity === "ERROR").length;
  const warnings = rule_checks.filter((r) => r.severity === "WARNING").length;
  const unpriced = bom.filter((b) => b.unit_price_krw <= 0).length;
  const tone = errors ? "err" : warnings ? "warn" : "ok";
  const verdict = errors
    ? tr(`${errors} to fix →`, `오류 ${errors}건 고치기 →`)
    : warnings
      ? tr(`${warnings} to review →`, `주의 ${warnings}건 확인 →`)
      : tr("No findings", "이상 없음");

  elSummaryStrip.innerHTML = html`
    <span><small>${tr("Load", "설비 용량")}</small><b>${s.total_connected_kw} kW</b></span>
    <span><small>${tr("Main breaker", "주 차단기")}</small>${
      isUnselected(s.main_breaker_part) ? html`<b class="text-err">${tr("not selected", "미선정")}</b>` : html`<b>${s.main_breaker_rating_a} A</b>`
    }</span>
    <span><small>${tr("Enclosure", "외함")}</small><b>${s.enclosure_size_mm.replace(/ mm.*/, "")}</b></span>
    <span><small>${tr("Material", "자재비")}</small><b>${won(bom_total_krw)}</b>
      ${unpriced ? html` <em class="text-err">${tr(`(${unpriced} without price not included)`, `(단가 없는 ${unpriced}건 제외)`)}</em>` : ""}</span>
    <button type="button" class="check-btn ${tone}" data-go="verify">${verdict}</button>
  `;
  elBadgeRule.className = `nav-badge ${tone}`;
  elBadgeRule.textContent = errors || warnings || "✓";
}

let renderNo = 0;

const focusKey = (el) => (el?.id ? `#${CSS.escape(el.id)}` : el?.dataset?.field ? `[data-field="${el.dataset.field}"][data-idx="${el.dataset.idx}"]` : "");

/** True while the user has typed something in the view that is not saved yet; rendering now would erase it. */
function isTyping() {
  const el = document.activeElement;
  return elViewContainer.contains(el) && ["INPUT", "TEXTAREA"].includes(el.tagName) && el.type !== "file" && el.type !== "checkbox" && el.value !== el.defaultValue;
}

function renderStart(view, title, cards) {
  view.innerHTML = html`<div class="panel"><div class="panel-body"><p class="lead">${title}</p>${startCards(cards)}</div></div>`;
}

function renderStepNav() {
  const at = STEPS.findIndex(([tab]) => tab === state.activeTab);
  elStepNav.hidden = at < 0 || !hasLoads();
  const link = (step, text, cls) => (step ? html`<button type="button" class="btn ${cls}" data-go="${step[0]}">${text(t(step[1]))}</button>` : "");
  elStepNav.innerHTML = html`
    ${link(STEPS[at - 1], (name) => `← ${name}`, "btn-secondary")}
    ${link(STEPS[at + 1], (name) => tr(`Next: ${name} →`, `다음: ${name} →`), "btn-primary")}`;
}

async function renderActiveView() {
  const no = ++renderNo;
  const { design, activeTab: tab } = state;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  renderSummaryStrip();
  renderStepNav();

  // Built off-screen so that a slow view never replaces the one the user has switched to meanwhile
  const view = document.createElement("div");
  const canEdit = !state.me || state.me.permissions.includes("manage_catalog");
  if (tab === "library") {
    await renderLibraryView(view, { project: design?.project ?? null, tenantId: state.activeTenantId, canEdit, onReload: handleReloadDesign, showToast, showNotice });
  } else if (!design) {
    renderStart(view, tr("How do you want to start?", "어떻게 시작할까요?"), [
      { action: ["press", "btnOpenCopilot"], title: t("newFromSpec"), text: t("newFromSpecSub") },
      { action: ["press", "btnNewProject"], title: t("newEmpty"), text: t("newEmptySub") },
    ]);
  } else if (!hasLoads() && !["loads", "revisions"].includes(tab)) {
    renderStart(view, tr("This step needs loads. Enter them first.", "먼저 부하를 입력해야 볼 수 있습니다."), [
      { action: ["go", "loads"], title: `1. ${t("navLoads")}`, text: tr("Results appear here as soon as there is one load.", "부하가 하나라도 있으면 결과가 바로 나옵니다.") },
    ]);
  } else {
    switch (tab) {
      case "loads":
        await renderLoadsView(view, design, { onUpdateProject: handleUpdateProject, onReload: handleReloadDesign, onSpec: () => openSpecDialog(design.project), showToast, showNotice });
        break;
      case "bom":
        renderBomView(view, design, { canEdit, onReload: handleReloadDesign, showToast, showNotice });
        break;
      case "io":
        renderIoPlcView(view, design, showToast);
        break;
      case "schematic":
        renderSchematicView(view, design);
        break;
      case "layout":
        renderLayoutView(view, design, handleReloadDesign, showToast);
        break;
      case "verify":
        renderVerifyView(view, design);
        break;
      case "revisions":
        await renderRevisionsView(view, design, handleReloadDesign, showToast, state.me);
        break;
    }
  }
  if (no !== renderNo) return;
  const focused = elViewContainer.contains(document.activeElement) ? focusKey(document.activeElement) : "";
  elViewContainer.replaceChildren(view);
  if (focused) view.querySelector(focused)?.focus();
}

/** Open a step, optionally with folded sections opened. With load tags (a,b), those rows of the load list are shown and marked. */
async function goTab(tab, loadTags = "", folds = "") {
  state.activeTab = tab;
  if (folds) openFolds(folds);
  try {
    await renderActiveView();
  } catch (err) {
    showToast(err.message);
    return;
  }
  const wanted = loadTags.split(",");
  const rows = [...elViewContainer.querySelectorAll('[data-field="tag"]')].filter((el) => wanted.includes(el.value)).map((el) => el.closest("tr"));
  if (!rows.length) {
    window.scrollTo(0, 0);
    return;
  }
  rows[0].scrollIntoView({ block: "center" });
  rows.forEach((row) => row.classList.add("flash"));
  setTimeout(() => rows.forEach((row) => row.classList.remove("flash")), 2500);
}

async function refreshTenantList(selectTenantId = null) {
  state.tenants = await api.listTenants();
  elTenantSelect.innerHTML = html`${state.tenants.map((org) => html`<option value="${org.id}">${org.name}</option>`)}`;
  document.getElementById("orgRow").hidden = state.tenants.length < 2;
  const targetTenant = selectTenantId || state.tenants.find((org) => org.id === state.activeTenantId)?.id || state.tenants[0]?.id;
  if (targetTenant) {
    state.activeTenantId = targetTenant;
    elTenantSelect.value = targetTenant;
    await refreshProjectList();
  }
}

/** The name; with the number when another project has the same name. */
const projectLabel = ({ id, name }) => (state.projects.some((p) => p.name === name && p.id !== id) ? `${name} (${id})` : name);

async function refreshProjectList(selectId = null) {
  state.projects = await api.listProjects(state.activeTenantId);
  elProjectSelect.innerHTML = html`${state.projects.map((p) => html`<option value="${p.id}">${projectLabel(p)}</option>`)}`;

  elProjectSelect.hidden = !state.projects.length;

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
  if (state.activeProjectId) await loadProject(state.activeProjectId);
  else await renderActiveView();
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
      const opt = [...elProjectSelect.options].find((o) => o.value === next.id);
      if (opt) opt.textContent = projectLabel(state.design.project);
      if (pendingSaves === 1) {
        if (isTyping()) document.activeElement.addEventListener("blur", () => pendingSaves || renderActiveView(), { once: true });
        else await renderActiveView();
      }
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

// --- Top bar and steps ---

for (const [id, lang] of [["btnLangEn", "en"], ["btnLangKo", "ko"]]) {
  document.getElementById(id).addEventListener("click", () => {
    setLang(lang);
    syncLanguage();
    renderActiveView().catch((err) => showToast(err.message));
  });
}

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
      { name: "client", label: tr("Client (optional)", "고객사 (선택)") },
      { name: "power_system", label: tr("Supply", "전원"), options: POWER_SYSTEMS, value: org.default_standard === "UL 508A" ? "3P_480V_60Hz" : "3P_380V_60Hz" },
      { name: "id", label: tr("Project number", "프로젝트 번호"), value: `PRJ-${Date.now().toString(36).toUpperCase()}`, required: true, hint: tr("Letters, digits, - and _. Used in file names and drawings.", "영문·숫자·-·_ 만 쓸 수 있고 파일 이름과 도면에 들어갑니다.") },
    ],
    submitLabel: tr("Create", "만들기"),
    onSubmit: async (v) => {
      if (state.projects.some((p) => p.id === v.id.trim())) throw new Error(tr("This number is already used.", "이미 사용 중인 번호입니다."));
      return api.saveProject({
        id: v.id.trim(),
        name: v.name.trim(),
        client: v.client.trim(),
        tenant_id: org.id,
        settings: {
          standard_profile: org.default_standard,
          power_system: v.power_system,
          preferred_vendor: org.default_vendor,
          plc_vendor: org.default_plc,
        },
      });
    },
  });
  if (!created) return;
  state.activeTab = "loads";
  await refreshProjectList(created.project.id);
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

function closeMenus() {
  document.querySelectorAll(".dropdown-menu").forEach((m) => (m.hidden = true));
  document.querySelectorAll("[data-menu]").forEach((b) => b.setAttribute("aria-expanded", "false"));
}

const closeModal = (modal) => {
  modal.hidden = true;
};

/*
 * Clicks used all over the page: data-menu opens a menu, data-tab / data-go open a step, data-press presses another button,
 * data-close-modal closes the dialog around it, links to /api/ become downloads with the sign-in token.
 */
document.addEventListener("click", (event) => {
  const at = (selector) => event.target.closest?.(selector);
  const opener = at("[data-menu]");
  const menu = opener && document.getElementById(opener.dataset.menu);
  const openIt = menu?.hidden;
  if (!(at(".dropdown-menu") && at("summary, .menu-row"))) closeMenus();
  if (openIt) {
    menu.hidden = false;
    opener.setAttribute("aria-expanded", "true");
  }
  const step = at("[data-tab], [data-go]");
  if (step) goTab(step.dataset.tab || step.dataset.go, step.dataset.goTag, step.dataset.goOpen);
  if (at("[data-press]")) document.getElementById(at("[data-press]").dataset.press).click();
  if (at("[data-close-modal]")) closeModal(at(".modal-backdrop"));
  const link = at('a[href^="/api/"], [data-export]');
  if (link) {
    event.preventDefault();
    if (!link.dataset.export) startDownload(link.getAttribute("href"));
    else if (state.activeProjectId) startDownload(api.exportUrl(state.activeProjectId, link.dataset.export));
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
  closeMenus();
  const modal = [...document.querySelectorAll(".modal-backdrop:not([hidden])")].pop();
  if (modal) closeModal(modal);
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

// --- Draft from a specification ---

const copilotModal = document.getElementById("copilotModal");
const inpName = document.getElementById("copilotProjectName");
const inpPrompt = document.getElementById("copilotPrompt");
const inpPdfFile = document.getElementById("copilotPdfFile");
const elCopilotError = document.getElementById("copilotError");
const btnRunCopilot = document.getElementById("btnRunCopilot");
let draftInto = null; // the empty project that receives the draft; null = a new project

function openSpecDialog(intoProject = null) {
  draftInto = intoProject;
  document.getElementById("copilotNameField").hidden = Boolean(intoProject);
  inpName.value = "";
  inpPrompt.value = "";
  inpPrompt.disabled = false;
  inpPdfFile.value = "";
  elCopilotError.hidden = true;
  document.getElementById("copilotWhere").textContent =
    !state.llmConfig || state.llmConfig.provider === "builtin"
      ? tr("Read on this server only. Check every value of the draft against the original.", "이 서버 안에서만 읽습니다. 초안의 모든 값을 원문과 대조하세요.")
      : tr(`The text is sent to the configured AI engine (${state.llmConfig.model}). Check every value of the draft against the original.`, `내용이 설정된 AI 엔진(${state.llmConfig.model})으로 전송됩니다. 초안의 모든 값을 원문과 대조하세요.`);
  copilotModal.hidden = false;
  inpPrompt.focus();
}

document.getElementById("btnOpenCopilot").addEventListener("click", () => openSpecDialog());

inpPdfFile.addEventListener("change", () => {
  inpPrompt.disabled = Boolean(inpPdfFile.files.length); // the file is used, not the text
});

document.querySelectorAll("[data-preset]").forEach((chip) => {
  chip.addEventListener("click", () => {
    inpPdfFile.value = "";
    inpPrompt.disabled = false;
    inpPrompt.value = chip.dataset.preset;
  });
});

btnRunCopilot.addEventListener("click", async () => {
  const file = inpPdfFile.files?.[0];
  const prompt = inpPrompt.value.trim();
  const name = inpName.value.trim();
  const fail = (message) => {
    elCopilotError.textContent = message;
    elCopilotError.hidden = false;
  };
  if (!file && !prompt) {
    fail(tr("Choose a file or enter the text.", "파일을 고르거나 내용을 입력하세요."));
    return;
  }
  btnRunCopilot.disabled = true;
  elCopilotError.hidden = true;
  try {
    const parsed = file
      ? await api.parsePdfCopilot(file, name, state.activeTenantId)
      : await api.parseCopilot({ prompt, tenant_id: state.activeTenantId, project_name: name || null });
    const draft = parsed.suggested_project;
    const saved = await api.saveProject(draftInto ? { ...draftInto, settings: draft.settings, loads: draft.loads } : draft);
    closeModal(copilotModal);
    state.activeTab = "loads";
    await refreshProjectList(saved.project.id);
    showNotice(tr("Draft made. Check every item against the specification.", "초안을 만들었습니다. 모든 항목을 사양서와 대조하세요."), parsed.extracted_notes);
  } catch (err) {
    fail(err.message);
  } finally {
    btnRunCopilot.disabled = false;
  }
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

document.getElementById("btnTestLlm").addEventListener("click", async () => {
  elLlmTestRes.hidden = false;
  elLlmTestRes.textContent = tr("Testing…", "시험 중…");
  try {
    const res = await api.testLlmConfig(readLlmForm());
    elLlmTestRes.innerHTML = html`<strong style="color:${res.ok ? "var(--ok-green)" : "var(--err-red)"}">${res.ok ? tr("Connected", "연결됨") : tr("Failed", "실패")}</strong> — ${res.message}`;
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
    showToast(tr("AI engine saved.", "AI 엔진 설정을 저장했습니다."));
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
  document.getElementById("versionLabel").textContent = `v${info.app_version}`;
  document.getElementById("lnkGhBug").href = g.new_bug_url;

  document.getElementById("updateRuntimeBar").textContent = `v${info.app_version} · ${info.os} (${info.arch})`;
  document.getElementById("updateCommunityLinks").innerHTML = html`${[
    [g.releases_url, tr("Installers", "설치 파일")],
    [g.new_bug_url, tr("Report a problem", "문제 알리기")],
    [g.new_feature_url, tr("Suggest a feature", "기능 제안")],
    [g.discussions_url, tr("Ask a question", "질문하기")],
  ].map(([url, text]) => html`<a class="btn btn-secondary btn-sm" href="${url}" target="_blank" rel="noopener">${text}</a>`)}`;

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

for (const id of ["btnOpenUpdate", "btnBannerOpenUpdate"]) {
  document.getElementById(id).addEventListener("click", () => openUpdateModal().catch((err) => showToast(err.message)));
}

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
  elUpdOutput.textContent = tr("Checking…", "확인 중…");
  try {
    const res = await api.checkUpdates(readUpdateForm());
    const assetsHtml = res.assets.length
      ? html`<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">
          ${res.assets.map((a) => html`<a class="btn btn-primary btn-sm" href="${a.download_url}" target="_blank" rel="noopener">${a.platform}: ${a.name} (${a.size_mb}MB)</a>`)}
         </div>`
      : "";
    elUpdOutput.innerHTML = html`
      <div><strong style="color:${res.update_available ? "var(--accent-blue)" : res.status === "up_to_date" ? "var(--ok-green)" : "var(--warn-amber)"}">${res.message}</strong></div>
      <div style="font-size:11.5px;color:var(--ink-muted);margin-top:3px">${res.checked_at} · <a href="${res.release_url}" target="_blank" rel="noopener">${tr("Open the release page", "배포 페이지 열기")}</a></div>
      ${assetsHtml}
    `;
  } catch (err) {
    elUpdOutput.textContent = err.message;
  }
});

// --- New organization ---

document.getElementById("btnNewTenant").addEventListener("click", async () => {
  const created = await askForm({
    title: tr("Add an organization", "조직 추가"),
    message: tr("Each organization has its own projects, parts and users. It cannot see the data of others.", "조직마다 프로젝트·부품·사용자가 따로 있고, 다른 조직의 자료는 볼 수 없습니다."),
    fields: [
      { name: "name", label: tr("Company name", "회사 이름"), required: true, hint: tr("Printed in the title block of the drawings.", "도면 표제란에 들어갑니다.") },
      { name: "default_standard", label: tr("Usual standard", "주로 쓰는 규격"), options: STANDARDS },
      { name: "default_vendor", label: tr("Usual parts maker", "주로 쓰는 전장품 제조사"), options: VENDORS },
      { name: "default_plc", label: tr("Usual PLC", "주로 쓰는 PLC"), options: PLCS },
    ],
    submitLabel: tr("Add", "추가"),
    onSubmit: (v) => {
      const name = v.name.trim();
      const slug = name.replace(/[^A-Za-z0-9]/g, "").slice(0, 6).toUpperCase() || "ORG";
      return api.createTenant({
        ...v,
        id: `TENANT-${slug}-${crypto.getRandomValues(new Uint32Array(1))[0].toString(36).toUpperCase()}`,
        name,
        industry: "Industrial Automation",
        titleblock_company: name.toUpperCase(),
      });
    },
  });
  if (!created) return;
  await refreshTenantList(created.id);
  showToast(tr(`Added: ${created.name}`, `조직을 추가했습니다: ${created.name}`));
});

// --- Account and users ---

const authModal = document.getElementById("authModal");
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
  updateAccountLabel();
  btnLogout.hidden = !user;
  document.getElementById("btnChangePassword").hidden = !user;
  document.getElementById("authLocalOnly").hidden = me.auth_required;
  // Only the platform administrator (or the local user) can change these; the server enforces it as well
  document.getElementById("btnNewTenant").hidden = !me.platform_admin;
  document.getElementById("btnSaveLlm").disabled = !me.platform_admin;
  document.getElementById("btnTestLlm").disabled = !me.platform_admin;
  document.getElementById("btnSaveUpdateCfg").disabled = !me.platform_admin;
  elAuthStatus.innerHTML = user
    ? html`
        <strong>${user.full_name}</strong> · ${user.email} · ${t(`role${user.role[0].toUpperCase()}${user.role.slice(1)}`)}`
    : html`<strong>${tr("Used on this computer without signing in.", "이 컴퓨터에서 로그인 없이 사용 중입니다.")}</strong>
        ${tr("Others cannot connect. To work as a team, set up the shared server described in the README (1-B).", "다른 사람은 접속할 수 없습니다. 여러 명이 쓰려면 README의 1-B 공용 서버를 설치하세요.")}`;
}

async function refreshUserAdmin() {
  const box = document.getElementById("userAdmin");
  if (authModal.hidden || (state.authRequired && state.me?.role !== "admin")) {
    box.replaceChildren();
    return;
  }
  await renderUserAdmin(box, { tenants: state.tenants, tenantId: state.activeTenantId, me: state.me, showToast });
}

function setRegisterMode(on) {
  isRegisterMode = on;
  elAuthRegExtra.hidden = !on;
  btnAuthSubmit.textContent = t(on ? "btnRegister" : "btnSignIn");
  btnToggleReg.textContent = t(on ? "btnHaveAccount" : "btnRegister");
}

document.getElementById("btnOpenAuth").addEventListener("click", async () => {
  setRegisterMode(false);
  try {
    await refreshAuthStatus();
    authModal.hidden = false;
    await refreshUserAdmin();
  } catch (err) {
    showToast(err.message);
  }
});
document.getElementById("btnChangePassword").addEventListener("click", async () => {
  if (await changePassword()) showToast(tr("Password changed.", "비밀번호를 변경했습니다."));
});

btnToggleReg.addEventListener("click", () => setRegisterMode(!isRegisterMode));

function afterSignIn({ access_token: token, user }) {
  setAuthToken(token);
  closeModal(authModal);
  showToast(tr(`Signed in as ${user.full_name}`, `${user.full_name} 계정으로 로그인했습니다.`));
  return refreshAuthStatus();
}

document.querySelectorAll("[data-demo-login]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const [email, password] = btn.dataset.demoLogin.split("|");
    try {
      await afterSignIn(await api.login(email, password));
    } catch (err) {
      showToast(err.message);
    }
  });
});

btnAuthSubmit.addEventListener("click", async () => {
  const email = document.getElementById("authEmail").value.trim();
  const password = document.getElementById("authPassword").value;
  if (!email || !password) {
    showToast(tr("Enter email and password.", "이메일과 비밀번호를 입력하세요."));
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
    await afterSignIn(res);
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

// --- MCP connection ---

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
    elMcpMeta.textContent = `${mcpInfoCache.name} v${mcpInfoCache.version} · MCP ${mcpInfoCache.protocol_version} · ${mcpInfoCache.tools_count} tools`;
    elMcpConfigCode.textContent = JSON.stringify(mcpInfoCache.client_configs.claude_desktop_stdio, null, 2);
    elMcpToolSelect.innerHTML = html`${mcpInfoCache.tools.map((tool) => html`<option value="${tool.name}">${tool.name}</option>`)}`;
    elMcpToolSelect.value = "get_panel_design_summary";
    updateMcpToolSelection();
    elMcpOutput.textContent = "";
    mcpModal.hidden = false;
  } catch (err) {
    showToast(err.message);
  }
});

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
    showToast(tr("Copied.", "복사했습니다."));
  } catch {
    showToast(tr("Select the text and copy it.", "글을 선택해 복사하세요."));
  }
});

document.getElementById("btnRunMcpTool").addEventListener("click", async () => {
  const toolName = elMcpToolSelect.value;
  let parsedArgs = {};
  try {
    parsedArgs = JSON.parse(elMcpArgsInput.value || "{}");
  } catch (e) {
    showToast(tr(`Invalid JSON: ${e.message}`, `JSON 형식이 잘못되었습니다: ${e.message}`));
    return;
  }
  elMcpOutput.textContent = "…";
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
          document.getElementById("updateBannerText").textContent = tr(`Version ${u.latest_version} is available (now ${u.current_version}).`, `새 버전 ${u.latest_version}이 나왔습니다 (현재 ${u.current_version}).`);
          document.getElementById("updateBanner").hidden = false;
        })
        .catch(() => {});
    }
    await refreshTenantList();
  } catch (err) {
    showToast(err.message);
  }
}

syncLanguage();
startWorkspace();
