/** View 01: Project Settings, Excel/CSV Load Schedule & Company Catalog Importer, and Load Editor */

import { api } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html, raw } from "../html.js";
import { getLang, t } from "../i18n.js";

const LOAD_TYPE_KEYS = ["motor_inv", "motor_dol", "servo", "heater", "solenoid_group", "sensor_group", "safety_circuit"];

const SETTING_INPUTS = {
  inpAmbient: "ambient_temp_c",
  inpMaxTemp: "max_internal_temp_c",
  inpTxKva: "supply_transformer_kva",
  inpTxZ: "supply_impedance_pct",
  inpFeederM: "feeder_length_m",
};

const TAG_PREFIX = { motor_inv: "INV", motor_dol: "MTR", servo: "SRV", heater: "HTR", solenoid_group: "SOL", sensor_group: "SEN", safety_circuit: "SAFETY" };

const POWER_TYPES = ["motor_dol", "motor_inv", "servo", "heater"];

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

export async function renderLoadsView(container, design, onUpdateProject, onReloadDesign, showToast, showNotice) {
  const { project, load_calculations } = design;
  const calcMap = new Map(load_calculations.map((c) => [c.unit_id, c]));
  const [customCatalog, macros, customMacros] = await Promise.all([
    api.listCustomCatalog(project.tenant_id),
    api.listMacros(),
    api.listCustomMacros(project.tenant_id),
  ]);
  const isKo = getLang() === "ko";
  const supply = supplyOf(project.settings);
  const isUL = project.settings.standard_profile === "UL 508A";

  const rowsHtml = project.loads
    .map((u, idx) => {
      const calc = calcMap.get(u.id);
      const isPower = POWER_TYPES.includes(u.load_type);
      const volts = [...new Set([`${supply.voltage}/${supply.phases}`, `${supply.voltage}/1`, "220/3", "220/1", `${u.voltage}/${u.phases}`])];
      const isSafety = u.load_type === "safety_circuit";
      const isSol = u.load_type === "solenoid_group";
      const isInv = u.load_type === "motor_inv";

      let optCell = raw('<span style="color:var(--ink-muted);font-size:12px">-</span>');
      if (isSafety) {
        optCell = html`
          <select class="input-inline mono" data-field="safety_level" data-idx="${idx}">
            <option value="PLc" ${u.safety_level === "PLc" ? "selected" : ""}>PLc</option>
            <option value="PLd" ${(u.safety_level || "PLd") === "PLd" ? "selected" : ""}>PLd</option>
            <option value="PLe" ${u.safety_level === "PLe" ? "selected" : ""}>PLe</option>
          </select>`;
      } else if (isInv) {
        optCell = html`
          <label style="font-size:12px;display:inline-flex;align-items:center;gap:4px;cursor:pointer">
            <input type="checkbox" data-field="has_emi_filter" data-idx="${idx}" ${u.has_emi_filter ? "checked" : ""}/>
            ${t("optEmi")}
          </label>`;
      } else if (isSol) {
        optCell = html`
          <label style="font-size:12px;display:inline-flex;align-items:center;gap:4px;cursor:pointer">
            <input type="checkbox" data-field="has_surge_suppressor" data-idx="${idx}" ${u.has_surge_suppressor ? "checked" : ""}/>
            ${t("optSurge")}
          </label>`;
      }

      return html`
        <tr>
          <td><input class="input-inline mono" data-field="tag" data-idx="${idx}" value="${(u.tag)}" style="width:98px;font-weight:700" /></td>
          <td><input class="input-inline" data-field="name" data-idx="${idx}" value="${u.name}" style="min-width:130px" />
            ${u.notes ? html`<div class="load-note ${u.notes.includes("[가정]") ? "assumed" : ""}">${u.notes}</div>` : ""}</td>
          <td>
            <select class="input-inline" data-field="load_type" data-idx="${idx}" style="width:122px">
              ${LOAD_TYPE_KEYS.map((k) => html`<option value="${k}" ${u.load_type === k ? "selected" : ""}>${t("lt_" + k)}</option>`)}
            </select>
          </td>
          <td class="num">
            ${
              isPower
                ? html`<input class="input-inline num" type="number" step="0.1" min="0" data-field="power_kw" data-idx="${idx}" value="${u.power_kw}" style="width:76px" />`
                : "-"
            }
          </td>
          <td>
            ${
              isPower
                ? html`<select class="input-inline mono" data-field="supply" data-idx="${idx}" style="width:94px">
                    ${volts.map((v) => html`<option value="${v}" ${v === `${u.voltage}/${u.phases}` ? "selected" : ""}>${v.replace("/", "V ")}φ</option>`)}
                  </select>`
                : html`<span class="mono" style="color:var(--ink-muted)">DC${u.voltage}V</span>`
            }
          </td>
          <td class="num"><input class="input-inline num" type="number" min="1" max="1000" data-field="quantity" data-idx="${idx}" value="${u.quantity}" style="width:58px" /></td>
          <td class="num"><input class="input-inline num" type="number" min="1" max="5000" data-field="cable_length_m" data-idx="${idx}" value="${u.cable_length_m}" style="width:60px" /></td>
          <td>${optCell}</td>
          <td class="num">${calc ? `${calc.rated_current_a} A` : "-"}</td>
          <td class="num">${calc ? (isUL ? `${calc.wire_sq}SQ / ${calc.wire_awg}` : `${calc.wire_sq} SQ`) : "-"}</td>
          <td class="num" title="${(calc?.formula_trace || "")}">${calc ? `${calc.breaker_rating_a}A` : "-"}</td>
          <td style="white-space:nowrap">
            <button class="btn btn-secondary btn-sm" data-detail="${idx}" type="button">${isKo ? "상세" : "Details"}</button>
            <button class="btn btn-danger-ghost" data-remove="${idx}" type="button">${t("btnDelete")}</button></td>
        </tr>`;
    });

  const catalogListHtml = customCatalog.length
    ? html`
      <div class="table-wrap" style="margin-top:10px;max-height:190px;overflow-y:auto">
        <table class="data-table">
          <thead>
            <tr>
              <th>${isKo ? "분류" : "Category"}</th>
              <th>${isKo ? "제조사" : "Manufacturer"}</th>
              <th>${isKo ? "사내 표준 파트넘버" : "Part Number"}</th>
              <th class="num">${isKo ? "정격" : "Rating"}</th>
              <th>${isKo ? "사양" : "Spec"}</th>
              <th class="num">${isKo ? "단가" : "Unit Price"}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${customCatalog
              .map(
                (it) => html`
              <tr>
                <td><span class="tag-pill">${(it.category)}</span></td>
                <td>${(it.manufacturer)}</td>
                <td class="mono" style="font-weight:700;color:var(--ok-green)">${(it.part_number)}</td>
                <td class="num">${it.rated_value} ${it.category === "INVERTER" || it.category === "SERVO" ? "kW" : it.category === "TRANSFORMER" ? "kVA" : "A"}${it.icu_ka ? ` · Icu ${it.icu_ka}kA` : ""}</td>
                <td>${(it.spec)}</td>
                <td class="num">₩${Number(it.unit_price_krw).toLocaleString()}</td>
                <td><button class="btn btn-danger-ghost" data-del-cat="${(it.id)}" type="button">${t("btnDelete")}</button></td>
              </tr>`
              )}
          </tbody>
        </table>
      </div>`
    : html`<p style="margin:8px 0 0;font-size:12px;color:var(--ink-muted)">${t("catEmpty")}</p>`;

  const customMacrosHtml = customMacros.length
    ? html`
      <div class="table-wrap" style="margin-top:10px">
        <table class="data-table">
          <thead>
            <tr>
              <th>${isKo ? "코드" : "Code"}</th>
              <th>${isKo ? "적용 부하유형" : "Target Load Type"}</th>
              <th>EPLAN .ema ${isKo ? "파일 경로" : "Path"}</th>
              <th>${isKo ? "변형/유형" : "Variant / Type"}</th>
              <th>${isKo ? "설명" : "Template Name"}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${customMacros
              .map(
                (cm) => html`
              <tr>
                <td class="mono" style="font-weight:700">${(cm.macro_code)}</td>
                <td><span class="tag-pill">${(t("lt_" + cm.target_load_type))}</span></td>
                <td class="mono" style="font-size:11.5px;color:var(--accent-blue)">${(cm.eplan_file)}</td>
                <td class="mono">Var ${(cm.variant)} · ${(cm.representation_type)}</td>
                <td>${(cm.name)}</td>
                <td style="white-space:nowrap">
                  <a class="btn btn-secondary btn-sm" href="${api.exportEmaUrl(project.id, cm.eplan_file)}" style="margin-right:4px">.ema XML</a>
                  <button class="btn btn-danger-ghost" data-del-macro="${(cm.id)}" type="button">${t("btnDelete")}</button>
                </td>
              </tr>`
              )}
          </tbody>
        </table>
      </div>`
    : html`<p style="margin:8px 0 0;font-size:12px;color:var(--ink-muted)">${isKo ? "등록된 사내 커스텀 .ema 매크로가 없습니다. 아래에서 등록하면 해당 부하유형의 EPLAN AML / 회로도 / .ema XML에 자동 매핑됩니다." : "No company custom .ema overrides yet. Add one below to override default EPLAN macro mappings across AML, schematics, and .ema XML exports."}</p>`;

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${t("v1ProfileTitle")}</h2>
            <p class="panel-subtitle">${t("v1ProfileSub")}</p>
          </div>
          <span class="tag-pill">${(project.id)}</span>
        </div>
        <div class="panel-body">
          <div class="settings-grid">
            <div class="field-group">
              <label class="field-label" for="inpProjName">${t("lblProjectName")}</label>
              <input id="inpProjName" class="input" value="${(project.name)}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpClient">${t("lblClient")}</label>
              <input id="inpClient" class="input" value="${(project.client)}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="selStandard">${t("lblStandard")}</label>
              <select id="selStandard" class="input">
                ${["IEC 60204-1", "KS C IEC 60364", "UL 508A"]
                  .map((s) => html`<option value="${s}" ${project.settings.standard_profile === s ? "selected" : ""}>${s}</option>`)}
              </select>
            </div>
            <div class="field-group">
              <label class="field-label" for="selPowerSys">${t("lblPowerSys")}</label>
              <select id="selPowerSys" class="input">
                <option value="3P_380V_60Hz" ${project.settings.power_system === "3P_380V_60Hz" ? "selected" : ""}>3P 380V 60Hz</option>
                <option value="3P_440V_60Hz" ${project.settings.power_system === "3P_440V_60Hz" ? "selected" : ""}>3P 440V 60Hz</option>
                <option value="3P_480V_60Hz" ${project.settings.power_system === "3P_480V_60Hz" ? "selected" : ""}>3P 480V 60Hz (UL 508A)</option>
                <option value="3P_220V_60Hz" ${project.settings.power_system === "3P_220V_60Hz" ? "selected" : ""}>3P 220V 60Hz</option>
                <option value="1P_220V_60Hz" ${project.settings.power_system === "1P_220V_60Hz" ? "selected" : ""}>1P 220V 60Hz</option>
              </select>
            </div>
            <div class="field-group">
              <label class="field-label" for="inpAmbient">${t("lblAmbient")}</label>
              <input id="inpAmbient" class="input mono" type="number" min="10" max="55" value="${project.settings.ambient_temp_c}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpMaxTemp">${isKo ? "반내 최고 허용온도 (°C)" : "Max Internal Temp (°C)"}</label>
              <input id="inpMaxTemp" class="input mono" type="number" min="25" max="60" value="${project.settings.max_internal_temp_c}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpSpare">${t("lblSpare")}</label>
              <input id="inpSpare" class="input mono" type="number" min="0" max="50" step="5" value="${Math.round(project.settings.io_spare_ratio * 100)}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpTxKva">${isKo ? "수전 변압기 (kVA · IEC 60909)" : "Supply Tx (kVA · IEC 60909)"}</label>
              <input id="inpTxKva" class="input mono" type="number" min="50" max="5000" step="50" value="${project.settings.supply_transformer_kva}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpTxZ">${isKo ? "변압기 %Z / 간선(m)" : "Tx %Z / Feeder (m)"}</label>
              <div style="display:flex;gap:6px">
                <input id="inpTxZ" class="input mono" type="number" min="2" max="12" step="0.5" value="${project.settings.supply_impedance_pct}" style="width:50%" title="Transformer %Z" />
                <input id="inpFeederM" class="input mono" type="number" min="1" max="500" step="5" value="${project.settings.feeder_length_m}" style="width:50%" title="Main Feeder Length (m)" />
              </div>
            </div>
            <div class="field-group">
              <label class="field-label" for="inpFeederSq">${isKo ? "인입 간선 굵기 (SQ)" : "Supply Feeder (mm²)"}</label>
              <input id="inpFeederSq" class="input mono" type="number" min="1.5" max="1000" step="any" value="${project.settings.feeder_sq_mm2 ?? ""}" placeholder="${isKo ? "미입력 시 계산값 가정" : "empty: calculated size assumed"}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="inpSccr">${isKo ? "인증 SCCR (kA, UL 508A)" : "Certified SCCR (kA, UL 508A)"}</label>
              <input id="inpSccr" class="input mono" type="number" min="0.1" max="200" step="any" value="${project.settings.declared_sccr_ka ?? ""}" placeholder="${isKo ? "시험·인증값이 있을 때만" : "only if tested or certified"}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="selInstallType">${isKo ? "외함 설치형태 (IEC 60890)" : "Enclosure Install (IEC 60890)"}</label>
              <select id="selInstallType" class="input">
                <option value="freestanding_all_open" ${(project.settings.enclosure_install_type || "freestanding_all_open") === "freestanding_all_open" ? "selected" : ""}>${isKo ? "자립형 (사방 개방)" : "Freestanding (All Sides Open)"}</option>
                <option value="wall_mounted" ${project.settings.enclosure_install_type === "wall_mounted" ? "selected" : ""}>${isKo ? "벽부형 (후면 밀착)" : "Wall-Mounted (Rear Covered)"}</option>
                <option value="bayed_side_by_side" ${project.settings.enclosure_install_type === "bayed_side_by_side" ? "selected" : ""}>${isKo ? "열반 연립형 (측면 밀착)" : "Bayed Side-by-Side"}</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="panel">
          <div class="panel-header">
            <div>
              <h2 class="panel-title">${t("v1ImportLoadsTitle")}</h2>
              <p class="panel-subtitle">${t("v1ImportLoadsSub")}</p>
            </div>
            <a class="btn btn-secondary btn-sm" href="${api.templateUrl("loads_csv")}">${t("btnLoadTpl")}</a>
          </div>
          <div class="panel-body">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <input id="inpLoadsFile" type="file" accept=".xlsx,.csv" style="flex:1;min-width:170px;font-size:12px" />
              <select id="selImportMode" class="input" style="width:120px">
                <option value="replace">${t("optReplace")}</option>
                <option value="append">${t("optAppend")}</option>
              </select>
              <button id="btnUploadLoads" class="btn btn-primary btn-sm" type="button">${t("btnImportLoads")}</button>
            </div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-header">
            <div>
              <h2 class="panel-title">${t("v1CatalogTitle")}</h2>
              <p class="panel-subtitle">${t("v1CatalogSubPrefix")} <strong>${customCatalog.length}</strong> (MCCB · MC · VFD · Servo · SMPS)</p>
            </div>
            <div style="display:flex;gap:6px">
              <a class="btn btn-secondary btn-sm" href="${api.templateUrl("catalog_csv")}">${t("btnCatTpl")}</a>
              ${customCatalog.length ? html`<button id="btnClearCatalog" class="btn btn-danger-ghost" type="button">${t("btnReset")}</button>` : ""}
            </div>
          </div>
          <div class="panel-body">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              <input id="inpCatalogFile" type="file" accept=".xlsx,.csv" style="flex:1;min-width:170px;font-size:12px" />
              <button id="btnUploadCatalog" class="btn btn-primary btn-sm" type="button">${t("btnImportCat")}</button>
            </div>
            ${catalogListHtml}
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${isKo ? "표준 EPLAN 회로 매크로 라이브러리 (1-Click 모듈 조립)" : "Standard EPLAN Circuit Macro Library (1-Click Module Assembly)"}</h2>
            <p class="panel-subtitle">${isKo ? "자주 쓰는 전장·제어 회로를 클릭해 부하·I/O·BOM·회로도를 즉시 조립합니다." : "Insert standardized EPLAN circuit macros (.ema) with pre-configured protection, I/O, and BOM specs."}</p>
          </div>
          <span class="tag-pill">${macros.length} ${isKo ? "개 표준 매크로" : "Standard Macros"}</span>
        </div>
        <div class="panel-body">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px">
            ${macros
              .map(
                (m) => html`
              <div style="border:1px solid var(--border-subtle);border-radius:var(--radius-sm);padding:10px 12px;background:var(--bg-subtle);display:flex;flex-direction:column;gap:6px">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
                  <span class="tag-pill">${(m.category)}</span>
                  <span class="mono" style="font-size:10.5px;color:var(--accent-blue)">${(m.eplan_file)}</span>
                </div>
                <strong style="font-size:13px">${(isKo ? m.name_ko : m.name_en)}</strong>
                <span style="font-size:11.5px;color:var(--ink-secondary);flex:1">${(isKo ? m.description_ko : m.description_en)}</span>
                <button class="btn btn-secondary btn-sm" data-apply-macro="${(m.macro_id)}" type="button">+ ${isKo ? "프로젝트에 삽입" : "Insert Macro"}</button>
              </div>`
              )}
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${isKo ? "사내 EPLAN Electric P8 .ema 매크로 템플릿 에디터" : "Company EPLAN Electric P8 .ema Macro Library Editor"}</h2>
            <p class="panel-subtitle">${isKo ? "제조사/조직별 사내 표준 .ema 파일 경로, Variant(A~P), Placeholder 변수 매핑을 관리하고 EPLAN용 .ema XML을 즉시 생성합니다." : "Map company-standard .ema macro paths, Variants (A–P), and Placeholder variables for EPLAN AML & .ema XML generation."}</p>
          </div>
          <a class="btn btn-secondary btn-sm" href="${api.exportEmaUrl(project.id)}">${isKo ? "현재 프로젝트 .ema 다운로드" : "Download .ema XML"}</a>
        </div>
        <div class="panel-body">
          <div style="display:grid;grid-template-columns:120px 150px 1fr 80px 160px auto;gap:8px;align-items:end">
            <div class="field-group">
              <label class="field-label" for="emaCode">${isKo ? "매크로 코드" : "Macro Code"}</label>
              <input id="emaCode" class="input mono" placeholder="STD-VFD-01" />
            </div>
            <div class="field-group">
              <label class="field-label" for="emaLoadType">${isKo ? "대상 부하유형" : "Load Type"}</label>
              <select id="emaLoadType" class="input">
                ${LOAD_TYPE_KEYS.map((k) => html`<option value="${k}">${t("lt_" + k)}</option>`)}
              </select>
            </div>
            <div class="field-group">
              <label class="field-label" for="emaFile">EPLAN .ema ${isKo ? "파일명/경로" : "File Path"}</label>
              <input id="emaFile" class="input mono" placeholder="$(MD_MACROS)\\Company\\VFD_3P_v2.ema" />
            </div>
            <div class="field-group">
              <label class="field-label" for="emaVar">Variant</label>
              <select id="emaVar" class="input mono">
                ${["A", "B", "C", "D", "E", "F"].map((v) => html`<option value="${v}">${v}</option>`)}
              </select>
            </div>
            <div class="field-group">
              <label class="field-label" for="emaName">${isKo ? "템플릿명" : "Template Name"}</label>
              <input id="emaName" class="input" placeholder="Company VFD Standard" />
            </div>
            <button id="btnSaveCustomMacro" class="btn btn-primary btn-sm" type="button">${isKo ? "매크로 저장" : "Save .ema"}</button>
          </div>
          ${customMacrosHtml}
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${t("v1LoadListTitle")}</h2>
            <p class="panel-subtitle">${t("v1LoadListSub")}</p>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            ${LOAD_TYPE_KEYS.map((k) => html`<button class="btn btn-secondary btn-sm" data-add-load="${k}" type="button">+ ${t("lt_" + k)}</button>`)}
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table load-table">
            <thead>
              <tr>
                <th>${t("thTag")}</th>
                <th>${t("thName")}</th>
                <th>${t("thType")}</th>
                <th class="num">${t("thKw")}</th>
                <th>${isKo ? "전압" : "Voltage"}</th>
                <th class="num">${t("thQty")}</th>
                <th class="num">${t("thCable")}</th>
                <th>${t("thOptions")}</th>
                <th class="num">${t("thRatedA")}</th>
                <th class="num">${t("thWireSq")}</th>
                <th class="num">${t("thBreaker")}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  const value = (id) => container.querySelector(`#${id}`).value.trim();
  const commitSettings = () => {
    const form = {
      name: value("inpProjName"),
      client: value("inpClient"),
      standard: value("selStandard"),
      power: value("selPowerSys"),
      spare: value("inpSpare"),
      feederSq: value("inpFeederSq"),
      sccr: value("inpSccr"),
      install: value("selInstallType"),
      numbers: Object.entries(SETTING_INPUTS).map(([id, key]) => [key, value(id)]),
    };
    onUpdateProject((next) => {
      const s = next.settings;
      const before = supplyOf(s);
      next.name = form.name || next.name;
      next.client = form.client;
      s.standard_profile = form.standard;
      s.power_system = form.power;
      s.enclosure_install_type = form.install;
      // Out-of-range numbers are refused by the server with a message instead of being changed silently
      if (form.spare !== "") s.io_spare_ratio = Number(form.spare) / 100;
      for (const [key, text] of form.numbers) if (text !== "") s[key] = Number(text);
      s.feeder_sq_mm2 = form.feederSq === "" ? null : Number(form.feederSq);
      s.declared_sccr_ka = form.sccr === "" ? null : Number(form.sccr);
      // Loads connected directly to the supply follow a change of the supply voltage
      const after = supplyOf(s);
      for (const load of next.loads) {
        if (!POWER_TYPES.includes(load.load_type) || load.voltage !== before.voltage) continue;
        load.voltage = after.voltage;
        load.phases = Math.min(load.phases, after.phases);
      }
    });
  };

  ["inpProjName", "inpClient", "selStandard", "selPowerSys", "inpSpare", "inpFeederSq", "inpSccr", "selInstallType", ...Object.keys(SETTING_INPUTS)].forEach((id) => {
    container.querySelector(`#${id}`).addEventListener("change", commitSettings);
  });

  container.querySelector("#btnSaveCustomMacro").addEventListener("click", async () => {
    const macro_code = container.querySelector("#emaCode").value.trim();
    const eplan_file = container.querySelector("#emaFile").value.trim();
    const target_load_type = container.querySelector("#emaLoadType").value;
    const variant = container.querySelector("#emaVar").value;
    const name = container.querySelector("#emaName").value.trim() || `${macro_code} (${target_load_type})`;
    if (!macro_code || !eplan_file) {
      showToast(isKo ? "매크로 코드와 .ema 파일 경로를 입력하세요." : "Enter both Macro Code and EPLAN .ema file path.");
      return;
    }
    try {
      await api.saveCustomMacro({
        tenant_id: project.tenant_id,
        macro_code,
        eplan_file,
        variant,
        representation_type: "Multi-line",
        target_load_type,
        name,
        description: `Company template mapped to ${target_load_type}`,
        placeholder_vars: {
          "<DeviceTag>": "{iec_device_tag}",
          "<MCCB_Part>": "{breaker_part}",
          "<Drive_or_MC>": "{drive_or_mc}",
          "<Wire_SQ>": "{wire_sq}",
        },
      });
      showToast(isKo ? `사내 EPLAN 매크로 ${macro_code} 저장 완료` : `Saved company EPLAN macro ${macro_code} (Var ${variant})`);
      await onReloadDesign();
    } catch (err) {
      showToast(err.message);
    }
  });

  container.querySelectorAll("[data-del-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api.deleteCustomMacro(btn.dataset.delMacro);
        showToast(isKo ? "사내 매크로 매핑을 삭제했습니다." : "Deleted custom EPLAN macro mapping.");
        await onReloadDesign();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  container.querySelector("#btnUploadLoads").addEventListener("click", async () => {
    const file = container.querySelector("#inpLoadsFile").files?.[0];
    if (!file) {
      showToast(isKo ? "Excel(.xlsx) 또는 CSV 부하표 파일을 선택하세요." : "Please select an Excel (.xlsx) or CSV load schedule file.");
      return;
    }
    const mode = container.querySelector("#selImportMode").value;
    if (mode === "replace" && project.loads.length) {
      const ok = await askConfirm(
        isKo ? "기존 부하를 모두 바꿀까요?" : "Replace every existing load?",
        isKo ? `현재 부하 ${project.loads.length}건이 삭제되고 파일 내용으로 바뀝니다.` : `The current ${project.loads.length} loads are removed and replaced by the file.`,
        isKo ? "바꾸기" : "Replace"
      );
      if (!ok) return;
    }
    try {
      const res = await api.importLoadsFile(project.id, file, mode);
      showToast(isKo ? `부하표 임포트 완료 (${res.imported_count}개 유닛)` : `Imported ${res.imported_count} load units.`);
      showNotice(isKo ? `부하표 가져오기: 확인할 항목 (제외 ${res.skipped_rows}행)` : `Load import: items to check (${res.skipped_rows} rows skipped)`, res.warnings);
      await onReloadDesign(res.design);
    } catch (err) {
      showToast(err.message);
    }
  });

  container.querySelector("#btnUploadCatalog").addEventListener("click", async () => {
    const file = container.querySelector("#inpCatalogFile").files?.[0];
    if (!file) {
      showToast(isKo ? "사내 부품 DB(.xlsx/.csv) 파일을 선택하세요." : "Please select a company catalog (.xlsx/.csv) file.");
      return;
    }
    try {
      const res = await api.importCatalogFile(file, project.tenant_id);
      showToast(isKo ? `사내 부품 DB ${res.imported_count}건 등록 완료` : `Registered ${res.imported_count} custom catalog items.`);
      showNotice(isKo ? "부품 DB 가져오기: 확인할 항목" : "Catalog import: items to check", res.warnings);
      await onReloadDesign();
    } catch (err) {
      showToast(err.message);
    }
  });

  const btnClear = container.querySelector("#btnClearCatalog");
  if (btnClear) {
    btnClear.addEventListener("click", async () => {
      const ok = await askConfirm(
        isKo ? "사내 부품 DB를 모두 삭제할까요?" : "Delete the whole company catalog?",
        isKo ? `조직 전체가 쓰는 부품 ${customCatalog.length}건이 삭제되고, 모든 프로젝트의 선정 결과가 바뀔 수 있습니다.` : `${customCatalog.length} items used by the whole organization are deleted. Selections in every project may change.`,
        t("btnDelete")
      );
      if (!ok) return;
      try {
        await api.deleteCustomCatalogItem("__ALL__", project.tenant_id);
        showToast(isKo ? "사내 부품 DB를 초기화했습니다." : "Cleared custom company catalog.");
        await onReloadDesign();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  container.querySelectorAll("[data-del-cat]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api.deleteCustomCatalogItem(btn.dataset.delCat);
        await onReloadDesign();
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  // 1-Click Standard EPLAN Macro insertion
  container.querySelectorAll("[data-apply-macro]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const macroId = btn.dataset.applyMacro;
      try {
        const updatedDesign = await api.applyMacro(project.id, macroId);
        showToast(isKo ? `표준 매크로 ${macroId} 삽입 완료 (회로도·BOM·I/O 자동 갱신)` : `Inserted macro ${macroId} — BOM, I/O & schematics updated.`);
        await onReloadDesign(updatedDesign);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  // Loads are found by id: the list may have changed while an earlier edit was being saved
  const editLoad = (idx, change) => {
    const { id } = project.loads[idx];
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

  container.querySelectorAll("[data-field]").forEach((el) => {
    el.addEventListener("change", () => {
      const { field } = el.dataset;
      const text = el.value.trim();
      const { checked } = el;
      editLoad(Number(el.dataset.idx), (load) => {
        if (el.type === "checkbox") load[field] = checked;
        else if (el.type === "number") load[field] = text === "" ? load[field] : Number(text);
        else if (field === "supply") [load.voltage, load.phases] = text.split("/").map(Number);
        else if (field === "load_type") changeType(load, text);
        else load[field] = text;
      });
    });
  });

  container.querySelectorAll("[data-detail]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = Number(btn.dataset.detail);
      const load = project.loads[idx];
      const power = POWER_TYPES.includes(load.load_type);
      const v = await askForm({
        title: `${load.tag} · ${load.name}`,
        fields: [
          ...(power
            ? [
                { name: "power_factor", label: isKo ? "역률 (명판값)" : "Power factor (nameplate)", type: "number", value: load.power_factor, required: true },
                { name: "efficiency", label: isKo ? "효율 (명판값)" : "Efficiency (nameplate)", type: "number", value: load.efficiency, required: true },
                { name: "demand_factor", label: isKo ? "수용률 (0.1 초과, 1 이하)" : "Demand factor (above 0.1, up to 1)", type: "number", value: load.demand_factor, required: true },
              ]
            : []),
          {
            name: "notes",
            label: isKo ? "비고" : "Notes",
            type: "textarea",
            value: load.notes,
            hint: load.notes.includes("[가정]") ? (isKo ? "값을 확인했으면 [가정] 문구를 지우세요. 검증 경고에서 빠집니다." : "Once the value is confirmed, delete the [가정] text to clear the warning.") : "",
          },
        ],
        submitLabel: isKo ? "저장" : "Save",
      });
      if (!v) return;
      editLoad(idx, (next) => {
        next.notes = v.notes.trim();
        if (power) for (const key of ["power_factor", "efficiency", "demand_factor"]) next[key] = Number(v[key]);
      });
    });
  });

  container.querySelectorAll("[data-remove]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const { id, tag, name } = project.loads[Number(btn.dataset.remove)];
      if (!(await askConfirm(isKo ? "이 부하를 삭제할까요?" : "Delete this load?", `${tag} · ${name}`, t("btnDelete")))) return;
      onUpdateProject((next) => {
        next.loads = next.loads.filter((u) => u.id !== id);
      });
    });
  });

  // The dialog asks for the engineering values, so a new load never starts with invented ones
  container.querySelectorAll("[data-add-load]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const type = btn.dataset.addLoad;
      const power = POWER_TYPES.includes(type);
      const v = await askForm({
        title: `+ ${t("lt_" + type)}`,
        fields: [
          { name: "tag", label: t("thTag"), value: uniqueTag(project.loads, TAG_PREFIX[type]), required: true },
          { name: "name", label: t("thName"), required: true },
          ...(power ? [{ name: "power_kw", label: t("thKw"), type: "number", required: true }] : []),
          { name: "quantity", label: t("thQty"), type: "number", value: 1, required: true },
          { name: "cable_length_m", label: t("thCable"), type: "number", required: true },
          ...(type === "safety_circuit" ? [{ name: "safety_level", label: "PL", options: ["PLc", "PLd", "PLe"].map((x) => [x, x]), value: "PLd", hint: isKo ? "위험성 평가(ISO 13849-1)로 정한 요구 등급" : "Required level from the risk assessment (ISO 13849-1)" }] : []),
        ],
        submitLabel: isKo ? "추가" : "Add",
        onSubmit: (form) => {
          if (project.loads.some((u) => u.tag === form.tag.trim())) throw new Error(isKo ? "이미 있는 태그입니다." : "This tag already exists.");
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
  });
}
