/** Step 4: schematic sheets and terminal strips. */

import { html, mount, on, trustedSvg } from "../dom.js";
import { tr, wireSize } from "../i18n.js";
import { bindZoom, exportButton, failed, loading, panel, select, showDevice, table, zoomButtons } from "../ui.js";
import { refresh, sheetSvg } from "../workspace.js";

const MANY_SHEETS = 12;
const view = { zoom: 1 };
let sheetIndex = 0;
let shown = { name: "", svg: "" };

function sheetPicker(sheets) {
  if (sheets.length <= MANY_SHEETS) {
    return html`<div class="sheet-tabs" role="group" aria-label="${tr("Sheets", "시트")}">${sheets.map((s, i) => html`
      <button type="button" class="sheet-tab" data-sheet="${i}" data-key="sheet-${i}" aria-pressed="${i === sheetIndex}">${s.code} ${s.title}</button>`)}</div>`;
  }
  const turn = (step, sign, label) => html`<button type="button" class="btn btn-secondary btn-sm" data-sheet="${sheetIndex + step}" data-key="sheet-turn-${step}"
    aria-label="${label}" ${!sheets[sheetIndex + step] && "disabled"}>${sign}</button>`;
  return html`<div class="toolbar">
    ${turn(-1, "‹", tr("Previous sheet", "이전 시트"))}
    ${select(html`id="sheetSelect" aria-label="${tr("Sheet", "시트")}"`, sheets.map((s, i) => [i, `${i + 1} / ${sheets.length} · ${s.code} ${s.title}`]), sheetIndex)}
    ${turn(1, "›", tr("Next sheet", "다음 시트"))}</div>`;
}

export function renderSchematic(container, design) {
  const { schematic_sheets: sheets, terminals } = design;
  sheetIndex = Math.min(sheetIndex, sheets.length - 1);
  const sheet = sheets[sheetIndex];
  // After a change the old drawing stays until the new one has arrived.
  const name = `${design.project.id}/${sheet.code}`;
  const svg = sheetSvg(design, sheet.sheet_no);
  if (svg !== undefined || shown.name !== name) shown = { name, svg };

  const root = mount(container, html`
    ${panel({
      title: tr("Schematics (IEC 61082)", "회로도 (IEC 61082)"),
      subtitle: tr(`${sheets.length} sheets`, `${sheets.length}매`),
      actions: [
        zoomButtons(view.zoom), exportButton("svg", "SVG", { params: { sheet: sheet.sheet_no } }), exportButton("eplan_aml", "EPLAN AML"),
        exportButton("dxf", "DXF", { primary: true }),
      ],
      body: html`
        ${sheetPicker(sheets)}
        <p class="inspector" id="schematicDevice" aria-live="polite">${tr("Select a symbol to see its data.", "심볼을 선택하면 기기 정보를 표시합니다.")}</p>
        <div class="drawing" data-scroll="sheet-${sheetIndex}" tabindex="0" aria-busy="${svg === undefined}">${shown.svg ? trustedSvg(shown.svg) : shown.svg === null ? failed() : loading()}</div>`,
    })}
    ${panel({
      title: tr(`Terminals (${terminals.length})`, `단자대 (${terminals.length})`),
      actions: [exportButton("terminals_csv", "CSV"), exportButton("wire_labels_csv", tr("Wire labels", "선번 라벨"))],
      content: table(
        [
          [tr("Terminal", "단자"), "mono"], [tr("Wire", "선번"), "mono"], [tr("Size", "굵기"), "num"], [tr("Color", "색상"), "mono"],
          [tr("From (panel)", "From (반 내부)"), "mono"], [tr("To (field)", "To (현장)"), "mono"], tr("Signal", "신호"),
        ],
        terminals.map((t) => [
          `${t.strip}:${t.terminal_no}`, t.wire_number, wireSize(t.wire_sq), t.wire_color, t.from_device, t.to_device, t.signal,
        ]),
        { empty: tr("No terminals.", "단자가 없습니다."), scroll: "terminals" },
      ),
    })}`);

  bindZoom(root, view);
  root.querySelector("#sheetSelect")?.addEventListener("change", (evt) => {
    sheetIndex = Number(evt.target.value);
    refresh();
  });
  on(root, "click", "[data-sheet]", (el) => {
    sheetIndex = Number(el.dataset.sheet);
    refresh();
  });
  on(root, "click", ".sch-device", (el) => showDevice(root.querySelector("#schematicDevice"), el));
}
