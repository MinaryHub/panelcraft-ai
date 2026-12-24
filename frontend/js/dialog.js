/** Small form / confirmation dialogs (window.prompt does not exist in the desktop app). */

import { getLang } from "./i18n.js";
import { html } from "./html.js";

const tr = (en, ko) => (getLang() === "ko" ? ko : en);

/**
 * Ask for values. fields: [{ name, label, type?, value?, options?, required?, hint? }].
 * onSubmit(values) may throw: the message is shown and the dialog stays open. Resolves to its result, or null if cancelled.
 */
export function askForm({ title, message = "", fields = [], submitLabel = "", danger = false, onSubmit = (v) => v }) {
  const box = document.createElement("dialog");
  box.className = "ask-dialog";
  box.innerHTML = html`
    <form>
      <h2>${title}</h2>
      ${message ? html`<p>${message}</p>` : ""}
      ${fields.map(
        (f) => html`
        <label class="field-group">
          <span class="field-label">${f.label}</span>
          ${
            f.options
              ? html`<select class="input" name="${f.name}">${f.options.map(
                  ([value, text]) => html`<option value="${value}" ${value === f.value ? "selected" : ""}>${text}</option>`
                )}</select>`
              : f.type === "textarea"
                ? html`<textarea class="input" name="${f.name}" rows="3" ${f.required ? "required" : ""}>${f.value ?? ""}</textarea>`
                : html`<input class="input" name="${f.name}" type="${f.type || "text"}" step="any" value="${f.value ?? ""}" ${f.required ? "required" : ""} />`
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
    box.addEventListener("close", () => {
      box.remove();
      resolve(result);
    });
    box.querySelector("[data-cancel]").addEventListener("click", () => box.close());
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("[type=submit]");
      button.disabled = true;
      error.hidden = true;
      try {
        result = (await onSubmit(Object.fromEntries(new FormData(form)))) ?? true;
        box.close();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        button.disabled = false;
      }
    });
    box.showModal();
  });
}

export function askConfirm(title, message, submitLabel) {
  return askForm({ title, message, submitLabel, danger: true });
}
