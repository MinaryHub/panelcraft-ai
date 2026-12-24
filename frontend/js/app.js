/** PanelCraft AI: start, sign-in, navigation and the frame around the views. */

import { api, getServer, isMobileApp, setToken } from "./api.js";
import { openAccount, renderServerSetup, renderSignIn } from "./dialogs/account.js";
import { openNewProject } from "./dialogs/newProject.js";
import { openNewOrganization, openOrganization } from "./dialogs/organization.js";
import { openAbout, openAiEngine, openMcp } from "./dialogs/settings.js";
import { confirmDialog, html, mount, on, onEdit, options, toast, webUrl } from "./dom.js";
import { getLang, setLang, tr, wireSize, won } from "./i18n.js";
import { PLCS, VENDORS } from "./ui.js";
import { renderLayout } from "./views/layout.js";
import { renderLoads } from "./views/loads.js";
import { renderPlc } from "./views/plc.js";
import { renderRevisions } from "./views/revisions.js";
import { renderSchematic } from "./views/schematic.js";
import { renderSizing } from "./views/sizing.js";
import { renderVerify } from "./views/verify.js";
import {
  can, createProject, deleteProject, editProject, exportFile, invalidate, isPlatformAdmin, newProjectId, onChange, openProject, openTenant, refresh, state, tenant,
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
const EXPORTS = () => [
  ["package_zip", tr("Complete package (.zip)", "전체 산출물 (.zip)")],
  ["dossier_html", tr("Engineering report, printable", "설계 계산서 (인쇄용)")],
  ["schedules_xlsx", tr("All lists (.xlsx)", "전체 목록 (.xlsx)")],
  null,
  ["dxf", tr("Schematics (.dxf)", "회로도 (.dxf)")],
  ["layout_dxf", tr("Mounting plate 1:1 (.dxf)", "중판 배치 1:1 (.dxf)")],
  ["eplan_aml", "AutomationML (.aml)"],
  ["eplan_parts_csv", tr("EPLAN parts list (.csv)", "EPLAN 부품 목록 (.csv)")],
  ["eplan_ema", tr("EPLAN placeholder XML (.ema)", "EPLAN 플레이스홀더 XML (.ema)")],
  null,
  ["plc_st", tr("PLC program (.st)", "PLC 프로그램 (.st)")],
  ["plcopen_xml", "PLCopen XML (.xml)"],
  null,
  ["bom_csv", tr("Bill of materials (.csv)", "부품표 (.csv)")],
  ["io_csv", tr("I/O list (.csv)", "I/O 목록 (.csv)")],
  ["terminals_csv", tr("Terminals (.csv)", "단자대 (.csv)")],
  ["wire_labels_csv", tr("Wire and device labels (.csv)", "선번·기기 라벨 (.csv)")],
  ["fat_md", tr("FAT / SAT checklist (.md)", "FAT / SAT 체크시트 (.md)")],
];

const page = document.getElementById("app");
let tab = "loads";
let update = null;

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
  const address = `#${encodeURIComponent(state.design?.project.id || "")}/${tab}`;
  if (location.hash !== address) history.replaceState(null, "", address);
}

function openTab(name) {
  if (tab === name) return;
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
      <div class="brand"><img class="brand-icon" src="/icons/icon-64.png" alt="" width="32" height="32" /><h1 class="brand-title">PanelCraft AI</h1></div>
      <label class="selector"><span>${tr("Organization", "조직")}</span>
        ${tenants.length > 1
          ? html`<select id="tenantSelect">${options(tenants.map((t) => [t.id, t.name]), state.tenantId)}</select>`
          : html`<strong>${tenant()?.name}</strong>`}</label>
      <label class="selector"><span>${tr("Project", "프로젝트")}</span>
        <select id="projectSelect" ${!projects.length && "disabled"}>${options(projects.map((p) => [p.id, p.name]), design?.project.id)}</select></label>
      ${can("edit_project") && html`<button type="button" class="btn btn-primary btn-sm" data-command="new-project">+ ${tr("New project", "새 프로젝트")}</button>`}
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
        command("about", tr("Version and support", "버전 및 지원")),
      ].filter(Boolean))}
      <button type="button" class="btn btn-secondary btn-sm" data-command="account">${me.user ? me.user.full_name : tr("Local workspace", "로컬 작업공간")}</button>
    </div>`;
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
      ${menu("exportMenu", tr("Export", "내보내기"), EXPORTS().map((e) => e && html`<button type="button" data-export="${e[0]}">${e[1]}</button>`))}
      ${can("edit_project") && menu("projectMenu", "⋯", [
        command("duplicate", tr("Duplicate project", "프로젝트 복제")), command("delete", tr("Delete project", "프로젝트 삭제"), true),
      ], tr("Project menu", "프로젝트 메뉴"))}
    </div>`;
}

const savingText = () => (state.saving ? tr("Saving…", "저장 중…") : can("edit_project") ? tr("All changes saved", "저장됨") : tr("Read only", "읽기 전용"));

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
        <div id="view"></div>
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
  const view = document.getElementById("view");
  if (design) {
    TABS[tab].render(view, design);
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
  duplicate: () => {
    const { project } = state.design;
    report(createProject({ ...structuredClone(project), id: newProjectId(), name: `${project.name} (${tr("copy", "사본")})`.slice(0, 200) })
      .then(() => toast(tr("Project duplicated. You are now working on the copy.", "프로젝트를 복제했습니다. 지금 사본을 편집 중입니다."), { type: "success" })));
  },
  delete: async () => {
    const { project } = state.design;
    const sure = await confirmDialog({
      title: tr("Delete project?", "프로젝트를 삭제할까요?"),
      message: tr(`"${project.name}" and all of its revisions will be deleted permanently.`, `"${project.name}"와(과) 모든 리비전이 영구 삭제됩니다.`),
      confirm: tr("Delete", "삭제"), cancel: tr("Cancel", "취소"), danger: true,
    });
    if (sure) report(deleteProject(project.id).then(() => toast(tr("Project deleted.", "프로젝트를 삭제했습니다."), { type: "success" })));
  },
};

// The listeners are on the document because the frame is rendered again and again.
on(document.body, "click", "[data-command]", (el) => COMMANDS[el.dataset.command]());
on(document.body, "click", "[data-export]", (el) => exportFile(el.dataset.export, JSON.parse(el.dataset.params || "{}")));
on(document.body, "click", "[data-tab]", (el, evt) => {
  if (evt.ctrlKey || evt.metaKey || evt.shiftKey) return; // open in a new window
  evt.preventDefault();
  openTab(el.dataset.tab);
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
    // A link can point to a project of another organization that the user may see.
    const all = address.project && state.tenants.length > 1 ? await api.projects() : [];
    const home = all.find((p) => p.id === address.project)?.tenant_id || state.me.user?.tenant_id || state.tenants[0]?.id;
    page.replaceChildren();
    invalidate();
    await openTenant(home, address.project);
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
  if (document.getElementById("view")) start(tr("Your session has ended. Please sign in again.", "세션이 끝났습니다. 다시 로그인하세요."));
});

if ("serviceWorker" in navigator && !isMobileApp) navigator.serviceWorker.register("/sw.js").catch(() => {});

start();
