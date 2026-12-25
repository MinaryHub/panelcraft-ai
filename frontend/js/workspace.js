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

/** ``direction`` is "undo" or "redo". Resolves to false when there is nothing to do. */
export async function step(direction) {
  if (!canStep(direction)) return false;
  let from;
  const design = await changeProject(
    () => {
      from = steps(direction).at(-1);
      return from ? api.saveProject(from, state.design.project.updated_at) : null;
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
  state.saving += 1;
  notifySaving();
  return enqueue(async () => {
    try {
      const before = state.design.project;
      const design = await request(before.id);
      if (design) {
        record(before, design.project);
        setDesign(design);
      }
      return design;
    } catch (err) {
      if (err.status === 409) {
        toast(tr("Someone else changed this project. It was reloaded, please repeat your last change.",
          "다른 사용자가 이 프로젝트를 변경했습니다. 최신 내용을 불러왔으니 마지막 변경을 다시 입력하세요."), { type: "error" });
        edits = { id: "", undo: [], redo: [] }; // going back would remove the other person's change
        setDesign(await api.design(state.design.project.id));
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

/** Apply ``change`` to the latest version of the project and save it. */
export const editProject = (change) =>
  changeProject(() => {
    const draft = structuredClone(state.design.project);
    change(draft);
    return api.saveProject(draft, state.design.project.updated_at);
  });

// --- Opening ---

export const openProject = (id) =>
  enqueue(async () => {
    state.design = await api.design(id);
    notify();
  });

/** Load the projects of an organization and open one of them. */
export const openTenant = (tenantId, projectId = "") =>
  enqueue(async () => {
    state.tenantId = tenantId;
    state.projects = await api.projects(tenantId);
    const project = state.projects.find((p) => p.id === projectId) || state.projects[0];
    state.design = project ? await api.design(project.id) : null;
    notify();
  });

export async function createProject(project) {
  const design = await api.saveProject(project);
  state.projects.unshift(design.project);
  state.design = design;
  notify();
}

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
