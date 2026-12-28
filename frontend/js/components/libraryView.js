/** Company parts and EPLAN macros: shared by every project of the organization. */

import { api } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html } from "../html.js";
import { t, tr } from "../i18n.js";
import { bindPhotos, fetchMakerPhotos, importPhotos, photoCell } from "../photos.js";
import { fold, startCards, won } from "../ui.js";

const LOAD_TYPES = ["motor_inv", "motor_dol", "servo", "heater", "solenoid_group", "sensor_group", "safety_circuit"];

const CATEGORY = () => ({
  MCCB: tr("Breaker", "차단기"),
  MC: tr("Contactor", "전자접촉기"),
  INVERTER: tr("Inverter", "인버터"),
  SERVO: tr("Servo", "서보"),
  SMPS: tr("24V supply", "24V 전원"),
  TRANSFORMER: tr("Transformer", "변압기"),
});
const RATING_UNIT = { INVERTER: "kW", SERVO: "kW", TRANSFORMER: "kVA" };

export async function renderLibraryView(container, { project, tenantId, canEdit, onReload, showToast, showNotice }) {
  const [parts, macros] = await Promise.all([api.listCustomCatalog(tenantId), api.listCustomMacros(tenantId)]);
  const category = CATEGORY();

  const partsHtml = parts.length
    ? html`
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>${tr("Photo", "사진")}</th>
              <th>${tr("Kind", "종류")}</th>
              <th>${tr("Maker", "제조사")}</th>
              <th>${tr("Part number", "형번")}</th>
              <th class="num">${tr("Rating", "정격")}</th>
              <th>${tr("Specification", "사양")}</th>
              <th class="num">${tr("Price", "단가")}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${parts.map(
              (it, index) => html`
              <tr>
                ${photoCell(it, index, canEdit)}
                <td>${category[it.category] || it.category}</td>
                <td>${it.manufacturer}</td>
                <td class="mono"><b>${it.part_number}</b></td>
                <td class="num">${it.rated_value} ${RATING_UNIT[it.category] || "A"}${it.icu_ka ? ` · Icu ${it.icu_ka} kA` : ""}</td>
                <td>${it.spec}</td>
                <td class="num">${it.unit_price_krw > 0 ? won(it.unit_price_krw) : html`<span class="text-err">${tr("none", "없음")}</span>`}</td>
                <td>${canEdit ? html`<button class="btn btn-danger-ghost" data-del-cat="${it.id}" type="button">${t("btnDelete")}</button>` : ""}</td>
              </tr>`
            )}
          </tbody>
        </table>
      </div>`
    : html`
      <div class="panel-body">
        ${!canEdit ? html`<p class="lead">${tr("No company parts yet.", "등록한 사내 부품이 없습니다.")}</p>` : startCards([
          { action: ["act", "import"], title: tr("Import your parts list", "사내 부품 목록 가져오기"), text: tr("Excel or CSV with part numbers, ratings and prices", "형번·정격·단가가 있는 엑셀 또는 CSV") },
          { action: ["act", "template"], title: tr("Download the template", "양식 내려받기"), text: tr("Fill it in and import it here", "채운 뒤 여기서 가져오세요") },
        ])}
      </div>`;

  const macrosHtml = html`
    ${
      macros.length
        ? html`
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>${tr("Load type", "부하 종류")}</th><th>${tr("Code", "코드")}</th><th>${tr("Macro file", "매크로 파일")}</th><th>Variant</th><th>${tr("Name", "이름")}</th><th></th></tr></thead>
            <tbody>
              ${macros.map(
                (m) => html`
                <tr>
                  <td>${t(`lt_${m.target_load_type}`)}</td>
                  <td class="mono"><b>${m.macro_code}</b></td>
                  <td class="mono">${m.eplan_file}</td>
                  <td>${m.variant}</td>
                  <td>${m.name}</td>
                  <td style="white-space:nowrap">
                    ${project ? html`<a class="btn btn-secondary btn-sm" href="${api.exportEmaUrl(project.id, m.eplan_file)}">.ema</a>` : ""}
                    ${canEdit ? html`<button class="btn btn-danger-ghost" data-del-macro="${m.id}" type="button">${t("btnDelete")}</button>` : ""}
                  </td>
                </tr>`
              )}
            </tbody>
          </table>
        </div>`
        : html`<p class="sub-text" style="margin:0">${tr("Without an entry the standard macro names are used in the EPLAN export.", "등록하지 않으면 EPLAN 출력에 기본 매크로 이름을 씁니다.")}</p>`
    }
    ${canEdit ? html`<button class="btn btn-secondary btn-sm" data-act="add-macro" type="button" style="margin-top:14px">${tr("+ Assign a macro", "+ 매크로 연결")}</button>` : ""}`;

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${tr("Company parts", "사내 부품")} <span class="text-muted">${parts.length || ""}</span></h2>
            <p class="panel-subtitle">${tr("Selected before the built-in parts, in every project of the organization.", "조직의 모든 프로젝트에서 내장 부품보다 먼저 선정합니다.")}</p>
          </div>
          ${
            parts.length && canEdit
              ? html`
              <div class="btn-row">
                <button class="btn btn-danger-ghost" data-act="clear" type="button">${tr("Delete all", "모두 삭제")}</button>
                ${parts.some((p) => !p.photo_id) ? html`<button class="btn btn-secondary btn-sm" data-act="maker-photos" type="button">${tr("Fill in makers' photos", "제조사 사진 채우기")}</button>` : ""}
                <button class="btn btn-secondary btn-sm" data-act="photos" type="button">${tr("Add photos", "사진 여러 장 넣기")}</button>
                <a class="btn btn-secondary btn-sm" href="${api.templateUrl("catalog_csv")}">${tr("Template", "양식")}</a>
                <button class="btn btn-primary btn-sm" data-act="import" type="button">${tr("Import Excel", "엑셀 가져오기")}</button>
              </div>`
              : ""
          }
        </div>
        ${partsHtml}
      </div>
      ${fold("macros", tr("EPLAN macros", "EPLAN 매크로 연결"), macros.length ? tr(`${macros.length} assigned`, `${macros.length}건 등록`) : tr("Only if you use EPLAN", "EPLAN을 쓸 때만 필요"), macrosHtml)}
      <a href="${api.templateUrl("catalog_csv")}" data-template hidden></a>
    </div>`;

  const on = (selector, handler) => container.querySelectorAll(selector).forEach((el) => el.addEventListener("click", () => handler(el)));
  /** Run a change, then show the new state; selections in the open project may change with it. */
  const change = async (action, message = "") => {
    try {
      await action();
      await onReload();
      if (message) showToast(message);
    } catch (err) {
      showToast(err.message);
    }
  };

  const photoCtx = { tenantId, canEdit, onReload, showToast, showNotice };
  bindPhotos(container, parts, photoCtx);
  on('[data-act="maker-photos"]', (el) => fetchMakerPhotos(parts, photoCtx, el).catch((err) => showToast(err.message)));
  on('[data-act="photos"]', () => importPhotos(parts, photoCtx).catch((err) => showToast(err.message)));

  on('[data-act="template"]', () => container.querySelector("[data-template]").click());

  on('[data-act="import"]', async () => {
    const res = await askForm({
      title: tr("Import company parts", "사내 부품 가져오기"),
      extra: html`<a href="${api.templateUrl("catalog_csv")}">${tr("Download the template (.csv)", "양식 내려받기 (.csv)")}</a>`,
      fields: [{ name: "file", label: tr("Excel or CSV file", "엑셀 또는 CSV 파일"), type: "file", accept: ".xlsx,.csv", required: true }],
      submitLabel: tr("Import", "가져오기"),
      onSubmit: (v) => api.importCatalogFile(v.file, tenantId),
    });
    if (!res) return;
    await onReload();
    showToast(tr(`${res.imported_count} parts imported.`, `부품 ${res.imported_count}건을 가져왔습니다.`));
    showNotice(tr("Check these items of the file", "파일에서 확인할 항목"), res.warnings);
  });

  on('[data-act="clear"]', async () => {
    const ok = await askConfirm(
      tr("Delete all company parts?", "사내 부품을 모두 삭제할까요?"),
      tr(`${parts.length} parts used by the whole organization are deleted. Selections in every project may change.`, `조직 전체가 쓰는 부품 ${parts.length}건이 삭제되고, 모든 프로젝트의 선정 결과가 바뀔 수 있습니다.`),
      t("btnDelete")
    );
    if (ok) await change(() => api.deleteCustomCatalogItem("__ALL__", tenantId), tr("Deleted.", "삭제했습니다."));
  });

  on("[data-del-cat]", (btn) => change(() => api.deleteCustomCatalogItem(btn.dataset.delCat)));
  on("[data-del-macro]", (btn) => change(() => api.deleteCustomMacro(btn.dataset.delMacro)));

  on('[data-act="add-macro"]', async () => {
    const saved = await askForm({
      title: tr("Assign an EPLAN macro", "EPLAN 매크로 연결"),
      fields: [
        { name: "target_load_type", label: tr("For this load type", "적용할 부하 종류"), options: LOAD_TYPES.map((k) => [k, t(`lt_${k}`)]) },
        { name: "eplan_file", label: tr("Macro file (.ema path in EPLAN)", "매크로 파일 (EPLAN의 .ema 경로)"), value: "$(MD_MACROS)\\", required: true },
        { name: "variant", label: "Variant", options: ["A", "B", "C", "D", "E", "F"].map((v) => [v, v]) },
        { name: "macro_code", label: tr("Code", "코드"), required: true },
        { name: "name", label: tr("Name (optional)", "이름 (선택)") },
      ],
      submitLabel: t("btnSave"),
      onSubmit: (v) =>
        api.saveCustomMacro({
          tenant_id: tenantId,
          macro_code: v.macro_code.trim(),
          eplan_file: v.eplan_file.trim(),
          variant: v.variant,
          representation_type: "Multi-line",
          target_load_type: v.target_load_type,
          name: v.name.trim() || `${v.macro_code.trim()} (${v.target_load_type})`,
          description: `Company template mapped to ${v.target_load_type}`,
          placeholder_vars: { "<DeviceTag>": "{iec_device_tag}", "<MCCB_Part>": "{breaker_part}", "<Drive_or_MC>": "{drive_or_mc}", "<Wire_SQ>": "{wire_sq}" },
        }),
    });
    if (saved) await onReload();
  });
}
