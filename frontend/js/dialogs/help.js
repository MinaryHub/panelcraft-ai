/** Keyboard shortcuts. */

import { html, openDialog } from "../dom.js";
import { tr } from "../i18n.js";
import { facts } from "../ui.js";

const keys = (...names) => html`${names.map((name, i) => html`${i > 0 && " + "}<kbd>${name}</kbd>`)}`;

export function openShortcuts() {
  const ctrl = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";
  openDialog({
    title: tr("Keyboard shortcuts", "단축키"),
    cancel: tr("Close", "닫기"),
    body: facts([
      [tr("Open a design step", "설계 단계 열기"), html`${keys("Alt", "1")} … ${keys("Alt", "7")}`],
      [tr("Save", "저장"), keys(ctrl, "S")],
      [tr("Undo", "실행 취소"), keys(ctrl, "Z")],
      [tr("Redo", "다시 실행"), keys(ctrl, "Shift", "Z")],
      [tr("Next / previous row of a table", "표의 다음 / 이전 행"), html`${keys("Enter")} / ${keys("Shift", "Enter")}`],
      [tr("Move the selected component by 10 mm / 50 mm", "선택한 기기 10 mm / 50 mm 이동"), html`${keys("←↑↓→")} / ${keys("Shift", "←↑↓→")}`],
      [tr("Zoom a drawing", "도면 확대·축소"), html`${keys(ctrl)} + ${tr("mouse wheel", "마우스 휠")}`],
      [tr("Show this list", "이 목록 보기"), keys("?")],
    ]),
  });
}
