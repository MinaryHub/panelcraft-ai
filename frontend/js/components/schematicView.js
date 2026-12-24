/** Step 4: schematic sheets and terminal list. */

import { api } from "../api.js";
import { html, raw } from "../html.js";
import { tr } from "../i18n.js";
import { fold, zoomButtons, bindZoom } from "../ui.js";

let sheetIndex = 0;
let zoom = 1;

/** Short names for the sheet buttons; the drawing keeps its own title. */
const sheetName = (title) =>
  tr(
    title,
    title
      .replace("Main Power Distribution", "주전원")
      .replace("Power Drive Circuits", "동력 회로")
      .replace(/Safety Circuit.*/, "안전 회로")
      .replace("PLC I/O Wiring", "PLC 배선")
  );

export function renderSchematicView(container, design) {
  const { project, schematic_sheets: sheets, terminals } = design;
  if (sheetIndex >= sheets.length) sheetIndex = 0;
  const sheet = sheets[sheetIndex];

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div class="sheet-tabs">
            ${sheets.map((sh, i) => html`<button type="button" class="sheet-tab ${i === sheetIndex ? "active" : ""}" data-sheet-idx="${i}" title="${sh.code}">${sheetName(sh.title)}</button>`)}
          </div>
          <div class="btn-row">
            ${zoomButtons(zoom)}
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "svg", { sheet: sheet.sheet_no })}">${tr("This sheet (SVG)", "이 장 (SVG)")}</a>
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "dxf")}">${tr("All sheets (DXF)", "전체 (DXF)")}</a>
          </div>
        </div>
        <div class="panel-body stack-gap">
          <div class="info-box" id="deviceInspector">${tr("Click a symbol to see what it is.", "기호를 누르면 설명이 나옵니다.")}</div>
          <div class="schematic-stage">${raw(sheet.svg)}</div>
        </div>
      </div>

      ${fold(
        "terminals",
        tr("Terminals and wires", "단자대 · 배선 목록"),
        tr(`${terminals.length} terminals`, `단자 ${terminals.length}개`),
        html`
          <div class="btn-row" style="margin-bottom:28px"><a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "terminals_csv")}">${tr("Download list", "목록 내려받기")}</a></div>
          <div class="table-wrap" style="max-height:420px;overflow-y:auto">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Terminal", "단자")}</th>
                  <th>${tr("Wire no.", "전선 번호")}</th>
                  <th class="num">${tr("Size", "굵기")}</th>
                  <th>${tr("Color", "색")}</th>
                  <th>${tr("From (panel)", "반 내부")}</th>
                  <th>${tr("To (machine)", "현장 기기")}</th>
                  <th>${tr("Signal", "신호")}</th>
                </tr>
              </thead>
              <tbody>
                ${terminals.map(
                  (x) => html`
                  <tr>
                    <td class="mono"><b>${x.strip}:${String(x.terminal_no).padStart(3, "0")}</b></td>
                    <td class="mono">${x.wire_number}</td>
                    <td class="num">${x.wire_sq} SQ</td>
                    <td>${x.wire_color}</td>
                    <td>${x.from_device}</td>
                    <td>${x.to_device}</td>
                    <td>${x.signal}</td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}
    </div>`;

  bindZoom(container, container.querySelector(".schematic-svg"), zoom, (value) => {
    zoom = value;
  });

  container.querySelectorAll("[data-sheet-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sheetIndex = Number(btn.dataset.sheetIdx);
      renderSchematicView(container, design);
    });
  });

  const inspector = container.querySelector("#deviceInspector");
  container.querySelectorAll(".sch-device").forEach((el) => {
    el.addEventListener("click", () => {
      inspector.innerHTML = html`<b class="mono">${el.getAttribute("data-device") || ""}</b> ${el.getAttribute("data-desc") || ""}`;
    });
  });
}
