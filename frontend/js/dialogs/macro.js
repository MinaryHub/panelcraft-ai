/** Add or edit a company EPLAN macro. */

import { api } from "../api.js";
import { html, openDialog } from "../dom.js";
import { loadTypeName, tr } from "../i18n.js";
import { field, select } from "../ui.js";

const LOAD_TYPES = ["motor_inv", "motor_dol", "servo", "heater", "solenoid_group", "sensor_group", "safety_circuit"];
const VIEWS = ["Multi-line", "Single-line", "Panel layout", "Overview"];
const DEFAULT_PLACEHOLDERS = {
  "<DeviceTag>": "{iec_device_tag}",
  "<MCCB_Part>": "{breaker_part}",
  "<MCCB_Rating_A>": "{breaker_rating_a}",
  "<Drive_or_MC>": "{drive_or_mc}",
  "<Wire_SQ>": "{wire_sq}",
  "<Wire_AWG>": "{wire_awg}",
};
const VALUES = "{tag} {name} {iec_device_tag} {breaker_tag} {breaker_part} {breaker_rating_a} {breaker_icu_ka} {switch_tag} {drive_or_mc} {wire_sq} {wire_awg} {rated_current_a}";

/** One "name = value" pair per line. */
function parsePlaceholders(text) {
  const pairs = {};
  for (const line of text.split("\n").filter((l) => l.trim())) {
    const at = line.indexOf("=");
    if (at < 1) throw new Error(tr(`Placeholder without "=": ${line}`, `"="가 없는 플레이스홀더입니다: ${line}`));
    pairs[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return pairs;
}

export function openMacroDialog(tenantId, macro, save) {
  const placeholders = Object.entries(macro?.placeholder_vars || DEFAULT_PLACEHOLDERS).map((pair) => pair.join(" = ")).join("\n");
  const input = (name, placeholder = "") =>
    html`<input class="input" name="${name}" value="${macro?.[name]}" placeholder="${placeholder}" maxlength="200" required />`;
  openDialog({
    title: macro ? tr(`Edit macro ${macro.macro_code}`, `매크로 ${macro.macro_code} 편집`) : tr("Add company macro", "사내 매크로 등록"),
    submit: tr("Save", "저장"),
    cancel: tr("Cancel", "취소"),
    body: html`
      <div class="grid-2">
        ${field(tr("Code", "코드"), input("macro_code", "STD-VFD-01"))}
        ${field(tr("Name", "이름"), input("name", tr("Company VFD circuit", "사내 표준 인버터 회로")))}
        ${field(tr("Load type", "부하 종류"), select(html`name="target_load_type"`, LOAD_TYPES.map((t) => [t, loadTypeName(t)]), macro?.target_load_type))}
        ${field(tr("Macro file in EPLAN", "EPLAN 매크로 파일"), input("eplan_file", "$(MD_MACROS)\\Company\\VFD_3P.ema"))}
        ${field(tr("Variant", "변형"), select(html`name="variant"`, [..."ABCDEFGHIJKLMNOP"].map((v) => [v, v]), macro?.variant))}
        ${field(tr("Representation type", "표현 유형"), select(html`name="representation_type"`, VIEWS.map((v) => [v, v]), macro?.representation_type))}
      </div>
      ${field(tr("Placeholders", "플레이스홀더"), html`<textarea class="input mono" name="placeholders" rows="6">${placeholders}</textarea>`,
        html`${tr("One per line. Available values:", "한 줄에 하나씩 입력합니다. 사용할 수 있는 값:")} <span class="mono">${VALUES}</span>`)}`,
    onSubmit: async ({ value }) => {
      const body = { id: macro?.id, tenant_id: tenantId, description: macro?.description || "", placeholder_vars: parsePlaceholders(value("placeholders")) };
      for (const name of ["macro_code", "name", "target_load_type", "eplan_file", "variant", "representation_type"]) body[name] = value(name);
      return Boolean(await save(() => api.saveCompanyMacro(body), "companyMacros", tr("Macro saved.", "매크로를 저장했습니다.")));
    },
  });
}
