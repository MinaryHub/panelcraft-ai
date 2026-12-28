/** Small form / confirmation dialogs (window.prompt does not exist in the desktop app). */

import { html } from "./html.js";
import { tr } from "./i18n.js";

/**
 * Ask for values. fields: [{ name, label, type?, value?, options?, required?, hint?, accept?, multiple?, min?, max?, step? }]; a ticked checkbox gives "on".
 * extra: more markup made with html`...`. onSubmit(values, form) may throw: the message is shown and the dialog stays open. Resolves to its result, or null if cancelled.
 */
export function askForm({ title, message = "", extra = "", fields = [], submitLabel = "", danger = false, onSubmit = (v) => v }) {
  const box = document.createElement("dialog");
  box.className = "ask-dialog";
  box.innerHTML = html`
    <form>
      <h2>${title}</h2>
      ${message ? html`<p>${message}</p>` : ""}
      ${extra ? html`<p>${extra}</p>` : ""}
      ${fields.map(
        (f) => html`
        <label class="field-group ${f.type === "checkbox" ? "check-field" : ""}">
          <span class="field-label">${f.label}</span>
          ${
            f.options
              ? html`<select class="input" name="${f.name}">${f.options.map(
                  ([value, text]) => html`<option value="${value}" ${value === f.value ? "selected" : ""}>${text}</option>`
                )}</select>`
              : f.type === "textarea"
                ? html`<textarea class="input" name="${f.name}" rows="3" ${f.required ? "required" : ""}>${f.value ?? ""}</textarea>`
                : f.type === "checkbox"
                  ? html`<input name="${f.name}" type="checkbox" ${f.value ? "checked" : ""} />`
                  : f.type === "file"
                    ? html`<input class="input" name="${f.name}" type="file" accept="${f.accept}" ${f.multiple ? "multiple" : ""} ${f.required ? "required" : ""} />`
                    : html`<input class="input" name="${f.name}" type="${f.type || "text"}" step="${f.step ?? "any"}" ${f.min === undefined ? "" : html`min="${f.min}"`} ${f.max === undefined ? "" : html`max="${f.max}"`} value="${f.value ?? ""}" ${f.required ? "required" : ""} />`
          }
          ${f.hint ? html`<span class="ask-hint">${f.hint}</span>` : ""}
        </label>`
      )}
      <p class="ask-error" role="alert" hidden></p>
      <div class="ask-actions">
        <button type="button" class="btn btn-secondary" data-cancel>${tr("Cancel", "취소")}</button>
        <button type="submit" class="btn ${danger ? "btn-danger" : "btn-primary"}">${submitLabel || tr("OK", "확인")}</button>
      </div>
    </form>`;
  document.body.append(box);
  const form = box.querySelector("form");
  const error = box.querySelector(".ask-error");

  return new Promise((resolve) => {
    let result = null;
    let running = null;
    box.addEventListener("close", async () => {
      await running; // closed by the system while it ran: the caller still learns what was done
      box.remove();
      resolve(result);
    });
    // What is on its way to the server cannot be cancelled any more
    box.addEventListener("cancel", (event) => running && event.preventDefault());
    box.addEventListener("keydown", (event) => event.key === "Escape" && running && event.preventDefault());
    const cancel = box.querySelector("[data-cancel]");
    cancel.addEventListener("click", () => box.close());
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("[type=submit]");
      let done;
      running = new Promise((resolveRun) => (done = resolveRun));
      button.disabled = cancel.disabled = true;
      error.hidden = true;
      try {
        result = (await onSubmit(Object.fromEntries(new FormData(form)), form)) ?? true;
        running = null;
        box.close();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        button.disabled = cancel.disabled = false;
        running = null;
      } finally {
        done();
      }
    });
    box.showModal();
  });
}

export function askConfirm(title, message, submitLabel) {
  return askForm({ title, message, submitLabel, danger: true });
}
