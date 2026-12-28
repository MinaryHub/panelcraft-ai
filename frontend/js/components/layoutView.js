/** Step 5: panel layout with movable parts. */

import { api } from "../api.js";
import { html, raw } from "../html.js";
import { tr } from "../i18n.js";
import { bindZoom, fold, won, zoomButtons } from "../ui.js";

let thermalMode = false;
let zoom = 1;

export function renderLayoutView(container, design, ctx) {
  const { onServerChange, onReload, showToast, canEdit } = ctx;
  const { project, panel_layout: layout } = design;
  const moved = Object.keys(project.layout_overrides || {}).length;
  const issues = layout.layout_issues;
  const zones = {
    POWER: tr("Power", "강전 · 차단기"),
    DRIVE: tr("Drives", "인버터 · 서보"),
    CONTROL: tr("Control, PLC", "제어 · PLC"),
    TERMINAL: tr("Terminals", "단자대"),
  };
  const mode = (id, on, text) => html`<button id="${id}" class="sheet-tab ${on ? "active" : ""}" type="button">${text}</button>`;

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${tr("Enclosure", "외함")} ${layout.enclosure_w_mm}×${layout.enclosure_h_mm}×${layout.enclosure_d_mm} mm</h2>
            <p class="panel-subtitle">${tr(`Plate ${layout.plate_w_mm}×${layout.plate_h_mm} mm, ${layout.utilization_pct}% used`, `중판 ${layout.plate_w_mm}×${layout.plate_h_mm} mm, ${layout.utilization_pct}% 사용`)}</p>
          </div>
          <div class="btn-row">
            <div class="sheet-tabs">
              ${mode("btnModeStandard", !thermalMode, tr("Layout", "배치"))}
              ${mode("btnModeThermal", thermalMode, tr("Heat", "발열"))}
            </div>
            ${zoomButtons(zoom)}
            ${moved && canEdit ? html`<button id="btnResetLayout" class="btn btn-secondary btn-sm" type="button">${tr("Back to automatic", "자동 배치로 되돌리기")}</button>` : ""}
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "layout_svg", { thermal: thermalMode ? "true" : null })}">SVG</a>
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "layout_dxf")}">DXF 1:1</a>
          </div>
        </div>
        <div class="panel-body stack-gap">
          ${issues.map(
            (x) => html`<div class="rule-row ${x.severity}"><div><b>${x.targets.join(" ↔ ")}</b> ${x.message}</div></div>`
          )}
          <div class="info-box" id="layoutInspector">${
            issues.length ? "" : html`<b class="text-ok">${tr("No collisions.", "겹치는 부품 없음.")}</b> `
          }${canEdit ? tr("Drag a part to move it. Click it to see what it is.", "부품을 끌어서 옮기고, 누르면 설명이 나옵니다.") : tr("Click a part to see what it is.", "부품을 누르면 설명이 나옵니다.")}</div>
          <div class="schematic-stage">${raw(thermalMode ? layout.svg_thermal : layout.svg)}</div>
        </div>
      </div>

      ${fold(
        "wires",
        tr("Wires inside the panel", "반 내부 전선"),
        tr(`${layout.total_panel_wire_m} m, included in the parts list`, `총 ${layout.total_panel_wire_m} m, 부품표에 포함`),
        html`
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Size", "굵기")}</th>
                  <th>${tr("Use", "용도")}</th>
                  <th class="num">${tr("Wires", "가닥")}</th>
                  <th class="num">${tr("Length", "길이")}</th>
                  <th class="num">${tr("Price", "단가")}</th>
                  <th class="num">${tr("Total", "금액")}</th>
                </tr>
              </thead>
              <tbody>
                ${layout.wire_length_summary.map(
                  (w) => html`
                  <tr>
                    <td><b>${w.wire_sq} SQ</b> (${w.wire_awg})</td>
                    <td>${w.purpose}</td>
                    <td class="num">${w.route_count}</td>
                    <td class="num"><b>${w.total_length_m} m</b></td>
                    <td class="num">${won(w.unit_price_per_m_krw)}/m</td>
                    <td class="num">${won(w.total_price_krw)}</td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}

      ${fold(
        "positions",
        tr("Positions and sizes", "부품 위치 · 크기"),
        tr(`${layout.components.length} parts`, `부품 ${layout.components.length}개`),
        html`
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Tag", "태그")}</th>
                  <th>${tr("Area", "구역")}</th>
                  <th>${tr("Part", "부품")}</th>
                  <th>${tr("Part number", "형번")}</th>
                  <th class="num">X, Y (mm)</th>
                  <th class="num">${tr("W×H×D (mm)", "폭×높이×깊이 (mm)")}</th>
                  <th class="num">${tr("Clearance", "이격")}</th>
                  <th class="num">${tr("Heat", "발열")}</th>
                </tr>
              </thead>
              <tbody>
                ${layout.components.map(
                  (c) => html`
                  <tr>
                    <td class="mono"><b>${c.tag}</b></td>
                    <td>${zones[c.zone] || c.zone}</td>
                    <td>${c.label}</td>
                    <td class="mono">${c.part_number}</td>
                    <td class="num">${Math.round(c.x_mm)}, ${Math.round(c.y_mm)}</td>
                    <td class="num">${Math.round(c.w_mm)}×${Math.round(c.h_mm)}×${Math.round(c.d_mm)}</td>
                    <td class="num">${c.clearance_mm > 0 ? `${Math.round(c.clearance_mm)} mm` : "-"}</td>
                    <td class="num">${c.heat_w} W</td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}
    </div>`;

  const svg = container.querySelector(".interactive-layout-svg");
  const inspector = container.querySelector("#layoutInspector");

  bindZoom(container, svg, zoom, (value) => {
    zoom = value;
  });

  for (const [id, on] of [["btnModeStandard", false], ["btnModeThermal", true]]) {
    container.querySelector(`#${id}`).addEventListener("click", () => {
      thermalMode = on;
      renderLayoutView(container, design, ctx);
    });
  }

  container.querySelector("#btnResetLayout")?.addEventListener("click", async () => {
    try {
      await onServerChange(() => api.resetLayoutPositions(project.id));
      showToast(tr("Back to the automatic layout.", "자동 배치로 되돌렸습니다."));
    } catch (err) {
      showToast(err.message);
    }
  });

  // --- Moving parts: 10 mm grid; the server checks collisions and recalculates the wires ---

  if (svg) {
    const scale = parseFloat(svg.dataset.scale || "0.35");
    const marginLeft = parseFloat(svg.dataset.marginLeft || "80");
    const marginTop = parseFloat(svg.dataset.marginTop || "58");
    const plateOffX = parseFloat(svg.dataset.plateOffX || "50");
    const plateOffY = parseFloat(svg.dataset.plateOffY || "70");
    const plateW = parseFloat(svg.dataset.plateW || "1000");
    const plateH = parseFloat(svg.dataset.plateH || "1600");

    let dragState = null;

    const clientToSvgPt = (evt) => {
      const pt = svg.createSVGPoint();
      pt.x = evt.clientX;
      pt.y = evt.clientY;
      const ctm = svg.getScreenCTM();
      return ctm ? pt.matrixTransform(ctm.inverse()) : { x: 0, y: 0 };
    };

    svg.querySelectorAll(".layout-comp").forEach((el) => {
      el.style.cursor = canEdit ? "grab" : "pointer";

      el.addEventListener("pointerdown", (evt) => {
        if (evt.button !== 0) return;
        evt.preventDefault();
        el.setPointerCapture(evt.pointerId);
        if (canEdit) el.style.cursor = "grabbing";
        const startPt = clientToSvgPt(evt);
        const origX = parseFloat(el.dataset.xMm || "0");
        const origY = parseFloat(el.dataset.yMm || "0");
        const wMm = parseFloat(el.dataset.wMm || "80");
        const hMm = parseFloat(el.dataset.hMm || "80");
        dragState = {
          el,
          tag: el.getAttribute("data-device") || "",
          desc: el.getAttribute("data-desc") || "",
          startSvgX: startPt.x,
          startSvgY: startPt.y,
          origX,
          origY,
          curX: origX,
          curY: origY,
          wMm,
          hMm,
          moved: false,
        };
      });

      el.addEventListener("pointermove", (evt) => {
        if (!canEdit || !dragState || dragState.el !== el) return;
        const pt = clientToSvgPt(evt);
        const dxMm = (pt.x - dragState.startSvgX) / scale;
        const dyMm = (pt.y - dragState.startSvgY) / scale;
        if (Math.abs(dxMm) > 3 || Math.abs(dyMm) > 3) dragState.moved = true;

        // 10mm grid snap clamped loosely inside plate area
        const nextX = Math.max(0, Math.min(plateW - dragState.wMm + 40, Math.round((dragState.origX + dxMm) / 10) * 10));
        const nextY = Math.max(0, Math.min(plateH - dragState.hMm + 40, Math.round((dragState.origY + dyMm) / 10) * 10));
        dragState.curX = nextX;
        dragState.curY = nextY;

        const svgX = marginLeft + (plateOffX + nextX) * scale;
        const svgY = marginTop + (plateOffY + nextY) * scale;
        el.setAttribute("transform", `translate(${svgX.toFixed(1)},${svgY.toFixed(1)})`);
        inspector.innerHTML = html`<b class="mono">${dragState.tag}</b> → ${nextX}, ${nextY} mm`;
      });

      el.addEventListener("pointerup", async (evt) => {
        if (!dragState || dragState.el !== el) return;
        el.style.cursor = canEdit ? "grab" : "pointer";
        try {
          el.releasePointerCapture(evt.pointerId);
        } catch {
          // ignore
        }
        const finished = dragState;
        dragState = null;

        if (!finished.moved) {
          inspector.innerHTML = html`<b class="mono">${finished.tag}</b> ${finished.desc}`;
          return;
        }

        try {
          const updated = await onServerChange(() =>
            api.saveLayoutPositions(project.id, { [finished.tag]: { x_mm: finished.curX, y_mm: finished.curY } })
          );
          const { layout_issues: found, total_panel_wire_m: wire } = updated.panel_layout;
          const collisions = found.filter((x) => x.severity === "ERROR").length;
          showToast(
            collisions
              ? tr(`${finished.tag} moved, but ${collisions} parts collide.`, `${finished.tag} 이동함. 부품이 ${collisions}곳에서 겹칩니다.`)
              : tr(`${finished.tag} moved. Wire length ${wire} m.`, `${finished.tag} 이동함. 전선 길이 ${wire} m.`)
          );
        } catch (err) {
          showToast(err.message);
          await onReload();
        }
      });
    });
  }
}
