/** PanelCraft AI — workspace controller: top bar, steps, saving and dialogs. */

import { api, download, getServerUrl, isNativeApp, setAuthToken } from "./api.js";
import { askConfirm, askForm } from "./dialog.js";
import { html } from "./html.js";
import { applyStaticTranslations, getLang, setLang, t, tr } from "./i18n.js";
import { PLCS, POWER_SYSTEMS, STANDARDS, VENDORS, fieldProblem, isUnselected, openFolds, showField, startCards, won } from "./ui.js";
import { changePassword, renderUserAdmin, showLoginGate } from "./components/accountView.js";
import { renderBomView } from "./components/bomView.js";
import { renderIoPlcView } from "./components/ioPlcView.js";
import { renderLayoutView } from "./components/layoutView.js";
import { renderLibraryView } from "./components/libraryView.js";
import { renderLoadsView } from "./components/loadTable.js";
import { askConflict, askFileMode, askNewProject, askSaveAs, chooseProject, copyOf } from "./components/projectDialogs.js";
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

const LAST_KEY = "panelcraft_last";

/** Organization and project that were open last on this device. */
function lastOpened() {
  try {
    return JSON.parse(localStorage.getItem(LAST_KEY)) || {};
  } catch {
    return {};
  }
}

function rememberOpened(tenant, project) {
  try {
    localStorage.setItem(LAST_KEY, JSON.stringify({ tenant, project }));
  } catch {
    // storage is blocked: the most recently saved project opens next time
  }
}

const state = {
  tenants: [],
  activeTenantId: lastOpened().tenant ?? null,
  projects: [],
  activeProjectId: lastOpened().project ?? null,
  design: null,
  unsaved: false, // design.project has changes the server does not have yet; the results are older than them
  conflict: false, // somebody else saved or deleted the project meanwhile, so trying again does not help
  copyOf: null, // number of the project this one was split off from after such a conflict
  activeTab: "loads",
  llmConfig: null,
  versionInfo: null,
  me: null,
  authRequired: false,
};

const elTenantSelect = document.getElementById("tenantSelect");
const elProjectTitle = document.getElementById("projectTitle");
const elProjectFile = document.getElementById("projectFile");
const btnSaveProject = document.getElementById("btnSaveProject");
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
  const unsaved = state.unsaved && !syncing;
  elSyncDot.classList.toggle("syncing", syncing);
  elSyncDot.classList.toggle("unsaved", unsaved);
  elSyncText.classList.toggle("unsaved", unsaved);
  elSyncText.textContent = t(syncing ? "saving" : unsaved ? "unsaved" : "saved");
  btnSaveProject.classList.toggle("btn-primary", unsaved);
  btnSaveProject.classList.toggle("btn-secondary", !unsaved);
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

/** The server checks every permission itself; this only keeps controls away that would be refused. */
const can = (permission) => !state.me || state.me.permissions.includes(permission);
const canEditProject = () => can("edit_project");

function renderTopBar() {
  const project = state.design?.project;
  elProjectTitle.hidden = !project;
  elProjectTitle.innerHTML = project ? html`${project.name} <small>${project.id}</small>` : "";
  document.querySelector(".save-state").hidden = !project;
  document.getElementById("newMenuWrap").hidden = !canEditProject();
  document.getElementById("saveButtons").hidden = !project || !canEditProject();
  document.getElementById("btnDeleteProject").hidden = !project || !canEditProject();
}

const hasLoads = () => Boolean(state.design?.project.loads.length);

/** One line with the results everybody asks for, and what is still wrong. */
function renderSummaryStrip() {
  elSummaryStrip.hidden = !hasLoads();
  elBadgeRule.hidden = !hasLoads();
  document.getElementById("btnExportMenu").hidden = !hasLoads();
  if (!hasLoads()) return;
  const { power_summary: s, bom, bom_total_krw, rule_checks } = state.design;
  const errors = rule_checks.filter((r) => r.severity === "ERROR").length;
  const warnings = rule_checks.filter((r) => r.severity === "WARNING").length;
  const unpriced = bom.filter((b) => b.unit_price_krw <= 0).length;
  const tone = errors ? "err" : warnings ? "warn" : "ok";
  const verdict = errors
    ? canEditProject()
      ? tr(`${errors} to fix →`, `오류 ${errors}건 고치기 →`)
      : tr(`${errors} errors →`, `오류 ${errors}건 보기 →`)
    : warnings
      ? tr(`${warnings} to review →`, `주의 ${warnings}건 확인 →`)
      : tr("No findings", "이상 없음");

  elSummaryStrip.innerHTML = html`
    ${state.unsaved ? html`<em class="text-err">${tr("Results from before the change", "변경 전 계산 결과입니다")}</em>` : ""}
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

let pressed = false; // a mouse button or finger is down in the view: a redraw would swallow the click
let openedSelect = null; // the list the user is choosing from
elViewContainer.addEventListener("pointerdown", (event) => {
  openedSelect = event.target.closest("select");
  pressed = !openedSelect;
});
for (const type of ["pointerup", "pointercancel"]) window.addEventListener(type, () => setTimeout(() => (pressed = false))); // after the click
window.addEventListener("blur", () => (pressed = false));
elViewContainer.addEventListener("change", (event) => {
  if (event.target === openedSelect) openedSelect = null;
});

/** The user is in the middle of something that a redraw of the view would destroy. */
const isBusy = () => isTyping() || pressed || (openedSelect && openedSelect === document.activeElement) || Boolean(elViewContainer.querySelector(".dropdown-menu:not([hidden])"));

let waitingToRedraw = false;
/** Shows the new results as soon as the user has finished. */
async function redrawLater() {
  if (waitingToRedraw) return;
  waitingToRedraw = true;
  while (isBusy()) await new Promise((done) => setTimeout(done, 60));
  waitingToRedraw = false;
  if (!pendingSaves) await renderActiveView(); // otherwise the running save does it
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

async function drawView(view, tab, design) {
  const shared = { showToast, showNotice, onReload: handleReload, onServerChange: handleServerChange, saveFirst: saveNow, canEdit: canEditProject() };
  const forParts = { ...shared, canEdit: can("manage_catalog") };
  if (tab === "library") {
    await renderLibraryView(view, { ...forParts, project: design?.project ?? null, tenantId: state.activeTenantId });
  } else if (!design) {
    if (canEditProject()) {
      renderStart(view, tr("How do you want to start?", "어떻게 시작할까요?"), [
        { action: ["press", "btnOpenCopilot"], title: t("newFromSpec"), text: t("newFromSpecSub") },
        { action: ["press", "btnNewProject"], title: t("newEmpty"), text: t("newEmptySub") },
        { action: ["press", "projectFile"], title: t("openFile"), text: t("openFileSub") },
      ]);
    } else renderStart(view, tr("There are no projects yet.", "아직 프로젝트가 없습니다."), []);
  } else if (!hasLoads() && !["loads", "revisions"].includes(tab)) {
    renderStart(view, tr("This step needs loads. Enter them first.", "먼저 부하를 입력해야 볼 수 있습니다."), [
      { action: ["go", "loads"], title: `1. ${t("navLoads")}`, text: tr("Results appear here as soon as there is one load.", "부하가 하나라도 있으면 결과가 바로 나옵니다.") },
    ]);
  } else {
    switch (tab) {
      case "loads":
        await renderLoadsView(view, design, { ...shared, onUpdateProject: handleUpdateProject, onSpec: async () => (await saveNow()) && openSpecDialog(state.design.project) });
        break;
      case "bom":
        renderBomView(view, design, forParts);
        break;
      case "io":
        renderIoPlcView(view, design, shared);
        break;
      case "schematic":
        renderSchematicView(view, design);
        break;
      case "layout":
        renderLayoutView(view, design, shared);
        break;
      case "verify":
        renderVerifyView(view, design);
        break;
      case "revisions":
        await renderRevisionsView(view, design, { ...shared, me: state.me, can, redraw: renderActiveView, currentDesign: () => state.design });
        break;
    }
  }
}

async function renderActiveView() {
  const no = ++renderNo;
  const { design, activeTab: tab } = state;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  renderTopBar();
  renderSummaryStrip();
  renderStepNav();

  // Built off-screen so that a slow view never replaces the one the user has switched to meanwhile
  const view = document.createElement("div");
  try {
    await drawView(view, tab, design);
  } catch (err) {
    renderStart(view, err.message, [{ action: ["go", tab], title: tr("Try again", "다시 시도"), text: tr("Nothing you entered is lost.", "입력한 내용은 없어지지 않습니다.") }]);
  }
  if (no !== renderNo) return;
  const active = elViewContainer.contains(document.activeElement) ? document.activeElement : null;
  const [key, from, to] = [focusKey(active), active?.selectionStart, active?.selectionEnd];
  elViewContainer.replaceChildren(view);
  const again = key ? view.querySelector(key) : null;
  again?.focus();
  if (again?.setSelectionRange && Number.isInteger(from)) again.setSelectionRange(from, to);
}

/** Open a step, optionally with folded sections opened. With load tags (a,b), those rows of the load list are shown and marked. */
async function goTab(tab, loadTags = "", folds = "") {
  if (tab !== state.activeTab && hasWrongField()) return;
  // Every other step shows results, and those are older than an unsaved change
  if (state.unsaved && tab !== "loads" && !(await saveNow())) return;
  state.activeTab = tab;
  if (folds) openFolds(folds);
  await renderActiveView();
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
  const known = (id) => state.tenants.find((org) => org.id === id)?.id;
  state.activeTenantId = known(state.activeTenantId) || state.tenants[0]?.id;
  if (state.activeTenantId) await openTenant(known(selectTenantId) || state.activeTenantId);
}

// --- Opening and saving ---

let saveQueue = Promise.resolve();
let pendingSaves = 0;
let askingForLogin = null;

/** Runs job after everything started before it, so that quick changes never overwrite each other. The last one shows the results. */
function inOrder(job) {
  pendingSaves += 1;
  setSyncState(true);
  const run = saveQueue.then(async () => {
    try {
      return await job();
    } finally {
      if (pendingSaves === 1) {
        if (isBusy()) redrawLater();
        else await renderActiveView();
      }
      pendingSaves -= 1;
      setSyncState(pendingSaves > 0);
    }
  });
  saveQueue = run.catch(() => {});
  return run;
}

let opening = 0;
/** Opens something else. The view cannot be used until that is shown, or an entry would end up in the wrong project. */
async function openInOrder(job) {
  opening += 1;
  elViewContainer.inert = true;
  try {
    await inOrder(job);
  } catch (err) {
    showToast(err.message);
  } finally {
    opening -= 1;
    elViewContainer.inert = opening > 0;
  }
}

function setDesign(design) {
  Object.assign(state, { design, activeProjectId: design?.project.id ?? null, unsaved: false, conflict: false, copyOf: null });
  if (design) rememberOpened(state.activeTenantId, design.project.id);
}

/** Everything is loaded before anything is taken over: if that fails, organization and project stay as they were. */
async function fetchProjects(selectId, tenantId) {
  const projects = await api.listProjects(tenantId);
  const id = [selectId, state.activeProjectId].find((x) => x && projects.some((p) => p.id === x)) || projects[0]?.id;
  const design = id ? await api.getDesign(id) : null;
  Object.assign(state, { projects, activeTenantId: tenantId });
  setDesign(design);
}

const refreshProjectList = (selectId = null) => openInOrder(() => fetchProjects(selectId, state.activeTenantId));
const loadProject = (projectId) => openInOrder(async () => setDesign(await api.getDesign(projectId)));

async function openTenant(tenantId) {
  await openInOrder(() => fetchProjects(null, tenantId));
  elTenantSelect.value = state.activeTenantId;
}

const handleReload = () => (state.activeProjectId ? loadProject(state.activeProjectId) : renderActiveView());

/**
 * change(project) edits a copy of the latest project.
 * What cannot be saved because the server does not answer is kept here and sent again later.
 */
function handleUpdateProject(change, { quiet = false } = {}) {
  const projectId = state.design.project.id;
  return inOrder(async () => {
    if (![state.design?.project.id, state.copyOf].includes(projectId)) {
      throw new Error(tr("Another project was opened meanwhile. The last change was not saved.", "그사이 다른 프로젝트가 열려 마지막 변경은 저장하지 않았습니다."));
    }
    const next = structuredClone(state.design.project);
    change(next);
    try {
      state.design = await api.saveProject(next);
      state.unsaved = false;
      state.conflict = false;
    } catch (err) {
      await handleSaveError(err, next, quiet);
    }
  }).catch((err) => showToast(err.message));
}

/** A change the server makes itself: import, ready-made circuit, moved part. Resolves to its answer; what goes wrong is thrown. */
function handleServerChange(request) {
  return inOrder(async () => {
    if (state.unsaved) throw new Error(tr("Your last change is not saved yet. Save it first.", "마지막 변경이 아직 저장되지 않았습니다. 먼저 저장하세요."));
    const answer = await request();
    state.design = answer.design ?? answer;
    return answer;
  });
}

async function handleSaveError(err, next, quiet) {
  const later = err.offline || err.status >= 500 || [401, 408, 429].includes(err.status);
  const deleted = err.status === 410;
  if (!later && !deleted && err.status !== 409) {
    // Refused by the server: this change is not taken over, earlier unsaved ones stay
    showToast(err.message.replace(/loads\.(\d+)\./g, (_, i) => `${next.loads[i]?.tag ?? ""} `));
    return;
  }
  state.design = { ...state.design, project: next };
  state.unsaved = true;
  if (later) {
    if (!quiet) showToast(tr(`Not saved: ${err.message} Your input is kept and saved as soon as it works again.`, `저장하지 못했습니다: ${err.message} 입력한 내용은 남아 있고, 다시 연결되면 저장합니다.`));
    return;
  }
  state.conflict = true;
  const how = await askConflict(deleted);
  if (how === "copy") {
    setDesign(await api.createProject(copyOf(next)));
    state.copyOf = next.id; // edits that are still waiting belong to the copy now
  } else if (how === "reload") await fetchProjects(next.id, state.activeTenantId);
}

/** A wrong value is never saved, so the user is taken to it instead of losing it without noticing. */
function hasWrongField() {
  const wrong = elViewContainer.querySelector("input:invalid");
  if (!wrong) return false;
  showToast(fieldProblem(wrong));
  showField(wrong);
  return true;
}

/** Saves what is typed or still unsaved. False if that did not work; the user has been told. */
async function saveNow() {
  if (hasWrongField()) return false;
  if (isTyping()) document.activeElement.blur(); // hands the typed value over
  await saveQueue;
  if (state.unsaved) await handleUpdateProject(() => {});
  return !state.unsaved;
}

/** Before something else is opened. True when everything is saved or the user gives the changes up. */
async function readyToLeave() {
  if (await saveNow()) return true;
  const project = state.design.project;
  return Boolean(await askConfirm(tr("Leave without saving?", "저장하지 않고 나갈까요?"), tr(`The last changes to ${project.name} could not be saved and will be lost.`, `${project.name}의 마지막 변경은 저장되지 않아 없어집니다.`), tr("Discard changes", "변경 버리기")));
}

function retryUnsaved() {
  if (state.unsaved && !state.conflict && !pendingSaves && !askingForLogin && !document.querySelector("dialog[open]")) handleUpdateProject(() => {}, { quiet: true });
}
setInterval(retryUnsaved, 10_000);
window.addEventListener("online", retryUnsaved);

window.addEventListener("beforeunload", (event) => {
  if (!state.unsaved && !pendingSaves) return;
  event.preventDefault();
  event.returnValue = true;
});

// --- Top bar and steps ---

for (const [id, lang] of [["btnLangEn", "en"], ["btnLangKo", "ko"]]) {
  document.getElementById(id).addEventListener("click", () => {
    setLang(lang);
    syncLanguage();
    renderActiveView();
  });
}

elTenantSelect.addEventListener("change", async () => {
  if (!(await readyToLeave())) {
    elTenantSelect.value = state.activeTenantId;
    return;
  }
  await openTenant(elTenantSelect.value);
  await refreshUserAdmin();
});

document.getElementById("btnNewProject").addEventListener("click", async () => {
  const org = state.tenants.find((x) => x.id === state.activeTenantId);
  if (!org || !(await readyToLeave())) return;
  const created = await askNewProject({
    powerSystems: POWER_SYSTEMS,
    powerSystem: org.default_standard === "UL 508A" ? "3P_480V_60Hz" : "3P_380V_60Hz",
    onCreate: ({ power_system, ...names }) =>
      api.createProject({
        ...names,
        tenant_id: org.id,
        settings: { standard_profile: org.default_standard, power_system, preferred_vendor: org.default_vendor, plc_vendor: org.default_plc },
      }),
  });
  if (!created) return;
  state.activeTab = "loads";
  await refreshProjectList(created.project.id);
});

document.getElementById("btnOpenProject").addEventListener("click", async () => {
  if (!(await readyToLeave())) return;
  try {
    state.projects = await api.listProjects(state.activeTenantId);
  } catch (err) {
    showToast(err.message);
    return;
  }
  const org = state.tenants.length > 1 ? state.tenants.find((x) => x.id === state.activeTenantId)?.name : "";
  const id = await chooseProject({ projects: state.projects, activeId: state.design?.project.id, organization: org, canEdit: canEditProject() });
  if (id) await loadProject(id);
});

elProjectFile.addEventListener("change", async () => {
  const [file] = elProjectFile.files;
  if (!file) return;
  try {
    if (!(await readyToLeave())) return;
    let number = "";
    try {
      number = JSON.parse(await file.text()).project.id;
    } catch {
      // not a project file: the server says so
    }
    state.projects = await api.listProjects(state.activeTenantId);
    const existing = state.projects.find((p) => p.id === number);
    const mode = existing ? await askFileMode(existing) : "new";
    if (!mode) return;
    const { design, warnings } = await api.openProjectFile(file, state.activeTenantId, mode);
    state.activeTab = "loads";
    await refreshProjectList(design.project.id);
    showToast(tr(`Opened: ${design.project.name}`, `불러왔습니다: ${design.project.name}`));
    showNotice(tr("Please check", "확인하세요"), warnings);
  } catch (err) {
    showToast(err.message);
  } finally {
    elProjectFile.value = ""; // so that the same file can be chosen again
  }
});

async function saveByUser() {
  if (!state.design || !canEditProject()) return;
  if (await saveNow()) showToast(tr(`Saved: ${state.design.project.name}`, `저장했습니다: ${state.design.project.name}`));
}
btnSaveProject.addEventListener("click", saveByUser);
document.addEventListener("keydown", (event) => {
  if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== "s") return;
  event.preventDefault(); // the browser would save the web page
  if (!document.querySelector("dialog[open], .modal-backdrop:not([hidden])")) saveByUser();
});

document.getElementById("btnSaveAs").addEventListener("click", async () => {
  if (!(await saveNow())) return;
  const copy = await askSaveAs(state.design.project, (names) => api.createProject({ ...state.design.project, ...names }));
  if (!copy) return;
  await refreshProjectList(copy.project.id);
  showToast(tr(`Saved as ${copy.project.name}. You are working in the copy now.`, `${copy.project.name}(으)로 저장했습니다. 지금부터 이 프로젝트에서 작업합니다.`));
});

document.getElementById("btnDeleteProject").addEventListener("click", async () => {
  const project = state.design?.project;
  if (!project) return;
  const ok = await askConfirm(tr("Delete this project?", "이 프로젝트를 삭제할까요?"), `${project.name} (${project.id})`, tr("Delete", "삭제"));
  if (!ok) return;
  try {
    await saveQueue;
    await api.deleteProject(project.id);
    state.activeProjectId = null;
    state.unsaved = false;
    await refreshProjectList();
    showToast(tr(`Deleted: ${project.name}`, `삭제했습니다: ${project.name}`));
  } catch (err) {
    showToast(err.message);
  }
});

function closeMenus() {
  document.querySelectorAll(".dropdown-menu").forEach((m) => (m.hidden = true));
  document.querySelectorAll("[data-menu]").forEach((b) => b.setAttribute("aria-expanded", "false"));
}

const elShell = document.querySelector(".app-shell");
let lastPressed = null;
document.addEventListener("click", (event) => (lastPressed = event.target.closest?.("button, a")), true);
let modalOpener = null;

/** The page behind a dialog cannot be reached, neither by mouse nor by keyboard. */
function openModal(modal) {
  modalOpener = lastPressed?.closest(".menu-wrap")?.querySelector("[data-menu]") ?? lastPressed; // a menu item is hidden again by now
  modal.hidden = false;
  elShell.inert = true;
  modal.querySelector("input:not([hidden]), textarea, select, button")?.focus();
}

function closeModal(modal) {
  modal.hidden = true;
  elShell.inert = false;
  modalOpener?.focus();
}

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
    if (!link.dataset.export) startDownload(() => link.getAttribute("href"));
    else if (state.design) startDownload(() => api.exportUrl(state.design.project.id, link.dataset.export));
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
  closeMenus();
  const modal = [...document.querySelectorAll(".modal-backdrop:not([hidden])")].pop();
  if (modal) closeModal(modal);
});

async function startDownload(urlOf) {
  if (!(await saveNow())) return; // the server would answer with the version before the change
  setSyncState(true);
  try {
    const name = await download(urlOf());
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
let specRun = 0; // the answer to a run whose dialog has been closed is ignored

function openSpecDialog(intoProject = null) {
  specRun += 1;
  btnRunCopilot.disabled = false;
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
  openModal(copilotModal);
  inpPrompt.focus();
}

document.getElementById("btnOpenCopilot").addEventListener("click", async () => (await readyToLeave()) && openSpecDialog());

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
  const run = ++specRun;
  const dropped = () => run !== specRun || copilotModal.hidden;
  btnRunCopilot.disabled = true;
  elCopilotError.hidden = true;
  try {
    const parsed = file
      ? await api.parsePdfCopilot(file, name, state.activeTenantId, draftInto?.id)
      : await api.parseCopilot({ prompt, tenant_id: state.activeTenantId, project_name: name || null, project_id: draftInto?.id ?? null });
    if (dropped()) return;
    const draft = parsed.suggested_project;
    const saved = draftInto ? await api.saveProject({ ...draftInto, settings: draft.settings, loads: draft.loads }) : await api.createProject(draft);
    closeModal(copilotModal);
    state.activeTab = "loads";
    await refreshProjectList(saved.project.id);
    showNotice(tr("Draft made. Check every item against the specification.", "초안을 만들었습니다. 모든 항목을 사양서와 대조하세요."), parsed.extracted_notes);
  } catch (err) {
    if (!dropped()) fail(err.message);
  } finally {
    if (run === specRun) btnRunCopilot.disabled = false;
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
  openModal(llmModal);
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
    closeModal(llmModal);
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
  openModal(updateModal);
}

for (const id of ["btnOpenUpdate", "btnBannerOpenUpdate"]) {
  document.getElementById(id).addEventListener("click", () => openUpdateModal().catch((err) => showToast(err.message)));
}

function readUpdateForm() {
  return {
    github_repo: inpUpdRepo.value.trim() || "MinaryHub/panelcraft-ai",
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
    openModal(authModal);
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
  if (!(await readyToLeave())) return;
  state.unsaved = false;
  setAuthToken("");
  closeModal(authModal);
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
    openModal(mcpModal);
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
  if (!(await saveNow())) return;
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
function requireLogin(message = "") {
  askingForLogin ??= showLoginGate(message).then(async () => {
    askingForLogin = null;
    const before = state.me?.id;
    await refreshAuthStatus().catch(() => {}); // startWorkspace reports it
    if (!before || state.me?.id !== before) setDesign(null); // nothing of another account stays on the screen
    else if (state.unsaved && !(await saveNow())) {
      await renderActiveView(); // the unsaved change stays, also when it cannot be saved now
      return;
    }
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
