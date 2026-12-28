/** Step 1: load list and design conditions. */

import { api } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html } from "../html.js";
import { t, tr } from "../i18n.js";
import { PLCS, POWER_SYSTEMS, STANDARDS, VENDORS, fieldProblem, fold, isUnselected, optionTags, startCards, subFold } from "../ui.js";

const LOAD_TYPES = ["motor_inv", "motor_dol", "servo", "heater", "solenoid_group", "sensor_group", "safety_circuit"];
const POWER_TYPES = ["motor_dol", "motor_inv", "servo", "heater"];
const TAG_PREFIX = { motor_inv: "INV", motor_dol: "MTR", servo: "SRV", heater: "HTR", solenoid_group: "SOL", sensor_group: "SEN", safety_circuit: "SAFETY" };
/** Limits of the load figures, the same as on the server. */
const LIMITS = { power_kw: { min: 0, max: 5000 }, quantity: { min: 1, max: 1000, step: 1 }, cable_length_m: { min: 1, max: 5000 }, ratio: { min: 0.11, max: 1 } };
const SAFETY_LEVELS = ["PLc", "PLd", "PLe"].map((x) => [x, x]);

/** Number settings: input id → setting. */
const NUMBER_INPUTS = {
  inpAmbient: "ambient_temp_c",
  inpMaxTemp: "max_internal_temp_c",
  inpTxKva: "supply_transformer_kva",
  inpTxZ: "supply_impedance_pct",
  inpFeederM: "feeder_length_m",
};

let macrosRead = null;
/** Ready-made circuits. Read once; without a connection the list stays empty and the load list still works. */
async function readyMadeCircuits() {
  try {
    macrosRead ??= await api.listMacros();
  } catch {
    return [];
  }
  return macrosRead;
}

const supplyOf = (settings) => {
  const [, phases, volts] = /^(\d)P_(\d+)V/.exec(settings.power_system) || [];
  return { phases: Number(phases) || 3, voltage: Number(volts) || 380 };
};

function uniqueTag(loads, prefix) {
  const used = new Set(loads.map((u) => u.tag));
  let n = 1;
  while (used.has(`${prefix}_${String(n).padStart(2, "0")}`)) n += 1;
  return `${prefix}_${String(n).padStart(2, "0")}`;
}

/** What is special about a load, readable without opening its details. */
function optionText(load) {
  const has = (on) => (on ? tr("yes", "있음") : tr("none", "없음"));
  if (load.load_type === "safety_circuit") return `${tr("Safety level", "안전 등급")} ${load.safety_level || "PLd"}`;
  if (load.load_type === "motor_inv") return `${tr("Noise filter", "노이즈 필터")}: ${has(load.has_emi_filter)}`;
  if (load.load_type === "solenoid_group") return `${tr("Surge suppressor", "서지 억제기")}: ${has(load.has_surge_suppressor)}`;
  return "";
}

function loadRow(u, idx, calc, supply, isUL, canEdit) {
  const isPower = POWER_TYPES.includes(u.load_type);
  const own = `${u.voltage}/${u.phases}`;
  const volts = [...new Set([`${supply.voltage}/${supply.phases}`, `${supply.voltage}/1`, "220/3", "220/1", own])];
  return html`
    <tr>
      <td><input class="input-inline mono" data-field="tag" data-idx="${idx}" value="${u.tag}" required style="width:100px;font-weight:700" /></td>
      <td>
        <input class="input-inline" data-field="name" data-idx="${idx}" value="${u.name}" required style="min-width:132px" />
        ${optionText(u) ? html`<div class="load-note">${optionText(u)}</div>` : ""}
        ${u.notes ? html`<div class="load-note ${u.notes.includes("[가정]") ? "assumed" : ""}">${u.notes}</div>` : ""}
      </td>
      <td><select class="input-inline" data-field="load_type" data-idx="${idx}" style="width:136px">${optionTags(LOAD_TYPES.map((k) => [k, t(`lt_${k}`)]), u.load_type)}</select></td>
      <td class="num">${isPower ? html`<input class="input-inline num" type="number" step="any" min="0" max="5000" data-field="power_kw" data-idx="${idx}" value="${u.power_kw}" style="width:70px" />` : html`<span class="text-muted">-</span>`}</td>
      <td class="num"><input class="input-inline num" type="number" min="1" max="1000" data-field="quantity" data-idx="${idx}" value="${u.quantity}" style="width:56px" /></td>
      <td>${
        isPower
          ? html`<select class="input-inline" data-field="supply" data-idx="${idx}" style="width:98px">${optionTags(volts.map((v) => [v, `${v.replace("/", "V ")}Φ`]), own)}</select>`
          : html`<span class="text-muted">DC ${u.voltage}V</span>`
      }</td>
      <td class="num"><input class="input-inline num" type="number" step="any" min="1" max="5000" data-field="cable_length_m" data-idx="${idx}" value="${u.cable_length_m}" style="width:60px" /></td>
      <td class="num auto auto-first">${calc ? `${calc.rated_current_a} A` : "-"}</td>
      <td class="num auto">${calc ? `${calc.wire_sq} SQ${isUL ? ` / ${calc.wire_awg}` : ""}` : "-"}</td>
      <td class="num auto">${!calc ? "-" : isUnselected(calc.breaker_part) ? html`<b class="text-err">${tr("not selected", "미선정")}</b>` : `${calc.breaker_rating_a} A`}</td>
      <td style="white-space:nowrap">${
        canEdit
          ? html`
        <button class="btn btn-secondary btn-sm" data-detail="${idx}" type="button">${tr("Details", "상세")}</button>
        <button class="btn btn-danger-ghost" data-remove="${idx}" type="button">${t("btnDelete")}</button>`
          : ""
      }</td>
    </tr>`;
}

/** Design conditions: the current values in one line, the form on demand. */
function conditions(project) {
  const s = project.settings;
  const label = (options, value) => options.find(([v]) => v === value)?.[1] ?? value;
  const field = (id, text, control) => html`<label class="field-group" for="${id}"><span class="field-label">${text}</span>${control}</label>`;
  const select = (id, text, options, value) => field(id, text, html`<select id="${id}" class="input">${optionTags(options, value)}</select>`);
  const number = (id, text, value, min, max, placeholder = "") =>
    field(id, text, html`<input id="${id}" class="input" type="number" min="${min}" max="${max}" step="any" value="${value ?? ""}" placeholder="${placeholder}" />`);

  return fold(
    "conditions",
    tr("Design conditions", "설계 조건"),
    [label(POWER_SYSTEMS, s.power_system), s.standard_profile, s.preferred_vendor, label(PLCS, s.plc_vendor), `${tr("ambient", "주위")} ${s.ambient_temp_c}°C`].join(" · "),
    html`
      <div class="settings-grid">
        ${field("inpProjName", tr("Project name", "프로젝트 이름"), html`<input id="inpProjName" class="input" value="${project.name}" />`)}
        ${field("inpClient", tr("Client", "고객사"), html`<input id="inpClient" class="input" value="${project.client}" />`)}
        ${select("selPowerSys", tr("Supply", "전원"), POWER_SYSTEMS, s.power_system)}
        ${select("selStandard", tr("Standard", "적용 규격"), STANDARDS, s.standard_profile)}
        ${select("selVendor", tr("Parts maker", "전장품 제조사"), VENDORS, s.preferred_vendor)}
        ${select("selPlc", "PLC", PLCS, s.plc_vendor)}
      </div>
      ${subFold(
        "conditions-more",
        tr("Upstream supply, temperature, enclosure", "상위 전원 · 온도 · 외함"),
        s.feeder_sq_mm2 ? "" : html`<span class="text-warn">${tr("Supply cable size not entered", "인입 전선 굵기 미입력")}</span>`,
        html`
          <div class="settings-grid">
            ${number("inpTxKva", tr("Supply transformer (kVA)", "수전 변압기 (kVA)"), s.supply_transformer_kva, 50, 5000)}
            ${number("inpTxZ", tr("Transformer impedance (%Z)", "변압기 임피던스 (%Z)"), s.supply_impedance_pct, 2, 12)}
            ${number("inpFeederM", tr("Supply cable length (m)", "인입 전선 길이 (m)"), s.feeder_length_m, 1, 500)}
            ${number("inpFeederSq", tr("Supply cable size (mm²)", "인입 전선 굵기 (SQ)"), s.feeder_sq_mm2, 1.5, 1000, tr("empty: calculated size", "비우면 계산값으로 가정"))}
            ${number("inpAmbient", tr("Ambient temperature (°C)", "주위 온도 (°C)"), s.ambient_temp_c, 10, 55)}
            ${number("inpMaxTemp", tr("Highest temperature inside (°C)", "반내 허용 온도 (°C)"), s.max_internal_temp_c, 25, 60)}
            ${select("selInstallType", tr("Enclosure position", "외함 설치 형태"), [
              ["freestanding_all_open", tr("Freestanding, all sides open", "자립형 (사방 개방)")],
              ["wall_mounted", tr("Against a wall", "벽부형 (뒷면 막힘)")],
              ["bayed_side_by_side", tr("Side by side with others", "열반형 (옆면 막힘)")],
            ], s.enclosure_install_type)}
            ${number("inpSpare", tr("PLC spare points (%)", "PLC 예비 접점 (%)"), Math.round(s.io_spare_ratio * 100), 0, 50)}
            ${number("inpSccr", tr("Certified SCCR (kA, UL 508A)", "인증 SCCR (kA, UL 508A)"), s.declared_sccr_ka, 0.1, 200, tr("only if tested or certified", "시험·인증값이 있을 때만"))}
          </div>`
      )}`
  );
}

export async function renderLoadsView(container, design, { onUpdateProject, onServerChange, onSpec, saveFirst, showToast, showNotice, canEdit }) {
  const { project, load_calculations } = design;
  const { loads, settings } = project;
  const calcOf = new Map(load_calculations.map((c) => [c.unit_id, c]));
  const macros = canEdit ? await readyMadeCircuits() : [];
  const supply = supplyOf(settings);
  const isUL = settings.standard_profile === "UL 508A";

  const list = loads.length
    ? html`
      <div class="table-wrap">
        <table class="data-table load-table">
          <thead>
            <tr class="group-row"><th colspan="7"></th><th colspan="3" class="auto auto-first">${tr("Calculated", "자동 계산")}</th><th></th></tr>
            <tr>
              <th>${tr("Tag", "태그")}</th>
              <th>${tr("Name", "이름")}</th>
              <th>${tr("Type", "종류")}</th>
              <th class="num">${tr("kW each", "1대 용량 (kW)")}</th>
              <th class="num">${tr("Quantity", "수량")}</th>
              <th>${tr("Voltage", "전압")}</th>
              <th class="num">${tr("Cable (m)", "케이블 (m)")}</th>
              <th class="num auto auto-first">${tr("Current", "전류")}</th>
              <th class="num auto">${tr("Wire", "전선")}</th>
              <th class="num auto">${tr("Breaker", "차단기")}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>${loads.map((u, idx) => loadRow(u, idx, calcOf.get(u.id), supply, isUL, canEdit))}</tbody>
        </table>
      </div>`
    : !canEdit
      ? html`<div class="panel-body"><p class="lead">${tr("No loads yet.", "아직 부하가 없습니다.")}</p></div>`
      : html`
      <div class="panel-body">
        <p class="lead">${tr("No loads yet. How do you want to enter them?", "아직 부하가 없습니다. 어떻게 입력할까요?")}</p>
        ${startCards([
          { action: ["act", "spec"], title: tr("Read a specification", "사양서 읽어 오기"), text: t("newFromSpecSub") },
          { action: ["act", "import"], title: tr("Import an Excel file", "엑셀 가져오기"), text: tr("A load list as .xlsx or .csv", "부하표 .xlsx 또는 .csv 파일") },
          { action: ["press", "btnAddLoad"], title: tr("Enter by hand", "직접 입력"), text: tr("One load after the other", "부하를 하나씩 추가합니다") },
        ])}
      </div>`;

  container.innerHTML = html`
    <div class="stack-gap">
      ${conditions(project)}
      <div class="panel has-menu">
        <div class="panel-header">
          <h2 class="panel-title">${tr("Loads", "부하 목록")} <span class="text-muted">${loads.length || ""}</span></h2>
          <div class="btn-row" ${canEdit ? "" : "hidden"}>
            ${loads.length ? html`<button class="btn btn-secondary btn-sm" data-act="import" type="button">${tr("Import Excel", "엑셀 가져오기")}</button>` : ""}
            <div class="menu-wrap">
              <button id="btnAddLoad" class="btn btn-primary btn-sm" data-menu="addMenu" type="button" aria-expanded="false">${tr("+ Add load ▾", "+ 부하 추가 ▾")}</button>
              <div id="addMenu" class="dropdown-menu" hidden>
                ${LOAD_TYPES.map((k) => html`<button type="button" data-add-load="${k}">${t(`lt_${k}`)}</button>`)}
                ${macros.length ? html`<hr /><h4>${tr("Ready-made circuits", "자주 쓰는 회로 묶음")}</h4>` : ""}
                ${macros.map((m) => html`<button type="button" data-apply-macro="${m.macro_id}" title="${tr(m.description_en, m.description_ko)}">${tr(m.name_en, m.name_ko)}</button>`)}
              </div>
            </div>
          </div>
        </div>
        ${list}
      </div>
    </div>`;

  if (!canEdit) container.querySelectorAll("input, select").forEach((el) => (el.disabled = true));

  const on = (selector, type, handler) => container.querySelectorAll(selector).forEach((el) => el.addEventListener(type, () => handler(el)));

  // --- Design conditions ---

  /** A wrong value is not taken over: it could never be saved and would hold up everything after it. */
  const accepted = (el) => {
    const problem = fieldProblem(el);
    if (problem) showToast(`${tr("Not saved.", "저장하지 않았습니다.")} ${problem}`);
    return !problem;
  };

  const value = (id) => {
    const el = container.querySelector(`#${id}`);
    return el.validity.valid ? el.value.trim() : null;
  };
  const commitSettings = (changed) => {
    if (!accepted(changed)) return;
    const form = {
      name: value("inpProjName"),
      client: value("inpClient"),
      spare: value("inpSpare"),
      feederSq: value("inpFeederSq"),
      sccr: value("inpSccr"),
      choices: { standard_profile: value("selStandard"), power_system: value("selPowerSys"), preferred_vendor: value("selVendor"), plc_vendor: value("selPlc"), enclosure_install_type: value("selInstallType") },
      numbers: Object.entries(NUMBER_INPUTS).map(([id, key]) => [key, value(id)]),
    };
    onUpdateProject((next) => {
      const s = next.settings;
      const before = supplyOf(s);
      next.name = form.name || next.name;
      next.client = form.client;
      Object.assign(s, form.choices);
      // null: the field holds a wrong value, which the user has been told; the old one stays
      if (form.spare) s.io_spare_ratio = Number(form.spare) / 100;
      for (const [key, text] of form.numbers) if (text) s[key] = Number(text);
      if (form.feederSq !== null) s.feeder_sq_mm2 = form.feederSq === "" ? null : Number(form.feederSq);
      if (form.sccr !== null) s.declared_sccr_ka = form.sccr === "" ? null : Number(form.sccr);
      // Loads connected directly to the supply follow a change of the supply voltage
      const after = supplyOf(s);
      for (const load of next.loads) {
        if (!POWER_TYPES.includes(load.load_type) || load.voltage !== before.voltage) continue;
        load.voltage = after.voltage;
        load.phases = Math.min(load.phases, after.phases);
      }
    });
  };
  on(".settings-grid .input", "change", commitSettings);

  // --- Load list ---

  // Loads are found by id: the list may have changed while an earlier edit was being saved
  const editLoad = (idx, change) => {
    const { id } = loads[idx];
    onUpdateProject((next) => {
      const load = next.loads.find((u) => u.id === id);
      if (load) change(load);
    });
  };

  const changeType = (load, type) => {
    load.load_type = type;
    if (!POWER_TYPES.includes(type)) {
      Object.assign(load, { power_kw: 0, voltage: 24, phases: 0 });
      if (type === "safety_circuit") load.safety_level ||= "PLd";
      return;
    }
    if (load.phases === 0) Object.assign(load, type === "servo" ? { voltage: 220, phases: 1 } : supply);
    if (type === "heater") Object.assign(load, { power_factor: 1, efficiency: 1 });
  };

  on("[data-field]", "change", (el) => {
    if (!accepted(el)) return;
    const { field } = el.dataset;
    const text = el.value.trim();
    editLoad(Number(el.dataset.idx), (load) => {
      if (el.type === "number") load[field] = text === "" ? load[field] : Number(text);
      else if (field === "supply") [load.voltage, load.phases] = text.split("/").map(Number);
      else if (field === "load_type") changeType(load, text);
      else load[field] = text;
    });
  });

  on("[data-detail]", "click", async (btn) => {
    const idx = Number(btn.dataset.detail);
    const load = loads[idx];
    const type = load.load_type;
    const numbers = POWER_TYPES.includes(type) ? ["power_factor", "efficiency", "demand_factor"] : [];
    const checkbox = { motor_inv: "has_emi_filter", solenoid_group: "has_surge_suppressor" }[type];
    const labels = {
      power_factor: tr("Power factor (nameplate)", "역률 (명판값)"),
      efficiency: tr("Efficiency (nameplate)", "효율 (명판값)"),
      demand_factor: tr("Demand factor (above 0.1, up to 1)", "수용률 (0.1 초과, 1 이하)"),
      has_emi_filter: tr("Noise (EMI) filter fitted", "노이즈(EMI) 필터 사용"),
      has_surge_suppressor: tr("Surge suppressor fitted", "서지 억제기 사용"),
    };
    const v = await askForm({
      title: `${load.tag} · ${load.name}`,
      fields: [
        ...numbers.map((name) => ({ name, label: labels[name], type: "number", ...LIMITS.ratio, value: load[name], required: true })),
        ...(type === "safety_circuit" ? [safetyField(load.safety_level || "PLd")] : []),
        ...(checkbox ? [{ name: checkbox, label: labels[checkbox], type: "checkbox", value: load[checkbox] }] : []),
        {
          name: "notes",
          label: tr("Notes", "비고"),
          type: "textarea",
          value: load.notes,
          hint: load.notes.includes("[가정]") ? tr("Once the value is confirmed, delete the [가정] text to clear the warning.", "값을 확인했으면 [가정] 문구를 지우세요. 검증 경고에서 빠집니다.") : "",
        },
      ],
      submitLabel: t("btnSave"),
    });
    if (!v) return;
    editLoad(idx, (next) => {
      next.notes = v.notes.trim();
      for (const key of numbers) next[key] = Number(v[key]);
      if (v.safety_level) next.safety_level = v.safety_level;
      if (checkbox) next[checkbox] = Boolean(v[checkbox]);
    });
  });

  on("[data-remove]", "click", async (btn) => {
    const { id, tag, name } = loads[Number(btn.dataset.remove)];
    if (!(await askConfirm(tr("Delete this load?", "이 부하를 삭제할까요?"), `${tag} · ${name}`, t("btnDelete")))) return;
    onUpdateProject((next) => {
      next.loads = next.loads.filter((u) => u.id !== id);
    });
  });

  // The dialog asks for the engineering values, so a new load never starts with invented ones
  on("[data-add-load]", "click", async (btn) => {
    const type = btn.dataset.addLoad;
    const power = POWER_TYPES.includes(type);
    const v = await askForm({
      title: `${tr("Add", "추가")}: ${t(`lt_${type}`)}`,
      fields: [
        { name: "name", label: tr("Name", "이름"), required: true },
        { name: "tag", label: tr("Tag (used in every drawing)", "태그 (모든 도면에 쓰는 이름)"), value: uniqueTag(loads, TAG_PREFIX[type]), required: true },
        ...(power ? [{ name: "power_kw", label: tr("Power of one unit (kW)", "1대 용량 (kW)"), type: "number", ...LIMITS.power_kw, required: true }] : []),
        { name: "quantity", label: tr("Quantity", "수량"), type: "number", ...LIMITS.quantity, value: 1, required: true },
        { name: "cable_length_m", label: tr("Cable length to the machine (m)", "현장까지 케이블 길이 (m)"), type: "number", ...LIMITS.cable_length_m, required: true },
        ...(type === "safety_circuit" ? [safetyField("PLd")] : []),
      ],
      submitLabel: tr("Add", "추가"),
      onSubmit: (form) => {
        if (loads.some((u) => u.tag === form.tag.trim())) throw new Error(tr("This tag already exists.", "이미 있는 태그입니다."));
        return form;
      },
    });
    if (!v) return;
    const resistive = type === "heater";
    onUpdateProject((next) => {
      next.loads.push({
        id: `u_${crypto.getRandomValues(new Uint32Array(2)).join("")}`,
        tag: v.tag.trim(),
        name: v.name.trim(),
        load_type: type,
        power_kw: power ? Number(v.power_kw) : 0,
        quantity: Number(v.quantity),
        cable_length_m: Number(v.cable_length_m),
        ...(!power ? { voltage: 24, phases: 0 } : type === "servo" ? { voltage: 220, phases: 1 } : supply),
        power_factor: resistive ? 1 : 0.85,
        efficiency: resistive ? 1 : 0.88,
        demand_factor: 0.85,
        safety_level: v.safety_level ?? null,
        notes: "",
      });
    });
  });

  on("[data-apply-macro]", "click", async (btn) => {
    if (!(await saveFirst())) return;
    try {
      await onServerChange(() => api.applyMacro(project.id, btn.dataset.applyMacro));
      showToast(tr("Circuit added. Check its values.", "회로를 추가했습니다. 값을 확인하세요."));
    } catch (err) {
      showToast(err.message);
    }
  });

  on('[data-act="spec"]', "click", onSpec);

  on('[data-act="import"]', "click", async () => {
    if (!(await saveFirst())) return;
    const res = await askForm({
      title: tr("Import a load list", "부하표 가져오기"),
      extra: html`<a href="${api.templateUrl("loads_csv")}">${tr("Download the template (.csv)", "양식 내려받기 (.csv)")}</a>`,
      fields: [
        { name: "file", label: tr("Excel or CSV file", "엑셀 또는 CSV 파일"), type: "file", accept: ".xlsx,.csv", required: true },
        ...(loads.length
          ? [
              {
                name: "mode",
                label: tr("The loads already in the list", "지금 목록에 있는 부하"),
                options: [
                  ["append", tr("Keep them and add the file", "그대로 두고 파일 내용 추가")],
                  ["replace", tr(`Delete all ${loads.length} and use only the file`, `${loads.length}건 모두 지우고 파일 내용만 사용`)],
                ],
              },
            ]
          : []),
      ],
      submitLabel: tr("Import", "가져오기"),
      onSubmit: (v) => onServerChange(() => api.importLoadsFile(project.id, v.file, v.mode || "replace")),
    });
    if (!res) return;
    showToast(tr(`${res.imported_count} loads imported.`, `부하 ${res.imported_count}건을 가져왔습니다.`));
    showNotice(tr(`Check these items of the file (${res.skipped_rows} rows skipped)`, `파일에서 확인할 항목 (${res.skipped_rows}행 제외)`), res.warnings);
  });
}

const safetyField = (value) => ({
  name: "safety_level",
  label: tr("Required safety level (PL)", "요구 안전 등급 (PL)"),
  options: SAFETY_LEVELS,
  value,
  hint: tr("Required level from the risk assessment (ISO 13849-1)", "위험성 평가(ISO 13849-1)로 정한 요구 등급"),
});
