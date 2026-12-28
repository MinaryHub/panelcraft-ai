/** Small shared view parts. */

import { html } from "./html.js";
import { tr } from "./i18n.js";

const openState = new Map(); // folded sections the user opened or closed; survives re-rendering

document.addEventListener("click", (event) => {
  const box = event.target.closest?.("summary")?.parentElement;
  if (box?.dataset.fold) openState.set(box.dataset.fold, !box.open); // the click is handled before the section opens or closes
});

/** Open sections in the next rendering (keys separated by spaces). */
export const openFolds = (keys) => keys.split(" ").forEach((key) => openState.set(key, true));

const isOpen = (key, open) => openState.get(key) ?? open;

/** A section that shows its conclusion in one line and the details on demand. */
export function fold(key, title, summary, body, { open = false, tone = "" } = {}) {
  return html`
    <details class="panel fold" data-fold="${key}" ${isOpen(key, open) ? "open" : ""}>
      <summary><span class="fold-title">${title}</span><span class="fold-sum ${tone}">${summary}</span></summary>
      <div class="fold-body">${body}</div>
    </details>`;
}

/** The same inside a panel, without a frame of its own. */
export function subFold(key, title, summary, body) {
  return html`
    <details class="sub-fold" data-fold="${key}" ${isOpen(key, false) ? "open" : ""}>
      <summary><span class="fold-title">${title}</span><span class="fold-sum">${summary}</span></summary>
      ${body}
    </details>`;
}

/** Big choices for an empty screen: [{ action: [data attribute, value], title, text }]. */
export function startCards(cards) {
  return html`
    <div class="start-cards">
      ${cards.map(
        (c) => html`
        <button type="button" class="start-card" data-${c.action[0]}="${c.action[1]}">
          <strong>${c.title}</strong>
          <span>${c.text}</span>
        </button>`
      )}
    </div>`;
}

/** What is wrong with the value of a field, in the language of the app; "" if nothing is. */
export function fieldProblem({ validity: v, min, max }) {
  if (v.valid) return "";
  if (v.rangeUnderflow || v.rangeOverflow) return tr(`Enter a value from ${min} to ${max}.`, `${min}~${max} 사이로 입력하세요.`);
  if (v.valueMissing) return tr("This field must not be empty.", "비워 둘 수 없는 항목입니다.");
  return v.stepMismatch ? tr("Enter a whole number.", "정수로 입력하세요.") : tr("Enter a number.", "숫자로 입력하세요.");
}

/** Moves to a field, also inside folded sections. */
export function showField(el) {
  for (let box = el.closest("details"); box; box = box.parentElement.closest("details")) box.open = true;
  el.focus();
}

export const won = (n) => `₩${Number(n || 0).toLocaleString()}`;

/** Parts that could not be selected are marked by the server with this word. */
export const isUnselected = (part) => String(part || "").startsWith("미선정");

const same = (...names) => names.map((name) => [name, name]);
/** [value, label] pairs for select fields. */
export const VENDORS = same("LS Electric", "Schneider Electric", "Siemens", "Mitsubishi Electric", "ABB", "Fuji Electric", "Omron");
export const STANDARDS = same("IEC 60204-1", "KS C IEC 60364", "UL 508A");
export const POWER_SYSTEMS = ["3P_380V_60Hz", "3P_440V_60Hz", "3P_480V_60Hz", "3P_220V_60Hz", "1P_220V_60Hz"].map((id) => [id, id.replace(/(\d)P_/, "$1Φ ").replace("_", " ")]);
export const PLCS = [
  ["Mitsubishi Electric", "Mitsubishi iQ-R"],
  ["LS Electric", "LS XGT (XGI)"],
  ["Siemens", "Siemens S7-1500"],
  ["Rockwell Automation", "Rockwell ControlLogix"],
  ["Omron", "Omron Sysmac NX"],
  ["Beckhoff", "Beckhoff TwinCAT"],
];

export const optionTags = (options, current) => options.map(([value, text]) => html`<option value="${value}" ${value === current ? "selected" : ""}>${text}</option>`);

export const zoomButtons = (zoom) => html`
  <div class="btn-row" role="group" aria-label="${tr("Zoom", "확대·축소")}">
    <button class="btn btn-secondary btn-sm" data-zoom="-0.2" type="button" aria-label="${tr("Smaller", "축소")}">−</button>
    <button class="btn btn-secondary btn-sm" data-zoom="0" type="button">${Math.round(zoom * 100)}%</button>
    <button class="btn btn-secondary btn-sm" data-zoom="0.2" type="button" aria-label="${tr("Larger", "확대")}">+</button>
  </div>`;

/** Scales the drawing; onChange keeps the value for the next rendering. */
export function bindZoom(container, svg, start, onChange) {
  let zoom = start;
  const apply = () => {
    if (svg) svg.style.transform = `scale(${zoom})`;
    container.querySelector('[data-zoom="0"]').textContent = `${Math.round(zoom * 100)}%`;
    onChange(zoom);
  };
  container.querySelectorAll("[data-zoom]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const step = Number(btn.dataset.zoom);
      zoom = step ? Math.min(2.4, Math.max(0.6, +(zoom + step).toFixed(2))) : 1;
      apply();
    });
  });
  apply();
}
