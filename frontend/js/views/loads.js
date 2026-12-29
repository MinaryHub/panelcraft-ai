/** Step 1: panel settings, load list, imports and circuit macros. */

import { api } from "../api.js";
import { confirmDialog, html, mount, on, onEdit, openDialog, options, saveBlob, toast } from "../dom.js";
import { getLang, loadTypeName, tr, wireSize, won } from "../i18n.js";
import { serverMessage } from "../messages.js";
import { bindPhotos, photoCell, photosOf } from "../photos.js";
import {
  DOCUMENT_LANGUAGES, POWER_SYSTEMS, STANDARDS, badge, exportButton, failed, field, loading, panel, select, supplyOf, table,
} from "../ui.js";
import { can, changeProject, editProject, invalidate, resource } from "../workspace.js";
import { openMacroDialog } from "../dialogs/macro.js";

const LOAD_TYPES = ["motor_inv", "motor_dol", "servo", "heater", "solenoid_group", "sensor_group", "safety_circuit"];
const DC_TYPES = ["solenoid_group", "sensor_group", "safety_circuit"];
const TAG_PREFIX = {
  motor_inv: "INV", motor_dol: "MTR", servo: "SRV", heater: "HTR", solenoid_group: "SOL", sensor_group: "SNS", safety_circuit: "SAFETY",
};
const DEFAULTS = {
  motor_inv: { power_kw: 1.5 },
  motor_dol: { power_kw: 1.5 },
  servo: { power_kw: 0.75, voltage: 220, phases: 1 },
  heater: { power_kw: 3, power_factor: 1, efficiency: 1 },
  solenoid_group: { quantity: 8 },
  sensor_group: { quantity: 16 },
  safety_circuit: { quantity: 2, safety_level: "PLd" },
};

// --- Changes ---

function freeTag(loads, prefix) {
  const used = new Set(loads.map((u) => u.tag.toUpperCase()));
  let number = 1;
  while (used.has(`${prefix}_${String(number).padStart(2, "0")}`)) number += 1;
  return `${prefix}_${String(number).padStart(2, "0")}`;
}

/** Electrical values that belong to a load type. */
function typeValues(type, settings) {
  const supply = DC_TYPES.includes(type) ? { voltage: 24, phases: 0, power_kw: 0 } : supplyOf(settings.power_system);
  return { load_type: type, safety_level: null, ...supply, ...DEFAULTS[type] };
}

function addLoad(type) {
  editProject((p) => {
    const tag = freeTag(p.loads, TAG_PREFIX[type]);
    p.loads.push({
      id: `u_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`,
      tag,
      name: loadTypeName(type),
      ...typeValues(type, p.settings),
    });
  });
}

function removeLoad(id) {
  let removed;
  let index;
  editProject((p) => {
    index = p.loads.findIndex((u) => u.id === id);
    if (index >= 0) [removed] = p.loads.splice(index, 1);
  }).then((design) => {
    if (!design || !removed) return;
    toast(tr(`Deleted ${removed.tag}.`, `${removed.tag}을(를) 삭제했습니다.`), {
      action: {
        label: tr("Undo", "되돌리기"),
        run: () => editProject((p) => p.loads.splice(index, 0, removed)),
      },
    });
  });
}

function editLoad(id, name, value) {
  editProject((p) => {
    const load = p.loads.find((u) => u.id === id);
    if (!load) return;
    if (name === "supply") [load.voltage, load.phases] = value.split("/").map(Number);
    else if (name === "load_type") Object.assign(load, typeValues(value, p.settings), { quantity: load.quantity });
    else load[name] = value;
    load.assumed = load.assumed.filter((field) => field !== name && !(name === "load_type" && field === "power_kw"));
  });
}

const assumedNames = () => ({ power_kw: tr("power", "용량"), quantity: tr("quantity", "수량"), cable_length_m: tr("cable length", "케이블 길이") });

const PERCENT = "io_spare_ratio";

function editSetting(name, value) {
  if (name === "name" || name === "client") {
    editProject((p) => (p[name] = value));
    return;
  }
  let converted = 0;
  editProject((p) => {
    if (name === "power_system") {
      // Loads on the old supply voltage follow the supply. Others keep their own voltage.
      const before = supplyOf(p.settings.power_system);
      const after = supplyOf(value);
      for (const load of p.loads) {
        if (load.voltage === before.voltage && load.phases === before.phases) {
          Object.assign(load, after);
          converted += 1;
        }
      }
    }
    p.settings[name] = name === PERCENT ? value / 100 : value;
  }).then((design) => {
    if (design && converted) {
      toast(tr(`${converted} loads were moved to the new supply voltage.`, `부하 ${converted}개의 전압을 새 주전원에 맞췄습니다.`));
    }
  });
}

function openLoadDetails(load) {
  const isAc = load.phases > 0;
  const ratio = (name, label, hint) =>
    field(label, html`<input class="input mono" type="number" name="${name}" min="0.11" max="1" step="0.01" value="${load[name]}" required />`, hint);
  openDialog({
    title: `${load.tag} — ${load.name}`,
    submit: tr("Save", "저장"),
    cancel: tr("Cancel", "취소"),
    body: html`
      ${isAc && html`<div class="grid-3">
        ${ratio("power_factor", tr("Power factor (cos φ)", "역률 (cos φ)"))}
        ${ratio("efficiency", tr("Efficiency", "효율"))}
        ${ratio("demand_factor", tr("Demand factor", "수용률"), tr("Share of the rated power in simultaneous use", "동시에 사용하는 정격 용량의 비율"))}
      </div>`}
      ${field(tr("Notes", "비고"), html`<textarea class="input" name="notes" rows="4" maxlength="2000">${load.notes}</textarea>`)}
      ${load.assumed.length > 0 && html`<label class="check"><input type="checkbox" name="confirmed" />
        ${tr(`The assumed values are correct: ${load.assumed.map((f) => assumedNames()[f]).join(", ")}`, `가정값이 맞습니다: ${load.assumed.map((f) => assumedNames()[f]).join(", ")}`)}</label>`}`,
    onSubmit: async ({ form, value }) => {
      const changes = { notes: value("notes") };
      if (form.elements.confirmed?.checked) changes.assumed = [];
      if (isAc) for (const name of ["power_factor", "efficiency", "demand_factor"]) changes[name] = form.elements[name].valueAsNumber;
      return Boolean(await editProject((p) => Object.assign(p.loads.find((u) => u.id === load.id) || {}, changes)));
    },
  });
}

/** Import messages can be long, so they get a dialog instead of a toast. */
function reportImport(title, warnings) {
  if (!warnings.length) {
    toast(title, { type: "success" });
    return;
  }
  openDialog({
    title,
    subtitle: tr("Please check these points.", "다음 사항을 확인하세요."),
    submit: tr("OK", "확인"),
    body: html`<ul class="notes">${warnings.map((w) => html`<li>${serverMessage(w)}</li>`)}</ul>`,
  });
}

function chosenFile(root, name) {
  const file = root.querySelector(`[name="${name}"]`).files[0];
  if (!file) toast(tr("Choose a file first.", "먼저 파일을 선택하세요."), { type: "error" });
  return file;
}

// --- Rendering ---

function settingsPanel({ project }) {
  const s = project.settings;
  const text = (name, value, max, required) =>
    html`<input class="input" data-setting="${name}" data-key="set-${name}" value="${value}" maxlength="${max}" ${required && "required"} />`;
  const number = (name, value, min, max, step = 1) =>
    html`<input class="input mono" type="number" data-setting="${name}" data-key="set-${name}" value="${value}" min="${min}" max="${max}" step="${step}" required />`;
  /** An empty field means that the value is not known. */
  const optional = (name, value, min, max) =>
    html`<input class="input mono" type="number" data-setting="${name}" data-key="set-${name}" value="${value ?? ""}" min="${min}" max="${max}" step="any" />`;
  const choice = (name, entries) => select(html`data-setting="${name}" data-key="set-${name}"`, entries, s[name]);
  return panel({
    title: tr("Panel settings", "제어반 기본 설정"),
    subtitle: tr("Every change recalculates the whole design.", "변경하면 전체 설계를 다시 계산합니다."),
    body: html`<div class="settings-grid">
      ${field(tr("Project name", "프로젝트명"), text("name", project.name, 200, true))}
      ${field(tr("Client / line", "고객사 / 라인"), text("client", project.client, 200))}
      ${field(tr("Standard", "적용 규격"), choice("standard_profile", STANDARDS))}
      ${field(tr("Supply", "주전원"), choice("power_system", POWER_SYSTEMS))}
      ${field(tr("Ambient temperature (°C)", "주위 온도 (°C)"), number("ambient_temp_c", s.ambient_temp_c, 10, 55))}
      ${field(tr("Language of the documents", "산출물 언어"), choice("document_language", DOCUMENT_LANGUAGES),
        tr("Fixed labels in drawings are always English.", "도면의 고정 표기는 항상 영문입니다."))}
    </div>
    <details class="fold fold-inline" data-fold="more-settings">
      <summary data-key="fold-more-settings">${tr("More conditions", "상세 조건")}
        <span class="muted">${tr(
          `Supply transformer ${s.supply_transformer_kva} kVA · cable ${s.feeder_length_m} m · internal ${s.max_internal_temp_c} °C · I/O spare ${Math.round(s.io_spare_ratio * 100)} %`,
          `수전 변압기 ${s.supply_transformer_kva} kVA · 인입 ${s.feeder_length_m} m · 반 내부 ${s.max_internal_temp_c} °C · I/O 예비 ${Math.round(s.io_spare_ratio * 100)} %`,
        )}</span></summary>
      <div class="settings-grid">
      ${field(tr("Max. internal temperature (°C)", "반 내부 허용 온도 (°C)"), number("max_internal_temp_c", s.max_internal_temp_c, 25, 60))}
      ${field(tr("Enclosure installation", "외함 설치 형태"), choice("enclosure_install_type", [
        ["freestanding_all_open", tr("Freestanding", "자립형 (사방 개방)")],
        ["wall_mounted", tr("Wall-mounted", "벽부형 (후면 밀착)")],
        ["bayed_side_by_side", tr("Bayed side by side", "열반형 (측면 밀착)")],
      ]))}
      ${field(tr("I/O spare (%)", "I/O 예비율 (%)"), number(PERCENT, Math.round(s.io_spare_ratio * 100), 0, 50))}
      ${field(tr("Supply transformer (kVA)", "수전 변압기 (kVA)"), number("supply_transformer_kva", s.supply_transformer_kva, 50, 5000, "any"))}
      ${field(tr("Transformer impedance (%)", "변압기 임피던스 (%)"), number("supply_impedance_pct", s.supply_impedance_pct, 2, 12, "any"))}
      ${field(tr("Incoming cable length (m)", "인입 케이블 길이 (m)"), number("feeder_length_m", s.feeder_length_m, 1, 500, "any"))}
      ${field(tr("Incoming cable size (mm²)", "인입 케이블 굵기 (mm²)"), optional("feeder_sq_mm2", s.feeder_sq_mm2, 1.5, 2000),
        tr("Only for an existing cable. Empty: the calculated size.", "이미 설치된 케이블이 있을 때만 입력합니다. 비우면 계산값을 씁니다."))}
      ${field(tr("Tested short-circuit rating (kA)", "시험·인증된 단락 정격 (kA)"), optional("declared_sccr_ka", s.declared_sccr_ka, 0.1, 200),
        tr("Only with a test or certificate. Empty: the lowest component rating.", "시험이나 인증을 받은 경우에만 입력합니다. 비우면 부품 중 가장 낮은 값을 씁니다."))}
      </div>
    </details>`,
  });
}

function loadRow(load, calc, settings) {
  const id = load.id;
  const isAc = !DC_TYPES.includes(load.load_type);
  const attributes = (name, label) => html`data-load="${id}" data-field="${name}" data-key="${id}-${name}" aria-label="${load.tag}: ${label}"`;
  const hint = (name) => load.assumed.includes(name) && html`title="${tr("Assumed, because the source did not state it. Please check.", "원문에 없어 가정한 값입니다. 확인하세요.")}"`;
  const number = (name, label, min, max, step) =>
    html`<input class="input-inline num ${load.assumed.includes(name) && "assumed"}" type="number" ${attributes(name, label)} ${hint(name)} min="${min}" max="${max}" step="${step}" value="${load[name]}" required />`;
  const checkbox = (name, label) =>
    html`<label class="check"><input type="checkbox" ${attributes(name, label)} ${load[name] && "checked"} />${label}</label>`;

  const supplies = new Map(POWER_SYSTEMS.map(([system]) => {
    const { voltage, phases } = supplyOf(system);
    return [`${voltage}/${phases}`, `${voltage} V ${phases}~`];
  }));
  const supply = `${load.voltage}/${load.phases}`;
  if (!supplies.has(supply)) supplies.set(supply, load.phases ? `${load.voltage} V ${load.phases}~` : `${load.voltage} V DC`);

  const option = {
    safety_circuit: () => html`<select class="input-inline mono" ${attributes("safety_level", tr("Performance level", "성능 등급"))}>
      ${options([["PLc", "PLc"], ["PLd", "PLd"], ["PLe", "PLe"]], load.safety_level || "PLd")}</select>`,
    motor_inv: () => checkbox("has_emi_filter", tr("EMI filter", "EMI 필터")),
    solenoid_group: () => checkbox("has_surge_suppressor", tr("Surge suppressor", "서지 억제")),
  }[load.load_type];

  return [
    html`<input class="input-inline mono" ${attributes("tag", tr("tag", "태그"))} value="${load.tag}" maxlength="40" required />`,
    html`<input class="input-inline" ${attributes("name", tr("description", "부하명"))} value="${load.name}" maxlength="200" required />`,
    html`<select class="input-inline" ${attributes("load_type", tr("type", "종류"))}>${options(LOAD_TYPES.map((t) => [t, loadTypeName(t)]), load.load_type)}</select>`,
    isAc ? number("power_kw", "kW", 0.01, 5000, "any") : "–",
    isAc ? html`<select class="input-inline mono" ${attributes("supply", tr("voltage", "전압"))}>${options([...supplies], supply)}</select>` : "24 V DC",
    number("quantity", tr("quantity", "수량"), 1, 500, 1),
    number("cable_length_m", tr("cable length in m", "케이블 길이 (m)"), 1, 5000, "any"),
    option ? option() : "–",
    calc ? `${calc.rated_current_a} A` : "–",
    calc ? html`${wireSize(calc.wire_sq, calc.wire_parallel)}${settings.standard_profile === "UL 508A" && html`<br />${calc.wire_awg}`}` : "–",
    calc ? html`<span title="${calc.formula_trace}">${calc.breaker_rating_a} A</span>` : "–",
    html`<span class="row-actions">
      <button type="button" class="btn-link" data-details="${id}">${tr("Details", "상세")}</button>
      <button type="button" class="btn-link danger" data-remove="${id}" aria-label="${tr("Delete", "삭제")} ${load.tag}" title="${tr("Delete", "삭제")}">✕</button>
    </span>`,
  ];
}

function loadsPanel({ project, load_calculations: calcs }) {
  const byId = new Map(calcs.map((c) => [c.unit_id, c]));
  return panel({
    title: tr(`Loads (${project.loads.length})`, `부하 목록 (${project.loads.length})`),
    subtitle: tr("Rated values apply to one unit. Current, wire and breaker are calculated.", "정격은 1대 기준입니다. 전류·전선·차단기는 자동 계산됩니다."),
    actions: LOAD_TYPES.map((t) => html`<button type="button" class="btn btn-secondary btn-sm" data-add="${t}" data-key="add-${t}">+ ${loadTypeName(t)}</button>`),
    content: table(
      [
        tr("Tag", "태그"), tr("Description", "부하명"), tr("Type", "종류"), ["kW", "num"], tr("Voltage", "전압"), [tr("Qty", "수량"), "num"],
        [tr("Cable (m)", "케이블 (m)"), "num"], tr("Options", "옵션"), [tr("Current", "정격전류"), "num"], [tr("Wire", "전선"), "num"],
        [tr("Breaker", "차단기"), "num"], "",
      ],
      project.loads.map((u) => loadRow(u, byId.get(u.id), project.settings)),
      { empty: tr("No loads yet. Add one above, import a file or insert a circuit macro.", "부하가 없습니다. 위에서 추가하거나 파일을 가져오거나 회로 매크로를 삽입하세요.") },
    ),
  });
}

function importPanels(catalog, photoOf) {
  const fileInput = (name, label) => html`<input class="input" type="file" name="${name}" accept=".xlsx,.csv" aria-label="${label}" />`;
  const rows = (catalog || []).map((item) => [
    html`<span class="tag-pill">${item.category}</span>`,
    photoCell(item, photoOf(item)),
    item.manufacturer,
    item.part_number,
    html`${item.rated_value} ${{ INVERTER: "kW", SERVO: "kW", TRANSFORMER: "kVA" }[item.category] || "A"}${item.icu_ka && html`<br /><span class="muted">Icu ${item.icu_ka} kA</span>`}`,
    item.spec,
    won(item.unit_price_krw),
    html`<button type="button" class="btn-link danger" data-del-part="${item.id}" aria-label="${tr("Delete", "삭제")} ${item.part_number}">${tr("Delete", "삭제")}</button>`,
  ]);
  return html`
    ${panel({
      title: tr("Import loads", "부하 목록 가져오기"),
      subtitle: tr("Excel (.xlsx) or CSV with Korean or English column names. You can also drop the file here.", "국문 또는 영문 열 이름의 Excel(.xlsx)·CSV 파일. 여기로 끌어다 놓아도 됩니다."),
      actions: html`<button type="button" class="btn btn-secondary btn-sm" data-template="loads_csv">${tr("Template", "양식 받기")}</button>`,
      body: html`<div class="inline-form">
        ${fileInput("loadsFile", tr("Load list file", "부하 목록 파일"))}
        <select class="input" name="importMode" aria-label="${tr("Import mode", "가져오기 방식")}">
          ${options([["append", tr("Add to the list", "기존 목록에 추가")], ["replace", tr("Replace the list", "기존 목록 교체")]], "append")}
        </select>
        <button type="button" class="btn btn-primary btn-sm" data-action="import-loads">${tr("Import", "가져오기")}</button>
      </div>`,
    })}
    ${panel({
      title: tr("Company parts", "사내 표준 부품"),
      subtitle: tr("These parts are preferred over the built-in catalog in all projects of the organization.", "조직의 모든 프로젝트에서 내장 카탈로그보다 우선 선정됩니다."),
      actions: html`
        <button type="button" class="btn btn-secondary btn-sm" data-template="catalog_csv">${tr("Template", "양식 받기")}</button>
        ${rows.length > 0 && html`<button type="button" class="btn btn-danger-ghost btn-sm" data-action="clear-parts">${tr("Delete all", "전체 삭제")}</button>`}`,
      body: html`<div class="inline-form">
        ${fileInput("catalogFile", tr("Parts file", "부품 파일"))}
        <button type="button" class="btn btn-primary btn-sm" data-action="import-parts">${tr("Import", "가져오기")}</button>
      </div>`,
      content: catalog === undefined ? loading() : catalog === null ? failed() : table(
        [tr("Category", "분류"), [tr("Photo", "사진"), "photo-cell"], tr("Manufacturer", "제조사"), [tr("Part number", "품번"), "mono"], [tr("Rating", "정격"), "num"], tr("Specification", "사양"), [tr("Price", "단가"), "num"], ""],
        rows, { empty: tr("No company parts yet.", "등록된 사내 부품이 없습니다."), scroll: "parts" },
      ),
    })}`;
}

function macroPanels(macros, companyMacros) {
  const korean = getLang() === "ko";
  return html`
    ${panel({
      fold: "macros",
      title: tr("Circuit macros", "표준 회로 매크로"),
      subtitle: tr("Insert a complete circuit with its loads, protection and I/O.", "부하·보호기기·I/O를 갖춘 회로 단위를 한 번에 추가합니다."),
      body: macros === undefined ? loading() : macros === null ? failed() : html`<div class="card-grid">${macros.map((m) => html`
        <article class="card">
          <h3>${korean ? m.name_ko : m.name_en}</h3>
          <p>${korean ? m.description_ko : m.description_en}</p>
          <p class="mono muted">${m.eplan_file}</p>
          <button type="button" class="btn btn-secondary btn-sm" data-macro="${m.macro_id}">+ ${tr("Insert", "삽입")}</button>
        </article>`)}</div>`,
    })}
    ${panel({
      fold: "company-macros",
      title: tr("Company EPLAN macros", "사내 EPLAN 매크로"),
      subtitle: tr("Assigns your own macro files to a load type, for drawings and the EPLAN exports.", "부하 종류별로 사내 매크로 파일을 지정합니다. 도면과 EPLAN 내보내기에 반영됩니다."),
      actions: html`
        <button type="button" class="btn btn-secondary btn-sm" data-action="new-macro">+ ${tr("Add macro", "매크로 등록")}</button>
        ${exportButton("eplan_ema", tr("Placeholder XML", "플레이스홀더 XML"))}`,
      content: companyMacros === undefined ? loading() : companyMacros === null ? failed() : table(
        [[tr("Code", "코드"), "mono"], tr("Load type", "부하 종류"), [tr("Macro file", "매크로 파일"), "mono"], tr("Variant", "변형"), tr("Name", "이름"), ""],
        companyMacros.map((m) => [
          m.macro_code, loadTypeName(m.target_load_type), m.eplan_file, html`${badge("INFO", m.variant)} ${m.representation_type}`, m.name,
          html`<span class="row-actions">
            <button type="button" class="btn-link" data-edit-macro="${m.id}">${tr("Edit", "편집")}</button>
            <button type="button" class="btn-link danger" data-del-macro="${m.id}" aria-label="${tr("Delete", "삭제")} ${m.macro_code}">${tr("Delete", "삭제")}</button>
          </span>`,
        ]),
        { empty: tr("No company macros. The standard macros above are used.", "등록된 사내 매크로가 없습니다. 위의 표준 매크로를 사용합니다.") },
      ),
    })}`;
}

export function renderLoads(container, design) {
  const { project } = design;
  const org = project.tenant_id;
  const catalog = resource("catalog", org, () => api.catalog(org));
  const macros = resource("macros", "standard", () => api.macros());
  const companyMacros = resource("companyMacros", org, () => api.companyMacros(org));

  const root = mount(container, html`
    <fieldset class="stack" ${!can("edit_project") && "disabled"}>${settingsPanel(design)}${loadsPanel(design)}</fieldset>
    <fieldset class="grid-2" ${!can("manage_catalog") && "disabled"}>${importPanels(catalog, photosOf(org))}</fieldset>
    <fieldset class="stack" ${!can("edit_project") && "disabled"}>${macroPanels(macros, companyMacros)}</fieldset>`);

  bindPhotos(root, org);
  onEdit(root, "[data-setting]", (el) => editSetting(el.dataset.setting, el.type !== "number" ? el.value.trim() : el.value ? el.valueAsNumber : null));
  onEdit(root, "[data-load]", (el) => {
    const value = el.type === "checkbox" ? el.checked : el.type === "number" ? el.valueAsNumber : el.value.trim();
    editLoad(el.dataset.load, el.dataset.field, value);
  });
  on(root, "click", "[data-add]", (el) => addLoad(el.dataset.add));
  on(root, "click", "[data-remove]", (el) => removeLoad(el.dataset.remove));
  on(root, "click", "[data-details]", (el) => openLoadDetails(project.loads.find((u) => u.id === el.dataset.details)));

  on(root, "click", "[data-template]", async (el) => {
    try {
      const { blob, filename } = await api.template(el.dataset.template);
      await saveBlob(blob, filename);
    } catch (err) {
      toast(err.message, { type: "error" });
    }
  });

  /** Requests that change the library of the organization, not the project itself. */
  const changeLibrary = async (request, resourceName, message) => {
    try {
      const result = await request();
      invalidate(resourceName);
      if (message) toast(message, { type: "success" });
      await changeProject((id) => api.design(id)); // the parts selection can be different now
      return result;
    } catch (err) {
      toast(err.message, { type: "error" });
      return null;
    }
  };
  const ask = (message) =>
    confirmDialog({ title: tr("Delete?", "삭제할까요?"), message, confirm: tr("Delete", "삭제"), cancel: tr("Cancel", "취소"), danger: true });

  const actions = {
    async "import-loads"() {
      const file = chosenFile(root, "loadsFile");
      if (!file) return;
      const mode = root.querySelector('[name="importMode"]').value;
      if (mode === "replace" && project.loads.length > 0) {
        const sure = await confirmDialog({
          title: tr("Replace the load list?", "부하 목록을 교체할까요?"),
          message: tr(`The ${project.loads.length} existing loads will be deleted.`, `기존 부하 ${project.loads.length}개가 삭제됩니다.`),
          confirm: tr("Replace", "교체"), cancel: tr("Cancel", "취소"), danger: true,
        });
        if (!sure) return;
      }
      let result;
      await changeProject(async (id) => (result = await api.importLoads(id, file, mode)).design);
      if (!result) return;
      reportImport(
        tr(`Imported ${result.imported_count} loads, skipped ${result.skipped_rows} rows`, `부하 ${result.imported_count}개를 가져왔고 ${result.skipped_rows}행을 건너뛰었습니다`),
        result.warnings,
      );
    },
    async "import-parts"() {
      const file = chosenFile(root, "catalogFile");
      const result = file && (await changeLibrary(() => api.importCatalog(org, file), "catalog"));
      if (result) reportImport(tr(`Imported ${result.imported_count} parts`, `부품 ${result.imported_count}개를 가져왔습니다`), result.warnings);
    },
    async "clear-parts"() {
      const sure = await ask(tr(`All ${catalog.length} company parts will be deleted for the whole organization.`, `조직 전체의 사내 부품 ${catalog.length}개가 모두 삭제됩니다.`));
      if (sure) await changeLibrary(() => api.deleteCatalogItem(org, "__ALL__"), "catalog", tr("Company parts deleted.", "사내 부품을 삭제했습니다."));
    },
    "new-macro": () => openMacroDialog(org, null, changeLibrary),
  };
  on(root, "click", "[data-action]", (el) => actions[el.dataset.action]());

  on(root, "click", "[data-del-part]", (el) =>
    changeLibrary(() => api.deleteCatalogItem(org, el.dataset.delPart), "catalog", tr("Part deleted.", "부품을 삭제했습니다.")));
  on(root, "click", "[data-macro]", async (el) => {
    const design = await changeProject((id) => api.applyMacro(id, el.dataset.macro));
    if (design) toast(tr("Circuit inserted.", "회로를 추가했습니다."), { type: "success" });
  });
  on(root, "click", "[data-edit-macro]", (el) => openMacroDialog(org, companyMacros.find((m) => m.id === el.dataset.editMacro), changeLibrary));
  on(root, "click", "[data-del-macro]", async (el) => {
    const macro = companyMacros.find((m) => m.id === el.dataset.delMacro);
    if (await ask(tr(`Macro ${macro.macro_code} will be deleted for the whole organization.`, `매크로 ${macro.macro_code}이(가) 조직 전체에서 삭제됩니다.`))) {
      await changeLibrary(() => api.deleteCompanyMacro(macro.id), "companyMacros", tr("Macro deleted.", "매크로를 삭제했습니다."));
    }
  });
}
