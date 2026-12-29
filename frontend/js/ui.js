/** Building blocks shared by the views and dialogs. */

import { html, on, options } from "./dom.js";
import { tr } from "./i18n.js";

export const VENDORS = ["LS Electric", "Schneider Electric", "Siemens", "Mitsubishi Electric", "ABB", "Fuji Electric", "Omron"].map((v) => [v, v]);

export const PLCS = [
  ["Mitsubishi Electric", "Mitsubishi iQ-R"],
  ["LS Electric", "LS XGT (XGI)"],
  ["Siemens", "Siemens S7-1500"],
  ["Rockwell Automation", "Rockwell ControlLogix"],
  ["Omron", "Omron Sysmac NX"],
  ["Beckhoff", "Beckhoff TwinCAT"],
];

export const STANDARDS = ["IEC 60204-1", "KS C IEC 60364", "UL 508A"].map((s) => [s, s]);

export const POWER_SYSTEMS = [
  ["3P_380V_60Hz", "3P 380 V 60 Hz"],
  ["3P_440V_60Hz", "3P 440 V 60 Hz"],
  ["3P_480V_60Hz", "3P 480 V 60 Hz"],
  ["3P_220V_60Hz", "3P 220 V 60 Hz"],
  ["1P_220V_60Hz", "1P 220 V 60 Hz"],
];

export const DOCUMENT_LANGUAGES = [["ko", "한국어"], ["en", "English"]];

/** Voltage and number of phases of a power system such as "3P_380V_60Hz". */
export function supplyOf(powerSystem) {
  const [phases, volts] = powerSystem.match(/\d+/g).map(Number);
  return { voltage: volts, phases };
}

/** With ``fold``, a name for the open state, the panel shows only its title and the ``result`` until it is opened. */
export function panel({ title, subtitle, actions, body, content, fold, result }) {
  const heading = html`<div><h2 class="panel-title">${title}</h2>${subtitle && html`<p class="panel-subtitle">${subtitle}</p>`}</div>`;
  const main = html`${body && html`<div class="panel-body stack">${body}</div>`}${content}`;
  if (fold) {
    return html`
      <details class="panel fold" data-fold="${fold}">
        <summary class="panel-header" data-key="fold-${fold}">${heading}${result}</summary>
        ${actions && html`<div class="fold-actions actions">${actions}</div>`}${main}
      </details>`;
  }
  return html`
    <section class="panel">
      <header class="panel-header">${heading}${actions && html`<div class="actions">${actions}</div>`}</header>
      ${main}
    </section>`;
}

/**
 * Columns are titles or [title, class, sort] lists; the class applies to the whole column. ``scroll`` names a
 * long table, which then scrolls inside the panel below its header. ``sort`` is made by sortable().
 */
export function table(columns, rows, { empty = "–", scroll, footer } = {}) {
  const heads = columns.map((c) => (Array.isArray(c) ? c : [c, ""]));
  const row = (cells) => html`<tr>${cells.map((cell, i) => html`<td class="${heads[i][1]}">${cell}</td>`)}</tr>`;
  return html`
    <div class="table-wrap ${scroll && "table-tall"}" ${scroll && html`data-scroll="${scroll}" tabindex="0"`}>
      <table class="data-table">
        <thead><tr>${heads.map(([title, cls, sort]) => html`<th scope="col" class="${cls}" ${sort?.state}>${sort ? sort.button(title) : title}</th>`)}</tr></thead>
        <tbody>${rows.length ? rows.map(row) : html`<tr><td class="empty" colspan="${heads.length}">${empty}</td></tr>`}</tbody>
        ${footer && html`<tfoot>${footer}</tfoot>`}
      </table>
    </div>`;
}

/** Device tags such as -K_S1. A line never breaks behind the hyphen of a tag. */
export const tagList = (tags) => tags.map((tag, i) => html`${i > 0 && ", "}<span class="device-tag">${tag}</span>`);

/** Column header that sorts. ``order`` is { by, descending } of the whole table. */
export const sortable = (name, order) => ({
  state: order.by === name && html`aria-sort="${order.descending ? "descending" : "ascending"}"`,
  button: (title) => html`<button type="button" class="sort" data-sort="${name}" data-key="sort-${name}">${title}<span aria-hidden="true">${order.by === name ? (order.descending ? "▼" : "▲") : "↕"}</span></button>`,
});

/** The next order after a click: ascending, descending, original. */
export function nextOrder(order, name) {
  if (order.by !== name) return { by: name, descending: false };
  return order.descending ? { by: "", descending: false } : { by: name, descending: true };
}

/** Two columns: name and value. */
export const facts = (rows) => html`
  <table class="data-table facts"><tbody>${rows.map(([name, value]) => html`<tr><th scope="row">${name}</th><td>${value}</td></tr>`)}</tbody></table>`;

export const field = (label, control, hint) => html`
  <label class="field"><span class="field-label">${label}</span>${control}${hint && html`<span class="field-hint">${hint}</span>`}</label>`;

export const select = (attributes, entries, selected) => html`<select class="input" ${attributes}>${options(entries, selected)}</select>`;

export const exportButton = (format, label, { params, primary } = {}) => html`
  <button type="button" class="btn btn-sm ${primary ? "btn-primary" : "btn-secondary"}" data-export="${format}"
    data-params="${JSON.stringify(params || {})}">${label}</button>`;

/** Every file that can be exported: [format, name]; null separates the groups. */
export const EXPORTS = () => [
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

export const badge = (level, text) => html`<span class="sev-badge sev-${level}">${text}</span>`;

export const severityName = (severity) =>
  ({ ERROR: tr("Error", "오류"), WARNING: tr("Warning", "경고"), INFO: tr("Note", "참고") })[severity];

export const revisionStatusName = (status) =>
  ({ Draft: tr("Draft", "작성 중"), "In Review": tr("In review", "검토 중"), Released: tr("Released", "승인·배포") })[status];

export const loading = () => html`<p class="muted">${tr("Loading…", "불러오는 중…")}</p>`;
export const failed = () => html`<p class="muted">${tr("Could not be loaded.", "불러오지 못했습니다.")}</p>`;

export const zoomButtons = (zoom) => html`
  <span class="btn-group" role="group" aria-label="${tr("Zoom", "확대/축소")}">
    <button type="button" class="btn btn-secondary btn-sm" data-zoom="-0.25" aria-label="${tr("Zoom out", "축소")}">−</button>
    <button type="button" class="btn btn-secondary btn-sm mono" data-zoom="0" aria-label="${tr("Reset zoom", "원래 크기")}">${Math.round(zoom * 100)}%</button>
    <button type="button" class="btn btn-secondary btn-sm" data-zoom="0.25" aria-label="${tr("Zoom in", "확대")}">+</button>
  </span>`;

/** Zoom buttons and Ctrl + mouse wheel for the drawing in ``root``. ``view.zoom`` lasts between renderings. */
export function bindZoom(root, view) {
  const box = root.querySelector(".drawing");
  const svg = box.querySelector("svg");
  if (!svg) return;
  svg.style.width = `${view.zoom * 100}%`;
  /** The point (x, y) of the box stays where it is. */
  const zoomTo = (value, x, y) => {
    const zoom = Math.min(4, Math.max(0.5, value));
    const left = ((box.scrollLeft + x) * zoom) / view.zoom - x;
    const top = ((box.scrollTop + y) * zoom) / view.zoom - y;
    view.zoom = zoom;
    svg.style.width = `${zoom * 100}%`;
    root.querySelector('[data-zoom="0"]').textContent = `${Math.round(zoom * 100)}%`;
    box.scrollTo(left, top);
  };
  on(root, "click", "[data-zoom]", (el) => {
    const change = Number(el.dataset.zoom);
    zoomTo(change ? view.zoom + change : 1, box.clientWidth / 2, box.clientHeight / 2);
  });
  box.addEventListener("wheel", (evt) => {
    if (!evt.ctrlKey && !evt.metaKey) return;
    evt.preventDefault();
    const { left, top } = box.getBoundingClientRect();
    zoomTo(view.zoom * Math.exp(-evt.deltaY / 500), evt.clientX - left, evt.clientY - top);
  }, { passive: false });
}

/** Message above a drawing about the device that was clicked. */
export function showDevice(bar, el) {
  bar.replaceChildren();
  const tag = document.createElement("strong");
  tag.className = "mono";
  tag.textContent = el.dataset.device;
  bar.append(tag, ` ${el.dataset.desc}`);
}
