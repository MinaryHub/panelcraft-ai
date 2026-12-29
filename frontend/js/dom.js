/** Rendering helpers. Every value inserted into html`` is escaped unless it is Markup itself. */

import { tr } from "./i18n.js";

class Markup {
  constructor(text) {
    this.text = text;
  }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function toText(value) {
  if (value instanceof Markup) return value.text;
  if (Array.isArray(value)) return value.map(toText).join("");
  if (value === null || value === undefined || value === false) return "";
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
}

export function html(strings, ...values) {
  return new Markup(strings.reduce((text, part, i) => text + toText(values[i - 1]) + part));
}

/** Only for drawings the server generated and escaped. */
export function trustedSvg(svg) {
  return new Markup(svg);
}

/** Links from data may only lead to websites, never to "javascript:". */
export function webUrl(url) {
  return /^https?:\/\//i.test(url || "") ? url : "#";
}

export function options(entries, selected) {
  return entries.map(([value, label]) => html`<option value="${value}" ${String(value) === String(selected) && "selected"}>${label}</option>`);
}

const isTextField = (el) => el.matches("textarea, input:not([type=checkbox]):not([type=file])");

const folds = new Map(); // which foldable parts a person opened or closed

/**
 * Replace the content of a container. The focused field keeps the focus, the cursor and text that is
 * not saved yet, so a recalculation never interrupts typing.
 */
export function mount(container, markup, className = "stack") {
  const active = container.contains(document.activeElement) ? document.activeElement : null;
  const focus = active && (active.dataset.key || active.id);
  const unsaved = active && isTextField(active) && active.value !== active.defaultValue ? active.value : null;
  let cursor = null;
  if (active && active.matches("textarea, input[type=text], input[type=search], input:not([type])")) {
    cursor = [active.selectionStart, active.selectionEnd];
  }
  const scrolled = [...container.querySelectorAll("[data-scroll]")].map((el) => [el.dataset.scroll, el.scrollTop, el.scrollLeft]);

  const root = document.createElement("div");
  root.className = className;
  root.innerHTML = toText(markup);
  for (const el of root.querySelectorAll("details[data-fold]")) {
    el.open = folds.get(el.dataset.fold) ?? el.open;
    el.addEventListener("toggle", () => folds.set(el.dataset.fold, el.open));
  }
  container.replaceChildren(root);

  for (const [name, top, left] of scrolled) {
    const el = root.querySelector(`[data-scroll="${name}"]`);
    if (el) el.scrollTo(left, top);
  }
  if (focus) {
    const id = CSS.escape(focus);
    const el = root.querySelector(`[data-key="${id}"], #${id}`);
    if (el) {
      if (unsaved !== null) el.value = unsaved;
      el.focus({ preventScroll: true });
      if (cursor) el.setSelectionRange(...cursor);
    }
  }
  return root;
}

export function on(root, event, selector, handler) {
  root.addEventListener(event, (evt) => {
    const el = evt.target.closest(selector);
    if (el && root.contains(el)) handler(el, evt);
  });
}

/**
 * Call the handler once for each finished edit. Invalid input shows the browser's message and is not
 * reported. "focusout" also covers text that mount() carried over a re-render.
 */
export function onEdit(root, selector, handler) {
  const commit = (evt) => {
    const el = evt.target.closest(selector);
    if (!el) return;
    if (isTextField(el)) {
      if (el.value === el.defaultValue) return;
      if (!el.checkValidity()) {
        if (evt.type === "change") el.reportValidity();
        return;
      }
      el.defaultValue = el.value;
    } else if (evt.type !== "change") {
      return;
    }
    handler(el);
  };
  root.addEventListener("change", commit);
  root.addEventListener("focusout", commit);
}

// --- Toasts ---

let toastTimer;

export function toast(message, { type = "info", action = null } = {}) {
  const el = document.getElementById("toast");
  el.className = `toast toast-${type}`;
  el.setAttribute("role", type === "error" ? "alert" : "status");
  el.innerHTML = html`<span>${message}</span>${action && html`<button type="button" class="toast-action">${action.label}</button>`}
    <button type="button" class="toast-close" aria-label="${tr("Close", "닫기")}">✕</button>`.text;
  const hide = () => {
    el.hidden = true;
  };
  el.querySelector(".toast-close").addEventListener("click", hide);
  el.querySelector(".toast-action")?.addEventListener("click", () => {
    hide();
    action.run();
  });
  // A modal dialog covers everything outside of it, so the message has to move inside.
  const dialogs = document.querySelectorAll("dialog[open]");
  (dialogs[dialogs.length - 1] || document.body).append(el);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hide, type === "error" || action ? 9000 : 4000);
}

// --- Dialogs ---

let dialogCount = 0;

/**
 * Open a modal dialog. The browser handles Escape, the focus trap and returning the focus.
 *
 * onSubmit runs on the primary button or Enter. The dialog closes when it succeeds, unless it returns
 * false; an error is shown inside the dialog and keeps it open.
 */
export function openDialog({ title, subtitle, body, submit, cancel, danger = false, wide = false, onSubmit, onClose }) {
  const id = `dialog${(dialogCount += 1)}`;
  const el = document.createElement("dialog");
  el.className = wide ? "modal modal-wide" : "modal";
  el.setAttribute("aria-labelledby", id);
  el.innerHTML = html`
    <form class="modal-panel">
      <header class="modal-header">
        <div><h2 id="${id}">${title}</h2>${subtitle && html`<p class="modal-sub">${subtitle}</p>`}</div>
        <button class="btn-icon" type="button" data-close aria-label="Close">✕</button>
      </header>
      <div class="modal-body">${body}</div>
      <p class="modal-error" role="alert" hidden></p>
      <footer class="modal-footer">
        <span class="modal-extra"></span>
        ${cancel && html`<button class="btn btn-secondary" type="button" data-close>${cancel}</button>`}
        ${submit && html`<button class="btn ${danger ? "btn-danger" : "btn-primary"}" type="submit">${submit}</button>`}
      </footer>
    </form>`.text;

  const form = el.querySelector("form");
  const errorBox = el.querySelector(".modal-error");
  const dialog = {
    el,
    form,
    close: () => el.close(),
    value: (name) => form.elements[name].value.trim(),
    showError(message) {
      errorBox.textContent = message;
      errorBox.hidden = !message;
    },
    /** Disable the buttons while a request runs and show its error in the dialog. */
    async busy(task) {
      const buttons = [...form.querySelectorAll("button:not([data-close]):not(:disabled)")];
      buttons.forEach((b) => (b.disabled = true));
      dialog.showError("");
      try {
        return await task();
      } catch (err) {
        dialog.showError(err.message);
        return false;
      } finally {
        buttons.forEach((b) => (b.disabled = false));
      }
    },
  };
  on(el, "click", "[data-close]", dialog.close);
  form.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    if (!onSubmit || (await dialog.busy(() => onSubmit(dialog))) !== false) dialog.close();
  });
  el.addEventListener("close", () => {
    const message = el.querySelector("#toast");
    if (message) document.body.append(message);
    el.remove();
    onClose?.();
  });
  document.body.append(el);
  el.showModal();
  return dialog;
}

export function confirmDialog({ title, message, confirm, cancel, danger = false }) {
  return new Promise((resolve) => {
    let answer = false;
    openDialog({
      title,
      body: html`<p>${message}</p>`,
      submit: confirm,
      cancel,
      danger,
      onSubmit: () => {
        answer = true;
      },
      onClose: () => resolve(answer),
    });
  });
}

// --- Files and clipboard ---

const blobToBase64 = (blob) =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

/** The Android web view cannot download. */
async function saveOnPhone({ Filesystem, Share }, blob, filename) {
  const data = await blobToBase64(blob);
  // Closing the share sheet without a choice counts as an error.
  const share = (uri) => Share.share({ title: filename, files: [uri] }).catch(() => {});
  try {
    const path = `PanelCraft AI/${filename}`;
    const { uri } = await Filesystem.writeFile({ path, data, directory: "DOCUMENTS", recursive: true });
    toast(tr(`Saved in Documents/${path}`, `Documents/${path}에 저장했습니다.`), {
      type: "success",
      action: { label: tr("Share", "공유"), run: () => share(uri) },
    });
  } catch {
    // Some Android versions do not let an app write there. The user chooses the place.
    const { uri } = await Filesystem.writeFile({ path: filename, data, directory: "CACHE" });
    await share(uri);
  }
}

export async function saveBlob(blob, filename) {
  const native = window.Capacitor?.isNativePlatform?.() && window.Capacitor.Plugins;
  if (native) return saveOnPhone(native, blob, filename);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** The clipboard API only exists on HTTPS and localhost, not on a plain HTTP server in the office. */
export async function copyText(text) {
  if (navigator.clipboard) {
    try {
      return await navigator.clipboard.writeText(text);
    } catch {
      // Denied by the browser or a policy: the older way below may still work.
    }
  }
  const area = document.createElement("textarea");
  area.value = text;
  (document.querySelector("dialog[open]") || document.body).append(area);
  area.select();
  const copied = document.execCommand("copy");
  area.remove();
  if (!copied) throw new Error("Copying is not supported by this browser.");
}
