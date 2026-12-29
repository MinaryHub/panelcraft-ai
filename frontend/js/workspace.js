/** The open organization and project. Every change to a project goes through this module. */

import { api } from "./api.js";
import { saveBlob, toast } from "./dom.js";
import { tr } from "./i18n.js";

export const state = {
  me: null,
  version: null,
  tenants: [],
  tenantId: "",
  projects: [],
  design: null,
  saving: 0,
  offline: false, // a change waits until the server can be reached again
};

let notify = () => {};
let notifySaving = () => {};

/** ``render`` runs when the data changed, ``saving`` when a save starts or ends. */
export function onChange(render, saving) {
  notify = render;
  notifySaving = saving;
}

export const refresh = () => notify();

export const can = (permission) => state.me.local_workspace || Boolean(state.me.user?.permissions.includes(permission));
export const isPlatformAdmin = () => state.me.local_workspace || Boolean(state.me.user?.is_platform_admin);
export const tenant = () => state.tenants.find((t) => t.id === state.tenantId);

export function newProjectId() {
  const bytes = crypto.getRandomValues(new Uint8Array(6));
  return `PRJ-${[...bytes].map((b) => b.toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}

// --- One change after the other ---

let queue = Promise.resolve();

/** Changes run in order, so that each one builds on the result of the one before. */
function enqueue(task) {
  const result = queue.then(task);
  queue = result.catch(() => {});
  return result;
}

// --- Undo and redo: the projects as they were before each change ---

const HISTORY_LIMIT = 50;
let edits = { id: "", undo: [], redo: [] };

const input = ({ created_at: _created, updated_at: _updated, ...project }) => JSON.stringify(project);

function remember(before, after) {
  if (input(before) === input(after)) return; // for example new prices in the catalog
  if (edits.id !== before.id) edits = { id: before.id, undo: [], redo: [] };
  edits.undo = [...edits.undo, before].slice(-HISTORY_LIMIT);
  edits.redo = [];
}

const steps = (direction) => (edits.id === state.design?.project.id ? edits[direction] : []);
export const canStep = (direction) => can("edit_project") && steps(direction).length > 0;

const RETRY_MS = 3000;
const NO_ANSWER = [0, 502, 503, 504]; // the last three come from a proxy whose server is starting or gone

/** Saves on top of ``version``. Without a connection it tries again until the server answers, so that no input is lost. */
async function saveOnTop(project, version) {
  try {
    for (let attempt = 1; ; attempt += 1) {
      try {
        return await api.saveProject(project, version);
      } catch (err) {
        if (err.status === 409 && attempt > 1) {
          // Only the answer to an earlier attempt may have been lost.
          const design = await api.design(project.id);
          if (input(design.project) === input(project)) return design;
        }
        if (!NO_ANSWER.includes(err.status)) throw err;
      }
      if (!state.offline) {
        state.offline = true;
        notifySaving();
        toast(tr("The server cannot be reached. Your change is kept and saved as soon as the connection is back. Leave this page open.",
          "서버에 연결할 수 없습니다. 변경은 그대로 두었다가 연결되면 저장합니다. 이 화면을 닫지 마세요."), { type: "error" });
      }
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
    }
  } finally {
    state.offline = false;
  }
}

/** ``direction`` is "undo" or "redo". Resolves to false when there is nothing to do. */
export async function step(direction) {
  if (!canStep(direction)) return false;
  let from;
  const design = await changeProject(
    () => {
      from = steps(direction).at(-1);
      return from ? saveOnTop(from, state.design.project.updated_at) : null;
    },
    (before) => {
      const opposite = direction === "undo" ? "redo" : "undo";
      edits = { ...edits, [direction]: edits[direction].slice(0, -1), [opposite]: [...edits[opposite], before] };
    },
  );
  return Boolean(design);
}

function setDesign(design) {
  state.design = design;
  const index = state.projects.findIndex((p) => p.id === design.project.id);
  if (index >= 0) state.projects[index] = design.project;
  notify();
}

/**
 * Run a request that returns the new design. Resolves to the design, or to null when the request failed;
 * the user has then been told and the view shows the state of the server again.
 */
export function changeProject(request, record = remember) {
  const { id } = state.design.project;
  state.saving += 1;
  notifySaving();
  return enqueue(async () => {
    try {
      const before = state.design?.project;
      if (before?.id !== id) {
        throw new Error(tr("Another project was opened before this change could be saved. Open the project again and repeat the change.",
          "변경을 저장하기 전에 다른 프로젝트가 열렸습니다. 원래 프로젝트를 다시 열고 변경을 반복하세요."));
      }
      const design = await request(id);
      if (design) {
        record(before, design.project);
        setDesign(design);
      }
      return design;
    } catch (err) {
      if (err.status === 409) {
        edits = { id: "", undo: [], redo: [] }; // going back would remove the other person's change
        await reloadAfterConflict(id);
      } else {
        toast(err.message, { type: "error" });
        notify();
      }
      return null;
    } finally {
      state.saving -= 1;
      notifySaving();
    }
  });
}

async function reloadAfterConflict(id) {
  try {
    setDesign(await api.design(id));
    toast(tr("Someone else changed this project. It was reloaded, please repeat your last change.",
      "다른 사용자가 이 프로젝트를 변경했습니다. 최신 내용을 불러왔으니 마지막 변경을 다시 입력하세요."), { type: "error" });
  } catch (err) {
    if (err.status !== 404) throw err;
    await loadTenant(state.tenantId);
    toast(tr("Someone else deleted this project.", "다른 사용자가 이 프로젝트를 삭제했습니다."), { type: "error" });
  }
}

/** Resolves when everything is saved: to false when the last change could not be saved. */
export async function saved() {
  const pending = state.saving > 0;
  return !(pending && (await queue) === null);
}

/** Apply ``change`` to the latest version of the project and save it. */
export const editProject = (change) =>
  changeProject(() => {
    const draft = structuredClone(state.design.project);
    change(draft);
    return saveOnTop(draft, state.design.project.updated_at);
  });

// --- Opening ---

export const openProject = (id) =>
  enqueue(async () => {
    state.design = await api.design(id);
    notify();
  });

async function loadTenant(tenantId, projectId = "") {
  state.tenantId = tenantId;
  state.projects = await api.projects(tenantId);
  const project = state.projects.find((p) => p.id === projectId) || state.projects[0];
  state.design = project ? await api.design(project.id) : null;
  notify();
}

/** Load the projects of an organization and open one of them. */
export const openTenant = (tenantId, projectId) => enqueue(() => loadTenant(tenantId, projectId));

export const createProject = (project) =>
  enqueue(async () => {
    const design = await api.saveProject(project);
    state.projects.unshift(design.project);
    state.design = design;
    notify();
  });

export async function deleteProject(id) {
  await api.deleteProject(id);
  await openTenant(state.tenantId, state.design?.project.id);
}

// --- Data that only some views need ---

const resources = new Map();

/** ``undefined`` while loading, ``null`` after an error. The view renders again when the data arrives. */
export function resource(name, key, load) {
  const known = resources.get(name);
  if (known?.key === key && !known.stale) return known.value;
  const entry = { key, value: known?.key === key ? known.value : undefined };
  resources.set(name, entry);
  load()
    .catch((err) => {
      toast(err.message, { type: "error" });
      return null;
    })
    .then((value) => {
      entry.value = value;
      if (resources.get(name) === entry) notify();
    });
  return entry.value;
}

const drawings = new WeakMap();

/** A schematic sheet as SVG: ``undefined`` while loading, ``null`` after an error. The view renders again when it arrives. */
export function sheetSvg(design, sheet) {
  if (!drawings.has(design)) drawings.set(design, new Map());
  const known = drawings.get(design);
  if (!known.has(sheet)) {
    known.set(sheet, undefined);
    api.exportFile(design.project.id, "svg", { sheet })
      .then(({ blob }) => blob.text())
      .catch((err) => {
        toast(err.message, { type: "error" });
        return null;
      })
      .then((svg) => {
        known.set(sheet, svg);
        if (state.design === design) notify();
      });
  }
  return known.get(sheet);
}

/** Load again on the next use. The old data stays visible until then. */
export function invalidate(...names) {
  for (const name of names.length ? names : resources.keys()) {
    const entry = resources.get(name);
    if (entry) entry.stale = true;
  }
}

// --- Files ---

const openInTab = new Set(["dossier_html"]);

export async function exportFile(format, params = {}) {
  // The window has to be opened during the click, otherwise the browser blocks it.
  const tab = openInTab.has(format) && !window.Capacitor ? window.open("", "_blank") : null;
  try {
    await queue; // include changes that are still being saved
    const { blob, filename } = await api.exportFile(state.design.project.id, format, params);
    if (tab) tab.location = URL.createObjectURL(blob);
    else await saveBlob(blob, filename);
  } catch (err) {
    tab?.close();
    toast(err.message, { type: "error" });
  }
}
