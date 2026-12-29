/** Step 5: mounting plate with drag and drop, wire lengths and component positions. */

import { api } from "../api.js";
import { confirmDialog, html, mount, on, onEdit, toast, trustedSvg } from "../dom.js";
import { getLang, tr, won } from "../i18n.js";
import { badge, bindZoom, exportButton, panel, showDevice, table, zoomButtons } from "../ui.js";
import { can, changeProject, refresh } from "../workspace.js";

const GRID_MM = 10;
const NUDGE_PAUSE_MS = 600;
const view = { zoom: 1 };
let thermal = false;
let nudge = null; // the component that the arrow keys move: { tag, x, y, timer }

const zoneName = (zone) =>
  ({ POWER: tr("Power", "강전"), DRIVE: tr("Drives", "드라이브"), CONTROL: tr("Control", "제어"), TERMINAL: tr("Terminals", "단자대") })[zone];

async function move(tag, x, y) {
  const design = await changeProject((id) => api.moveComponents(id, { [tag]: { x_mm: x, y_mm: y } }));
  if (!design) return;
  const problems = design.panel_layout.layout_issues.filter((i) => i.targets.includes(tag));
  if (problems.length) toast(problems.map((i) => (getLang() === "ko" ? i.message_ko : i.message)).join("\n"), { type: "error" });
}

/**
 * Drag a component in steps of the grid, or move it with the arrow keys. Escape or a lost pointer puts a dragged
 * component back.
 */
function enableMoving(svg, inspector) {
  const plate = Object.fromEntries(Object.entries(svg.dataset).map(([key, value]) => [key, Number(value)]));
  let drag = null;

  const toDrawing = (evt) => new DOMPoint(evt.clientX, evt.clientY).matrixTransform(svg.getScreenCTM().inverse());
  const place = (el, x, y) => {
    const left = plate.marginLeft + (plate.plateOffX + x) * plate.scale;
    const top = plate.marginTop + (plate.plateOffY + y) * plate.scale;
    el.setAttribute("transform", `translate(${left.toFixed(1)},${top.toFixed(1)})`);
  };
  const limits = (el) => ({ maxX: Math.max(0, plate.plateW - Number(el.dataset.wMm)), maxY: Math.max(0, plate.plateH - Number(el.dataset.hMm)) });
  const say = (tag, x, y) => {
    inspector.textContent = `${tag}: X ${x} mm, Y ${y} mm`;
  };
  const snap = (value, max) => Math.min(max, Math.max(0, Math.round(value / GRID_MM) * GRID_MM));

  on(svg, "pointerdown", ".layout-comp", (el, evt) => {
    if (evt.button !== 0 || drag) return; // a second finger does not take over
    evt.preventDefault();
    el.setPointerCapture(evt.pointerId);
    const x = Number(el.dataset.xMm);
    const y = Number(el.dataset.yMm);
    drag = {
      el, pointer: evt.pointerId, start: toDrawing(evt), fromX: x, fromY: y, x, y,
      ...limits(el),
    };
  });
  svg.addEventListener("pointermove", (evt) => {
    if (drag?.pointer !== evt.pointerId) return;
    const point = toDrawing(evt);
    drag.x = snap(drag.fromX + (point.x - drag.start.x) / plate.scale, drag.maxX);
    drag.y = snap(drag.fromY + (point.y - drag.start.y) / plate.scale, drag.maxY);
    if (Math.hypot(point.x - drag.start.x, point.y - drag.start.y) < 3) [drag.x, drag.y] = [drag.fromX, drag.fromY];
    place(drag.el, drag.x, drag.y);
    say(drag.el.dataset.device, drag.x, drag.y);
  });
  const cancel = () => {
    if (drag) place(drag.el, drag.fromX, drag.fromY);
    drag = null;
  };
  svg.addEventListener("pointercancel", (evt) => drag?.pointer === evt.pointerId && cancel());
  svg.addEventListener("keydown", (evt) => evt.key === "Escape" && cancel());
  svg.addEventListener("pointerup", (evt) => {
    if (drag?.pointer !== evt.pointerId) return;
    const { el, x, y, fromX, fromY } = drag;
    drag = null;
    el.focus({ preventScroll: true });
    if (x === fromX && y === fromY) showDevice(inspector, el);
    else move(el.dataset.device, x, y);
  });

  // The picture is announced as a group, because its components can be reached one by one.
  svg.setAttribute("role", "group");
  for (const el of svg.querySelectorAll(".layout-comp")) {
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "button");
    el.setAttribute("aria-label", `${el.dataset.device} ${el.dataset.desc}`);
  }
  on(svg, "keydown", ".layout-comp", (el, evt) => {
    const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[evt.key] || [];
    if (dx === undefined || drag || evt.altKey || evt.ctrlKey || evt.metaKey) return;
    evt.preventDefault();
    const tag = el.dataset.device;
    const from = nudge?.tag === tag ? nudge : { x: Number(el.dataset.xMm), y: Number(el.dataset.yMm) };
    const { maxX, maxY } = limits(el);
    const distance = evt.shiftKey ? 5 * GRID_MM : GRID_MM;
    if (nudge?.tag === tag) clearTimeout(nudge.timer);
    nudge = { tag, x: snap(from.x + dx * distance, maxX), y: snap(from.y + dy * distance, maxY) };
    place(el, nudge.x, nudge.y);
    say(tag, nudge.x, nudge.y);
    const { x, y } = nudge;
    nudge.timer = setTimeout(() => {
      nudge = null;
      move(tag, x, y);
    }, NUDGE_PAUSE_MS);
  });
  // The drawing was rendered again while the keys are still in use.
  const moving = nudge && svg.querySelector(`[data-device="${CSS.escape(nudge.tag)}"]`);
  if (moving) place(moving, nudge.x, nudge.y);
}

function componentRow(c, plate, editable) {
  const position = (axis, max) => html`
    <input class="input-inline num" type="number" data-tag="${c.tag}" data-axis="${axis}" data-key="pos-${c.tag}-${axis}" min="0" max="${max}" step="any"
      value="${Math.round(c[axis] * 10) / 10}" aria-label="${c.tag} ${axis[0].toUpperCase()} (mm)" required ${!editable && "disabled"} />`;
  return [
    c.tag, zoneName(c.zone), c.label, c.part_number, position("x_mm", plate.plate_w_mm), position("y_mm", plate.plate_h_mm),
    `${c.w_mm} × ${c.h_mm} × ${c.d_mm}`, c.clearance_mm ? `${c.clearance_mm} mm` : "–", `${c.heat_w} W`,
  ];
}

export function renderLayout(container, design) {
  const { project, panel_layout: layout, power_summary: s } = design;
  const editable = can("edit_project");
  const korean = getLang() === "ko";
  const moved = Object.keys(project.layout_overrides).length;

  const focused = container.contains(document.activeElement) && document.activeElement.closest(".layout-comp")?.dataset.device;

  const root = mount(container, html`
    ${panel({
      title: tr("Mounting plate", "중판 배치"),
      subtitle: tr(
        `Enclosure ${s.enclosure_size_mm} · plate ${layout.plate_w_mm} × ${layout.plate_h_mm} mm · ${layout.utilization_pct} % used`,
        `외함 ${s.enclosure_size_mm} · 중판 ${layout.plate_w_mm} × ${layout.plate_h_mm} mm · 점유율 ${layout.utilization_pct} %`,
      ),
      actions: html`
        <span class="btn-group" role="group" aria-label="${tr("Display", "표시")}">
          <button type="button" class="btn btn-secondary btn-sm" data-thermal="" aria-pressed="${!thermal}">${tr("Zones", "구역")}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-thermal="1" aria-pressed="${thermal}">${tr("Heat", "발열")}</button>
        </span>
        ${zoomButtons(view.zoom)}
        ${editable && moved > 0 && html`<button type="button" class="btn btn-secondary btn-sm" data-action="reset">${tr("Automatic layout", "자동 배치로 되돌리기")}</button>`}
        ${exportButton("layout_svg", "SVG", { params: thermal ? { thermal: true } : {} })}
        ${exportButton("layout_dxf", "DXF 1:1", { primary: true })}`,
      body: html`
        ${layout.layout_issues.length
          ? html`<ul class="issues">${layout.layout_issues.map((i) => html`<li>${badge(i.severity, i.code)} ${korean ? i.message_ko : i.message}</li>`)}</ul>`
          : html`<p class="ok-line">✓ ${tr("No collisions. Plate limits and clearances are kept.", "충돌이 없고 중판 경계와 이격거리를 만족합니다.")}</p>`}
        <p class="inspector" id="layoutDevice" aria-live="polite">${editable
          ? tr("Drag a component, move it with the arrow keys, or enter its position in the table below.", "기기를 끌거나 화살표 키로 옮기세요. 아래 표에 좌표를 입력해도 됩니다.")
          : tr("Select a component to see its data.", "기기를 선택하면 정보를 표시합니다.")}</p>
        <div class="drawing" data-scroll="plate" tabindex="0">${trustedSvg(thermal ? layout.svg_thermal : layout.svg)}</div>`,
    })}
    ${panel({
      title: tr("Components", "배치 기기"),
      subtitle: tr("Position of the upper left corner. Dimensions follow the manufacturers' data, some are typical values; check them against the data sheets.", "좌상단 기준 좌표입니다. 외형 치수는 제조사 자료 기준이며 일부는 대표값입니다. 제작 전에 데이터시트로 확인하세요."),
      content: table(
        [
          [tr("Tag", "태그"), "mono"], tr("Zone", "구역"), tr("Component", "기기"), [tr("Part number", "품번"), "mono"], ["X (mm)", "num"], ["Y (mm)", "num"],
          ["W × H × D (mm)", "num"], [tr("Clearance", "이격"), "num"], [tr("Heat", "발열"), "num"],
        ],
        layout.components.map((c) => componentRow(c, layout, editable)),
        { scroll: "components" },
      ),
    })}
    ${panel({
      title: tr(`Internal wiring (${layout.total_panel_wire_m} m)`, `반 내부 배선 (${layout.total_panel_wire_m} m)`),
      subtitle: tr("Estimated along the wire ducts, with an allowance for the ends. Included in the bill of materials.", "배선 덕트 경로에 단말 여유를 더한 추정값이며 BOM에 반영됩니다."),
      content: table(
        [tr("Wire", "전선"), tr("Purpose", "용도"), [tr("Conductors", "가닥 수"), "num"], [tr("Length", "길이"), "num"], [tr("Price per m", "m당 단가"), "num"], [tr("Total", "금액"), "num"]],
        layout.wire_length_summary.map((w) => [
          `${w.wire_sq} SQ (${w.wire_awg})`, w.purpose, w.route_count, `${w.total_length_m} m`, won(w.unit_price_per_m_krw), won(w.total_price_krw),
        ]),
      ),
    })}`);

  const svg = root.querySelector(".drawing svg");
  const inspector = root.querySelector("#layoutDevice");
  bindZoom(root, view);
  if (editable) {
    svg.classList.add("editable");
    enableMoving(svg, inspector);
    if (focused) svg.querySelector(`[data-device="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  } else {
    on(svg, "click", ".layout-comp", (el) => showDevice(inspector, el));
  }

  on(root, "click", "[data-thermal]", (el) => {
    thermal = Boolean(el.dataset.thermal);
    refresh();
  });
  onEdit(root, "[data-axis]", (el) => {
    const { x_mm, y_mm, tag } = layout.components.find((c) => c.tag === el.dataset.tag);
    const position = { x_mm, y_mm, [el.dataset.axis]: el.valueAsNumber };
    move(tag, position.x_mm, position.y_mm);
  });
  on(root, "click", "[data-action=reset]", async () => {
    const sure = await confirmDialog({
      title: tr("Return to the automatic layout?", "자동 배치로 되돌릴까요?"),
      message: tr(`The positions of ${moved} moved components will be lost.`, `직접 옮긴 기기 ${moved}개의 위치가 사라집니다.`),
      confirm: tr("Reset", "되돌리기"), cancel: tr("Cancel", "취소"), danger: true,
    });
    if (sure) changeProject((id) => api.resetLayout(id));
  });
}
