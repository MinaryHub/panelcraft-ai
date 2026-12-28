/** Dialogs for projects: open one of the saved ones, name a new one or a copy, decide what an opened file does. */

import { askForm } from "../dialog.js";
import { html } from "../html.js";
import { tr } from "../i18n.js";

const newNumber = () => `PRJ-${Date.now().toString(36).toUpperCase()}`;

const nameField = (value = "") => ({ name: "name", label: tr("Project name", "프로젝트 이름"), value, required: true });

const numberField = () => ({
  name: "id",
  label: tr("Project number", "프로젝트 번호"),
  value: newNumber(),
  required: true,
  hint: tr("Letters, digits, - and _. Used in file names and drawings.", "영문·숫자·-·_ 만 쓸 수 있고 파일 이름과 도면에 들어갑니다."),
});

const trimmed = (values) => Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value.trim()]));

/** onCreate({ name, client, power_system, id }) saves it; its error is shown in the dialog. */
export function askNewProject({ powerSystems, powerSystem, onCreate }) {
  return askForm({
    title: tr("New project", "새 프로젝트"),
    fields: [
      nameField(),
      { name: "client", label: tr("Client (optional)", "고객사 (선택)") },
      { name: "power_system", label: tr("Supply", "전원"), options: powerSystems, value: powerSystem },
      numberField(),
    ],
    submitLabel: tr("Create", "만들기"),
    onSubmit: (v) => onCreate(trimmed(v)),
  });
}

export function askSaveAs(project, onCreate) {
  return askForm({
    title: tr("Save as another project", "다른 이름으로 저장"),
    message: tr(`"${project.name}" stays as it is. Its revisions are not copied.`, `"${project.name}"은(는) 그대로 남습니다. 리비전은 복사되지 않습니다.`),
    fields: [nameField(tr(`${project.name} (copy)`, `${project.name} (복사)`)), numberField()],
    submitLabel: tr("Save", "저장"),
    onSubmit: (v) => onCreate(trimmed(v)),
  });
}

/** The file has the number of a saved project. Resolves to "new", "replace" or null (cancelled). */
export async function askFileMode(existing) {
  const v = await askForm({
    title: tr("This project already exists here", "같은 번호의 프로젝트가 이미 있습니다"),
    message: `${existing.name} (${existing.id})`,
    fields: [
      {
        name: "mode",
        label: tr("The file", "파일을"),
        options: [
          ["new", tr("Open it as a separate project with a new number", "새 번호의 다른 프로젝트로 열기")],
          ["replace", tr("Replace the saved project with it", "저장된 프로젝트를 파일 내용으로 바꾸기")],
        ],
        hint: tr("Replacing deletes the present content. Revisions are kept.", "바꾸면 지금 내용은 없어집니다. 리비전은 남습니다."),
      },
    ],
    submitLabel: tr("Open", "열기"),
  });
  return v?.mode ?? null;
}

/** Somebody else saved or deleted the project before the changes here were saved. Resolves to "copy", "reload" or null. */
export async function askConflict(deleted = false) {
  const v = await askForm({
    title: deleted ? tr("Somebody else deleted this project", "다른 사람이 이 프로젝트를 삭제했습니다") : tr("Somebody else saved this project first", "다른 사람이 이 프로젝트를 먼저 저장했습니다"),
    fields: [
      {
        name: "how",
        label: tr("Your unsaved changes", "저장하지 못한 내 변경을"),
        options: [
          ["copy", tr("Save my version as a separate project", "내 작업을 다른 프로젝트로 저장")],
          ["reload", deleted ? tr("Discard them and open another project", "버리고 다른 프로젝트 열기") : tr("Discard them and load the latest version", "버리고 최신 내용 불러오기")],
        ],
      },
    ],
  });
  return v?.how ?? null;
}

export const copyOf = (project) => ({ ...project, id: newNumber(), name: tr(`${project.name} (my version)`, `${project.name} (내 작업)`) });

/** List of the saved projects. Resolves to the number of the chosen one, or null. A file is chosen through #projectFile. */
export function chooseProject({ projects, activeId, organization, canEdit }) {
  const box = document.createElement("dialog");
  box.className = "ask-dialog open-dialog";
  const row = (p) => html`
    <button type="button" class="open-row ${p.id === activeId ? "current" : ""}" data-project="${p.id}" data-search="${`${p.name} ${p.id} ${p.client}`.toLowerCase()}">
      <span><strong>${p.name}</strong>
        <small>${[p.id, p.client, tr(`${p.loads.length} load rows`, `부하 ${p.loads.length}행`)].filter(Boolean).join(" · ")}</small></span>
      <small>${p.id === activeId ? tr("open now", "지금 열려 있음") : p.updated_at.slice(0, 16).replace("T", " ")}</small>
    </button>`;
  box.innerHTML = html`
    <form method="dialog">
      <h2>${tr("Open a project", "프로젝트 불러오기")}${organization ? html` <span class="text-muted">${organization}</span>` : ""}</h2>
      ${projects.length ? html`<input class="input" type="search" placeholder="${tr("Name, number or client", "이름, 번호, 고객사로 찾기")}" aria-label="${tr("Search", "찾기")}" />` : ""}
      <div class="open-list">${projects.map(row)}</div>
      <p class="open-none" ${projects.length ? "hidden" : ""}>${projects.length ? tr("Nothing found.", "찾는 프로젝트가 없습니다.") : tr("No saved projects yet.", "저장된 프로젝트가 없습니다.")}</p>
      <div class="ask-actions">
        ${canEdit ? html`<button type="button" class="btn btn-secondary open-file" data-press="projectFile">${tr("Open a file…", "파일에서 열기…")}</button>` : ""}
        <button type="submit" class="btn btn-secondary">${tr("Cancel", "취소")}</button>
      </div>
    </form>`;
  document.body.append(box);
  const rows = [...box.querySelectorAll("[data-project]")];

  return new Promise((resolve) => {
    let chosen = null;
    box.addEventListener("close", () => {
      box.remove();
      resolve(chosen);
    });
    const search = box.querySelector("[type=search]");
    search?.addEventListener("input", () => {
      const words = search.value.toLowerCase().split(/\s+/);
      for (const el of rows) el.hidden = !words.every((word) => el.dataset.search.includes(word));
      box.querySelector(".open-none").hidden = rows.some((el) => !el.hidden);
    });
    // Enter in the search field opens the only match instead of closing the dialog
    search?.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      const left = rows.filter((el) => !el.hidden);
      if (left.length === 1) left[0].click();
    });
    for (const el of rows) {
      el.addEventListener("click", () => {
        chosen = el.dataset.project;
        box.close();
      });
    }
    // Closed after the click has reached the page, which opens the file chooser
    box.querySelector(".open-file")?.addEventListener("click", () => setTimeout(() => box.close()));
    box.showModal();
  });
}
