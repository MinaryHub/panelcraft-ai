/** Auto-escaping HTML templates: every value placed in html`...` is escaped unless it is itself html`...` or raw(). */

class SafeHtml {
  constructor(text) {
    this.text = text;
  }
  toString() {
    return this.text;
  }
}

const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function render(value) {
  if (value === null || value === undefined || value === false) return "";
  if (Array.isArray(value)) return value.map(render).join("");
  if (value instanceof SafeHtml) return value.text;
  return String(value).replace(/[&<>"']/g, (ch) => ENTITIES[ch]);
}

export function html(strings, ...values) {
  return new SafeHtml(strings.reduce((out, part, i) => out + render(values[i - 1]) + part));
}

/** Only for markup that contains no user text or was escaped by the server (generated drawings). */
export function raw(markup) {
  return new SafeHtml(String(markup ?? ""));
}
