/** All projects of the organization: find, open, duplicate, save as a file and delete them. */

import { confirmDialog, html, mount, on, openDialog, saveBlob, toast } from "../dom.js";
import { dateTime, tr } from "../i18n.js";
import { table } from "../ui.js";
import { can, createProject, deleteProject, newProjectId, openProject, state } from "../workspace.js";

const FORMAT = "panelcraft-project";

const created = (project) => {
  const { created_at: _created, updated_at: _updated, ...rest } = structuredClone(project);
  return { ...rest, id: newProjectId(), tenant_id: state.tenantId };
};

export async function duplicateProject(project) {
  await createProject({ ...created(project), name: `${project.name} (${tr("copy", "사본")})`.slice(0, 200) });
  toast(tr("Project duplicated. You are now working on the copy.", "프로젝트를 복제했습니다. 지금 사본을 편집 중입니다."), { type: "success" });
}

/** Resolves to true when the project was deleted. */
export async function askDeleteProject(project) {
  const sure = await confirmDialog({
    title: tr("Delete project?", "프로젝트를 삭제할까요?"),
    message: tr(`"${project.name}" and all of its revisions will be deleted permanently.`, `"${project.name}"와(과) 모든 리비전이 영구 삭제됩니다.`),
    confirm: tr("Delete", "삭제"), cancel: tr("Cancel", "취소"), danger: true,
  });
  if (!sure) return false;
  await deleteProject(project.id);
  toast(tr("Project deleted.", "프로젝트를 삭제했습니다."), { type: "success" });
  return true;
}

/** The input of a project as a file. Revisions, company parts and photos stay on the server. */
export async function backUpProject(project) {
  const content = {
    format: FORMAT, format_version: 1, app_version: state.version.app_version, exported_at: new Date().toISOString(), project,
  };
  const name = project.name.replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 80);
  await saveBlob(new Blob([JSON.stringify(content, null, 2)], { type: "application/json" }), `${name}.panelcraft.json`);
}

async function restoreBackup(file) {
  let content;
  try {
    content = JSON.parse(await file.text());
  } catch {
    content = null;
  }
  if (content?.format !== FORMAT || !Array.isArray(content.project?.loads)) {
    throw new Error(tr("This is not a project file of PanelCraft AI.", "PanelCraft AI 프로젝트 파일이 아닙니다."));
  }
  await createProject(created(content.project)); // the server checks every value
  toast(tr(`Opened "${content.project.name}" as a new project.`, `"${content.project.name}"을(를) 새 프로젝트로 열었습니다.`), { type: "success" });
}

export function openProjects() {
  const editable = can("edit_project");
  let words = [];
  const dialog = openDialog({
    title: tr("Open a project", "프로젝트 열기"),
    wide: true,
    cancel: tr("Close", "닫기"),
    body: html`
      <input class="input" type="search" name="search" placeholder="${tr("Search name, client or number…", "이름, 고객사, 번호 검색…")}" aria-label="${tr("Search projects", "프로젝트 검색")}" autofocus />
      <div data-part="list"></div>`,
  });
  const show = () => {
    const found = state.projects
      .filter((p) => words.every((word) => `${p.name} ${p.client} ${p.id}`.toLowerCase().includes(word)))
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    mount(dialog.el.querySelector("[data-part=list]"), table(
      [tr("Project", "프로젝트"), tr("Client / line", "고객사 / 라인"), [tr("Loads", "부하"), "num"], tr("Changed", "수정일"), ""],
      found.map((p) => [
        html`<button type="button" class="btn-link" data-open="${p.id}" ${p.id === state.design?.project.id && html`aria-current="true"`}>${p.name}</button><br /><span class="mono small muted">${p.id}</span>`,
        p.client || "–", p.loads.length, dateTime(p.updated_at),
        html`<span class="row-actions">
          ${editable && html`<button type="button" class="btn-link" data-duplicate="${p.id}">${tr("Duplicate", "복제")}</button>`}
          <button type="button" class="btn-link" data-backup="${p.id}">${tr("Save as a file", "파일로 저장")}</button>
          ${editable && html`<button type="button" class="btn-link danger" data-delete="${p.id}" aria-label="${tr("Delete", "삭제")} ${p.name}">${tr("Delete", "삭제")}</button>`}</span>`,
      ]),
      { empty: tr("No project found.", "찾는 프로젝트가 없습니다."), scroll: "projects" },
    ));
  };
  show();

  dialog.form.elements.search.addEventListener("input", (evt) => {
    words = evt.target.value.toLowerCase().split(/\s+/).filter(Boolean);
    show();
  });
  const project = (id) => state.projects.find((p) => p.id === id);
  const andClose = (task) => dialog.busy(async () => {
    await task();
    dialog.close();
  });
  on(dialog.el, "click", "[data-open]", (el) => andClose(() => openProject(el.dataset.open)));
  on(dialog.el, "click", "[data-duplicate]", (el) => andClose(() => duplicateProject(project(el.dataset.duplicate))));
  on(dialog.el, "click", "[data-backup]", (el) => dialog.busy(() => backUpProject(project(el.dataset.backup))));
  on(dialog.el, "click", "[data-delete]", (el) => dialog.busy(async () => {
    if (await askDeleteProject(project(el.dataset.delete))) show();
  }));
  if (!editable) return;
  mount(dialog.el.querySelector(".modal-extra"), html`
    <label class="btn btn-secondary file-button">${tr("Open a file", "파일에서 열기")}<input type="file" name="backup" accept=".json" /></label>`);
  on(dialog.el, "change", "[name=backup]", (el) => {
    const file = el.files[0];
    if (file) andClose(() => restoreBackup(file)).finally(() => (el.value = ""));
  });
}
