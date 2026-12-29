/** PanelCraft AI: start, sign-in, navigation and the frame around the views. */

import { api, getServer, isMobileApp, setToken } from "./api.js";
import { openAccount, renderServerSetup, renderSignIn } from "./dialogs/account.js";
import { openShortcuts } from "./dialogs/help.js";
import { openNewProject } from "./dialogs/newProject.js";
import { openNewOrganization, openOrganization } from "./dialogs/organization.js";
import { askDeleteProject, backUpProject, duplicateProject, openProjects } from "./dialogs/projects.js";
import { openAbout, openAiEngine, openMcp } from "./dialogs/settings.js";
import { html, mount, on, onEdit, options, toast, webUrl } from "./dom.js";
import { getLang, setLang, tr, wireSize, won } from "./i18n.js";
import { read, write } from "./storage.js";
import { EXPORTS, PLCS, VENDORS } from "./ui.js";
import { renderLayout } from "./views/layout.js";
import { renderLoads } from "./views/loads.js";
import { renderPlc } from "./views/plc.js";
import { renderRevisions } from "./views/revisions.js";
import { renderSchematic } from "./views/schematic.js";
import { renderSizing } from "./views/sizing.js";
import { renderVerify } from "./views/verify.js";
import {
  can, canStep, editProject, exportFile, invalidate, isPlatformAdmin, onChange, openProject, openTenant, refresh, saved, state, step, tenant,
} from "./workspace.js";

const TABS = {
  loads: { render: renderLoads, name: () => tr("Specification", "사양·부하") },
  sizing: { render: renderSizing, name: () => tr("Sizing and BOM", "계산·부품표") },
  plc: { render: renderPlc, name: () => tr("PLC and I/O", "PLC·I/O") },
  schematic: { render: renderSchematic, name: () => tr("Schematics", "회로도") },
  layout: { render: renderLayout, name: () => tr("Panel layout", "중판 배치") },
  verify: { render: renderVerify, name: () => tr("Design checks", "설계 검증") },
  revisions: { render: renderRevisions, name: () => tr("Revisions", "리비전") },
};
const LAST_PROJECT = "panelcraft_project";
const WELCOMED = "panelcraft_welcomed";
const THEME = "panelcraft_theme";
const page = document.getElementById("app");
let tab = "loads";
let update = null;
let found = ""; // data-key of the field that a finding points to

// --- Address: #<project>/<tab> ---

function readAddress() {
  const [project = "", name = ""] = location.hash.slice(1).split("/");
  let id = "";
  try {
    id = decodeURIComponent(project);
  } catch {
    // A damaged link opens the latest project.
  }
  return { project: id, tab: Object.hasOwn(TABS, name) ? name : "loads" };
}

function writeAddress() {
  const id = state.design?.project.id || "";
  if (id) write(LAST_PROJECT, id);
  const address = `#${encodeURIComponent(id)}/${tab}`;
  if (location.hash !== address) history.replaceState(null, "", address);
}

/** Show a step, and in it the field with this data-key. */
function openTab(name, field = "") {
  if (tab !== name) showTab(name);
  found = field;
  const el = markFound();
  if (!el) return;
  const fold = el.closest("details[data-fold]");
  if (fold) fold.open = true;
  el.scrollIntoView({ block: "center" });
  el.focus({ preventScroll: true });
  setTimeout(() => {
    if (found !== field) return;
    found = "";
    markFound();
  }, 2500);
}

/** Also after rendering again, for example when data for the view arrives. */
function markFound() {
  document.querySelectorAll(".found").forEach((el) => el.classList.remove("found"));
  const el = found && document.querySelector(`#view [data-key="${CSS.escape(found)}"]`);
  if (el) (el.closest("tr, .field") || el).classList.add("found");
  return el;
}

function showTab(name) {
  invalidate();
  tab = name;
  history.pushState(null, "", `#${encodeURIComponent(state.design?.project.id || "")}/${tab}`);
  refresh();
  document.getElementById("main").scrollTo(0, 0);
}

window.addEventListener("popstate", async () => {
  if (!state.me || !document.getElementById("view")) return;
  const address = readAddress();
  tab = address.tab;
  if (address.project && address.project !== state.design?.project.id && state.projects.some((p) => p.id === address.project)) {
    await openProject(address.project).catch((err) => toast(err.message, { type: "error" }));
  } else refresh();
});

// --- Frame ---

const menu = (id, label, items, title) => html`
  <details class="menu" id="${id}">
    <summary class="btn btn-secondary btn-sm" ${title && html`aria-label="${title}"`}>${label}</summary>
    <div class="menu-list">${items.map((item) => item || html`<hr />`)}</div>
  </details>`;
const command = (name, label, danger) => html`<button type="button" class="${danger && "danger"}" data-command="${name}">${label}</button>`;

function topbar() {
  const { me, tenants, projects, design } = state;
  return html`
    <div class="topbar-left">
      <div class="brand"><img class="brand-icon" src="/icons/icon.svg" alt="" width="32" height="32" /><h1 class="brand-title">PanelCraft AI</h1></div>
      <label class="selector"><span>${tr("Organization", "조직")}</span>
        ${tenants.length > 1
          ? html`<select id="tenantSelect">${options(tenants.map((t) => [t.id, t.name]), state.tenantId)}</select>`
          : html`<strong>${tenant()?.name}</strong>`}</label>
      <label class="selector"><span>${tr("Project", "프로젝트")}</span>
        <select id="projectSelect" ${!projects.length && "disabled"}>${options(projects.map((p) => [p.id, p.name]), design?.project.id)}</select></label>
      <span class="project-buttons">
        ${can("edit_project") && html`<button type="button" class="btn btn-primary btn-sm" data-command="new-project">+ ${tr("New project", "새 프로젝트")}</button>`}
        <button type="button" class="btn btn-secondary btn-sm" data-command="projects">${tr("Open", "열기")}</button>
        ${design && can("edit_project") && html`<button type="button" class="btn btn-secondary btn-sm" data-command="save" title="Ctrl+S">${tr("Save", "저장")}</button>`}
      </span>
    </div>
    <div class="topbar-right">
      <div class="lang-switch" role="group" aria-label="Language">
        <button type="button" data-lang="en" aria-pressed="${getLang() === "en"}">EN</button>
        <button type="button" data-lang="ko" aria-pressed="${getLang() === "ko"}">KO</button>
      </div>
      ${menu("settingsMenu", tr("Settings", "설정"), [
        can("manage_org") && command("organization", tr("Organization and members", "조직 및 구성원")),
        isPlatformAdmin() && command("new-organization", tr("New organization", "새 조직")),
        can("manage_settings") && command("ai-engine", tr("AI engine", "AI 엔진")),
        command("mcp", tr("MCP server", "MCP 서버")),
        html`<hr /><div class="menu-row"><span>${tr("Colours", "화면 색상")}</span>${themeSwitch()}</div><hr />`,
        command("shortcuts", tr("Keyboard shortcuts", "단축키")),
        command("about", tr("Version and support", "버전 및 지원")),
      ].filter(Boolean))}
      <button type="button" class="btn btn-secondary btn-sm" data-command="account">${me.user ? me.user.full_name : tr("Local workspace", "로컬 작업공간")}</button>
    </div>`;
}

function themeSwitch() {
  const chosen = read(THEME);
  const button = (value, label) => html`<button type="button" data-theme-choice="${value}" data-key="theme-${value}" aria-pressed="${chosen === value}">${label}</button>`;
  return html`<span class="lang-switch" role="group">
    ${button("", tr("System", "시스템"))}${button("light", tr("Light", "밝게"))}${button("dark", tr("Dark", "어둡게"))}</span>`;
}

function sidebar() {
  const rules = state.design?.rule_checks || [];
  const errors = rules.filter((r) => r.severity === "ERROR").length;
  const warnings = rules.filter((r) => r.severity === "WARNING").length;
  const badges = {
    verify: errors ? html`<span class="nav-badge err">${errors}</span>` : warnings ? html`<span class="nav-badge warn">${warnings}</span>` : html`<span class="nav-badge ok">OK</span>`,
  };
  return html`${Object.entries(TABS).map(([name, t], i) => html`
    <a class="nav-item" href="#${encodeURIComponent(state.design?.project.id || "")}/${name}" data-tab="${name}" data-key="nav-${name}" ${tab === name && html`aria-current="page"`}>
      <span class="nav-step">${i + 1}</span><span class="nav-label">${t.name()}</span>${badges[name]}
    </a>`)}`;
}

function projectHeader({ project }) {
  const { settings } = project;
  return html`
    <div class="project-title">
      <h2>${project.name}</h2>
      <p class="muted">${project.client && `${project.client} · `}<span class="mono">${project.id}</span> · <span id="saveState" role="status">${savingText()}</span></p>
    </div>
    <div class="actions">
      <fieldset class="actions" ${!can("edit_project") && "disabled"}>
        <label class="selector"><span>${tr("Vendor", "전장 제조사")}</span><select data-quick="preferred_vendor" data-key="quick-vendor">${options(VENDORS, settings.preferred_vendor)}</select></label>
        <label class="selector"><span>PLC</span><select data-quick="plc_vendor" data-key="quick-plc">${options(PLCS, settings.plc_vendor)}</select></label>
      </fieldset>
      ${can("edit_project") && html`<span class="btn-group">
        <button type="button" class="btn btn-secondary btn-sm btn-symbol" data-command="undo" data-key="undo" title="${tr("Undo", "실행 취소")} (Ctrl+Z)" aria-label="${tr("Undo", "실행 취소")}" ${!canStep("undo") && "disabled"}>↶</button>
        <button type="button" class="btn btn-secondary btn-sm btn-symbol" data-command="redo" data-key="redo" title="${tr("Redo", "다시 실행")} (Ctrl+Shift+Z)" aria-label="${tr("Redo", "다시 실행")}" ${!canStep("redo") && "disabled"}>↷</button></span>`}
      ${menu("exportMenu", tr("Export", "내보내기"), EXPORTS().map((e) => e && html`<button type="button" data-export="${e[0]}">${e[1]}</button>`))}
      ${menu("projectMenu", "⋯", [
        can("edit_project") && command("duplicate", tr("Duplicate project", "프로젝트 복제")),
        command("backup", tr("Save as a file", "파일로 저장")),
        can("edit_project") && command("delete", tr("Delete project", "프로젝트 삭제"), true),
      ].filter(Boolean), tr("Project menu", "프로젝트 메뉴"))}
    </div>`;
}

const savingText = () => (state.offline ? tr("Not saved, waiting for the server…", "저장 안 됨, 서버 연결 대기 중…") : state.saving ? tr("Saving…", "저장 중…") : can("edit_project") ? tr("All changes saved", "저장됨") : tr("Read only", "읽기 전용"));

function summary({ power_summary: s, bom, bom_total_krw: total, plc_modules: modules, plc_channels: channels }) {
  const tile = (label, value, sub, level) => html`
    <div class="metric ${level && `metric-${level}`}"><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-sub" title="${sub}">${sub}</div></div>`;
  const warm = s.thermal_analysis && !s.thermal_analysis.cooling_sufficient;
  return html`
    ${tile(tr("Main breaker", "주 차단기"), `${s.main_breaker_rating_a} A`, `${tr("Demand", "수용")} ${s.total_demand_current_a} A · ${wireSize(s.main_wire_sq, s.main_wire_parallel)}`)}
    ${tile(tr("24 V supply", "DC 24V 전원"), `${s.smps_capacity_a} A`, `${tr("Load", "부하")} ${s.total_dc24v_current_a} A`)}
    ${tile("PLC I/O", channels.length, tr(`${modules.length} modules`, `모듈 ${modules.length}개`))}
    ${tile(tr("Enclosure", "외함"), `${s.total_heat_loss_w} W`, s.enclosure_size_mm.split(" (")[0], warm && "err")}
    ${tile(tr("Material", "자재비"), won(total), tr(`${bom.length} items`, `${bom.length}품목`), s.unresolved_parts.length && "err")}`;
}

const emptyState = () => html`
  <section class="panel empty-state">
    <h2>${tr("No projects yet", "프로젝트가 없습니다")}</h2>
    <p>${tr("Create a project from a specification or start with an empty one.", "사양서로 프로젝트를 만들거나 빈 프로젝트로 시작하세요.")}</p>
    ${can("edit_project") && html`<button type="button" class="btn btn-primary" data-command="new-project">+ ${tr("New project", "새 프로젝트")}</button>`}
  </section>`;

const welcome = () => html`
  <section class="panel welcome">
    <div>
      <h2 class="panel-title">${tr("How PanelCraft AI works", "PanelCraft AI 사용 순서")}</h2>
      <ol>
        <li>${tr("Describe the machine or import a load list. Values that were not stated are marked.", "설비 사양을 적거나 부하 목록을 가져옵니다. 원문에 없던 값은 표시됩니다.")}</li>
        <li>${tr("Correct the loads. Sizing, parts, PLC, schematics and layout follow immediately.", "부하를 고치면 용량, 부품표, PLC, 회로도, 배치가 바로 바뀝니다.")}</li>
        <li>${tr("Solve the findings of the design checks, create a revision and export the documents.", "설계 검증 결과를 해결하고 리비전을 만든 뒤 산출물을 내보냅니다.")}</li>
      </ol>
    </div>
    <div class="actions">
      <button type="button" class="btn btn-primary btn-sm" data-command="start-with-specification">${tr("Start with a specification", "사양서로 시작")}</button>
      <button type="button" class="btn btn-secondary btn-sm" data-command="hide-welcome">${tr("Hide", "닫기")}</button>
    </div>
  </section>`;

function nextStep() {
  const names = Object.keys(TABS);
  const next = names[names.indexOf(tab) + 1];
  return next ? html`<button type="button" class="btn btn-secondary" data-tab="${next}">${tr("Next", "다음")}: ${TABS[next].name()} →</button>` : "";
}

function showFrame() {
  page.innerHTML = html`
    <a class="skip-link" href="#main">${tr("Skip to content", "본문으로 건너뛰기")}</a>
    <header id="topbar"></header>
    <div class="workspace">
      <nav id="sidebar" aria-label="${tr("Design steps", "설계 단계")}"></nav>
      <main id="main" tabindex="-1">
        <div id="updateNotice"></div>
        <div id="projectHeader"></div>
        <div id="summary"></div>
        <div id="welcome"></div>
        <div id="view"></div>
        <div id="nextStep"></div>
      </main>
    </div>`.text;
}

function render() {
  if (!document.getElementById("view")) showFrame();
  const { design } = state;
  document.title = design ? `${design.project.name} – PanelCraft AI` : "PanelCraft AI";
  mount(document.getElementById("topbar"), topbar(), "topbar");
  mount(document.getElementById("sidebar"), design ? sidebar() : "", "sidebar");
  mount(document.getElementById("updateNotice"), update ? html`
    <p class="notice">${tr(`Version ${update.latest_version} is available.`, `새 버전 ${update.latest_version}이(가) 있습니다.`)}
      <a href="${webUrl(update.release_url)}" target="_blank" rel="noopener noreferrer">${tr("Release notes and download", "변경 내용 및 내려받기")}</a></p>` : "");
  mount(document.getElementById("projectHeader"), design ? projectHeader(design) : "", "project-header");
  mount(document.getElementById("summary"), design ? summary(design) : "", "summary-strip");
  mount(document.getElementById("welcome"), can("edit_project") && !read(WELCOMED) ? welcome() : "");
  mount(document.getElementById("nextStep"), design ? nextStep() : "", "next-step");
  const view = document.getElementById("view");
  if (design) {
    TABS[tab].render(view, design);
    markFound();
    writeAddress();
  } else mount(view, emptyState());
}

onChange(render, () => {
  const el = document.getElementById("saveState");
  if (el) el.textContent = savingText();
});

// --- Commands ---

const report = (task) => task.catch((err) => toast(err.message, { type: "error" }));

const COMMANDS = {
  "new-project": openNewProject,
  organization: openOrganization,
  "new-organization": () => openNewOrganization(async (id) => {
    state.tenants = await api.tenants();
    await openTenant(id);
  }),
  "ai-engine": openAiEngine,
  mcp: openMcp,
  about: openAbout,
  account: () => openAccount(() => start()),
  projects: openProjects,
  duplicate: () => report(duplicateProject(state.design.project)),
  backup: () => report(backUpProject(state.design.project)),
  delete: () => report(askDeleteProject(state.design.project)),
  save: () => saveNow(),
  undo: () => stepBy("undo"),
  redo: () => stepBy("redo"),
  shortcuts: openShortcuts,
  "hide-welcome": () => hideWelcome(),
  "start-with-specification": () => {
    hideWelcome();
    openNewProject();
  },
};

function hideWelcome() {
  write(WELCOMED, "1");
  refresh();
}

/** Every change is saved at once. This finishes the field in use and says so. */
async function saveNow() {
  if (!state.design || !can("edit_project")) return;
  const field = document.activeElement;
  const wrong = [...document.querySelectorAll("#view input")].find((el) => el.value !== el.defaultValue && !el.checkValidity());
  if (wrong) {
    toast(tr("Not saved: please correct the marked value.", "저장하지 않았습니다. 표시된 값을 바르게 고치세요."), { type: "error" });
    wrong.reportValidity();
    return;
  }
  if (field?.matches("#view input, #view textarea")) field.blur();
  if (state.offline) {
    toast(tr("Not saved yet: the server cannot be reached. The change is saved as soon as the connection is back.",
      "아직 저장하지 못했습니다. 서버에 연결되면 바로 저장합니다."), { type: "error" });
    return;
  }
  if (await saved()) {
    toast(tr("The project is saved.", "프로젝트를 저장했습니다."), {
      type: "success", action: { label: tr("Save as a file", "파일로 저장"), run: () => COMMANDS.backup() },
    });
  }
}

async function stepBy(direction) {
  if (await step(direction)) toast(direction === "undo" ? tr("Change undone.", "실행을 취소했습니다.") : tr("Change repeated.", "다시 실행했습니다."));
}

// The listeners are on the document because the frame is rendered again and again.
on(document.body, "click", "[data-command]", (el) => COMMANDS[el.dataset.command]());
on(document.body, "click", "[data-export]", (el) => exportFile(el.dataset.export, JSON.parse(el.dataset.params || "{}")));
on(document.body, "click", "[data-tab]", (el, evt) => {
  if (evt.ctrlKey || evt.metaKey || evt.shiftKey) return; // open in a new window
  evt.preventDefault();
  openTab(el.dataset.tab, el.dataset.find);
});
on(document.body, "click", "[data-theme-choice]", (el) => {
  write(THEME, el.dataset.themeChoice);
  window.dispatchEvent(new CustomEvent("theme-chosen", { detail: el.dataset.themeChoice }));
  render();
  document.getElementById("settingsMenu").open = true;
});
on(document.body, "click", "[data-lang]", (el) => {
  setLang(el.dataset.lang);
  page.replaceChildren();
  render();
});
on(document.body, "click", ".skip-link", (_el, evt) => {
  evt.preventDefault(); // the address holds the project, so the link cannot use it
  document.getElementById("main").focus();
});
on(document.body, "change", "#tenantSelect", (el) => report(openTenant(el.value)));
on(document.body, "change", "#projectSelect", (el) => report(openProject(el.value)));
onEdit(document.body, "[data-quick]", (el) => editProject((p) => (p.settings[el.dataset.quick] = el.value)));

document.addEventListener("click", (evt) => {
  if (evt.target.closest("[data-theme-choice]")) return; // the menu stays open to compare the colours
  for (const el of document.querySelectorAll(".menu[open]")) {
    if (!el.contains(evt.target) || evt.target.closest(".menu-list")) el.open = false;
  }
});
document.addEventListener("keydown", (evt) => {
  const open = evt.key === "Escape" && document.querySelector(".menu[open]");
  if (open) {
    open.open = false;
    open.querySelector("summary").focus();
  }
});

// --- Keyboard ---

const isTyping = (el) => el.matches("textarea, input:not([type=checkbox], [type=radio], [type=file])");

/** Enter leaves a table cell for the same column of the next row, like in a spreadsheet. */
function nextRow(el, evt) {
  const cell = el.closest("td");
  let row = cell.parentElement;
  do row = evt.shiftKey ? row.previousElementSibling : row.nextElementSibling;
  while (row && !row.cells[cell.cellIndex]?.querySelector("input:enabled"));
  if (!row) return;
  evt.preventDefault();
  const field = row.cells[cell.cellIndex].querySelector("input");
  field.focus();
  field.select();
}

document.addEventListener("keydown", (evt) => {
  if (evt.defaultPrevented || !document.getElementById("view") || document.querySelector("dialog[open]")) return;
  const el = evt.target;
  const key = evt.key.toLowerCase();
  const digit = evt.altKey && !evt.ctrlKey && !evt.metaKey && /^Digit([1-7])$/.exec(evt.code);
  if (digit && state.design) {
    evt.preventDefault();
    openTab(Object.keys(TABS)[digit[1] - 1]);
  } else if ((evt.ctrlKey || evt.metaKey) && !evt.altKey && (key === "z" || key === "y")) {
    // In a field with unsaved text the browser takes back the typing.
    if (isTyping(el) && (el.value !== el.defaultValue || !el.closest(".data-table, .settings-grid"))) return;
    evt.preventDefault();
    stepBy(key === "y" || evt.shiftKey ? "redo" : "undo");
  } else if ((evt.ctrlKey || evt.metaKey) && !evt.altKey && !evt.shiftKey && key === "s") {
    evt.preventDefault(); // otherwise the browser offers to save the page
    saveNow();
  } else if (evt.key === "?" && !isTyping(el)) {
    openShortcuts();
  } else if (evt.key === "Enter" && el.matches(".data-table input.input-inline")) {
    nextRow(el, evt);
  }
});

// --- Files that are dropped on the page ---

const dropTarget = (evt) => evt.target.closest?.("dialog, .panel")?.querySelector("input[type=file]:enabled");

document.addEventListener("dragover", (evt) => {
  if (!evt.dataTransfer?.types.includes("Files")) return;
  evt.preventDefault(); // otherwise the browser leaves the page and shows the file
  evt.dataTransfer.dropEffect = dropTarget(evt) ? "copy" : "none";
});
document.addEventListener("drop", (evt) => {
  if (!evt.dataTransfer?.files.length) return;
  evt.preventDefault();
  const input = dropTarget(evt);
  if (!input) return;
  const accepted = input.accept.split(",").filter((type) => type.startsWith("."));
  const files = [...evt.dataTransfer.files];
  if (accepted.length && !files.every((file) => accepted.some((type) => file.name.toLowerCase().endsWith(type)))) {
    toast(tr(`Only these files can be used here: ${accepted.join(", ")}`, `여기에는 다음 파일만 넣을 수 있습니다: ${accepted.join(", ")}`), { type: "error" });
    return;
  }
  const chosen = new DataTransfer();
  for (const file of input.multiple ? files : files.slice(0, 1)) chosen.items.add(file);
  input.files = chosen.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
});

// --- Errors nobody expected ---

function reportUnexpected(err) {
  if (!err) return; // for example an image that could not be loaded
  toast(tr("Something went wrong. Saved data is safe. Please reload the page if this happens again.",
    "예기치 않은 오류가 발생했습니다. 저장된 데이터는 안전합니다. 반복되면 페이지를 새로 고치세요."), { type: "error" });
}
window.addEventListener("error", (evt) => reportUnexpected(evt.error));
window.addEventListener("unhandledrejection", (evt) => reportUnexpected(evt.reason));
window.addEventListener("beforeunload", (evt) => state.saving && evt.preventDefault());

// --- Start ---

async function start(message = "") {
  if (isMobileApp && !getServer()) {
    renderServerSetup(page, () => start());
    return;
  }
  try {
    state.me = await api.me();
  } catch (err) {
    if (isMobileApp) renderServerSetup(page, () => start(), err.message);
    else showStartError(err);
    return;
  }
  document.querySelectorAll("dialog[open]").forEach((d) => d.close());
  if (!state.me.authenticated && !state.me.local_workspace) {
    setToken("");
    renderSignIn(page, {
      signupAllowed: state.me.signup_allowed,
      message,
      onDone: () => start(),
      onLanguage: () => {
        setLang(getLang() === "ko" ? "en" : "ko");
        start(message);
      },
    });
    return;
  }
  try {
    [state.version, state.tenants] = await Promise.all([api.version(), api.tenants()]);
    const address = readAddress();
    tab = address.tab;
    // A link, or the last visit, can point to a project of another organization that the user may see.
    const wanted = address.project || read(LAST_PROJECT);
    const all = wanted && state.tenants.length > 1 ? await api.projects() : [];
    const home = all.find((p) => p.id === wanted)?.tenant_id || state.me.user?.tenant_id || state.tenants[0]?.id;
    page.replaceChildren();
    invalidate();
    await openTenant(home, wanted);
  } catch (err) {
    showStartError(err);
    return;
  }
  if (state.version.update_config.auto_check_on_startup && isPlatformAdmin()) {
    api.checkUpdates().then((result) => {
      if (!result.update_available) return;
      update = result;
      refresh();
    }).catch(() => {}); // Offline use is normal.
  }
}

function showStartError(err) {
  mount(page, html`
    <main class="sign-in"><div class="sign-in-card stack">
      <h1>${tr("PanelCraft AI could not be started", "PanelCraft AI를 시작하지 못했습니다")}</h1>
      <p>${err.message}</p>
      <button type="button" class="btn btn-primary" id="retry">${tr("Try again", "다시 시도")}</button>
    </div></main>`, "page").querySelector("#retry").addEventListener("click", () => start());
}

window.addEventListener("session-ended", () => {
  if (!document.getElementById("view")) return;
  start(state.saving
    ? tr("Your session has ended and the last change was not saved. Please sign in again and repeat it.", "세션이 끝나 마지막 변경을 저장하지 못했습니다. 다시 로그인한 뒤 변경을 반복하세요.")
    : tr("Your session has ended. Please sign in again.", "세션이 끝났습니다. 다시 로그인하세요."));
});

if ("serviceWorker" in navigator && !isMobileApp) navigator.serviceWorker.register("/sw.js").catch(() => {});

start();
