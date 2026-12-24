/** New project: from a specification with a preview of the result, or empty. */

import { api } from "../api.js";
import { html, mount, on, openDialog } from "../dom.js";
import { getLang, loadTypeName, tr } from "../i18n.js";
import { DOCUMENT_LANGUAGES, PLCS, POWER_SYSTEMS, STANDARDS, VENDORS, field, select, supplyOf, table } from "../ui.js";
import { createProject, newProjectId, state, tenant } from "../workspace.js";

const EXAMPLES = [
  {
    name: ["Conveyor line", "컨베이어 라인"],
    text: [
      "3P 380V 60Hz, Inverter Conveyor 1.5kW 4 units, Lift Servo 750W 2 axes, Preheat Heater 3kW 1 unit, Solenoid Valve 12 ea, Proximity Sensor 16 ea, E-Stop 2 units PLd",
      "3상 380V, 컨베이어 인버터 1.5kW 4대, 리프트 서보 750W 2축, 예열 히터 3kW 1대, 솔레노이드 밸브 12개, 근접센서 16개, 비상정지 2개소 PLd",
    ],
  },
  {
    name: ["Process skid", "공정 설비"],
    text: [
      "3P 440V, Schneider, Siemens PLC, Circulation Pump Inverter 3.7kW 2 units, Blower Motor 5.5kW 1 unit, Drying Heater 6kW 2 units, Valves 16 ea, Sensors 24 ea, E-Stop 3 units PLe",
      "3상 440V, 슈나이더, 지멘스 PLC, 순환펌프 인버터 3.7kW 2대, 송풍 모터 5.5kW 1대, 건조 히터 6kW 2대, 밸브 16개, 센서 24개, 비상정지 3개소 PLe",
    ],
  },
];

function emptyProject(name, client) {
  const org = tenant();
  const northAmerica = org.default_standard === "UL 508A";
  return {
    id: newProjectId(),
    tenant_id: org.id,
    name,
    client,
    settings: {
      standard_profile: org.default_standard,
      power_system: northAmerica ? "3P_480V_60Hz" : "3P_380V_60Hz",
      preferred_vendor: org.default_vendor,
      plc_vendor: org.default_plc,
      document_language: getLang(),
    },
    loads: [],
  };
}

function inputStep(draft) {
  const index = getLang() === "ko" ? 1 : 0;
  return html`
    <div class="grid-2">
      ${field(tr("Project name", "프로젝트명"), html`<input class="input" name="name" value="${draft.name}" maxlength="200" required />`)}
      ${field(tr("Client / line", "고객사 / 라인"), html`<input class="input" name="client" value="${draft.client}" maxlength="200" />`)}
    </div>
    ${field(tr("Specification", "사양"), html`<textarea class="input" name="spec" rows="6" maxlength="100000"
      placeholder="${tr("List the supply, the loads with power and quantity, vendors and safety level.", "주전원, 용량과 수량이 있는 부하, 제조사, 안전 등급을 적으세요.")}">${draft.spec}</textarea>`)}
    <div class="chips"><span class="muted">${tr("Examples", "예시")}</span>
      ${EXAMPLES.map((e, i) => html`<button type="button" class="chip-btn" data-example="${i}">${e.name[index]}</button>`)}</div>
    ${field(tr("Or a document", "또는 문서 파일"), html`<input class="input" type="file" name="file" accept=".pdf,.txt,.md" />`,
      tr("PDF with text, TXT or MD. A scanned PDF has to be converted with OCR first.", "텍스트가 있는 PDF, TXT, MD. 스캔 PDF는 먼저 OCR 변환이 필요합니다."))}`;
}

function previewStep({ suggested_project: p, extracted_notes: notes, confidence, engine_used: engine }) {
  const setting = (name, label, entries) => field(label, select(html`name="${name}"`, entries, p.settings[name]));
  return html`
    <p>${tr(`Found ${p.loads.length} loads`, `부하 ${p.loads.length}건을 찾았습니다`)}
      <span class="muted">(${engine}${confidence !== null && tr(`, ${Math.round(confidence * 100)} % of the ratings were stated in the text`, `, 정격·수량의 ${Math.round(confidence * 100)} %가 원문에 명시됨`)})</span></p>
    ${notes.length > 0 && html`<ul class="notes">${notes.map((n) => html`<li>${n}</li>`)}</ul>`}
    <div class="settings-grid">
      ${setting("power_system", tr("Supply", "주전원"), POWER_SYSTEMS)}
      ${setting("standard_profile", tr("Standard", "규격"), STANDARDS)}
      ${setting("preferred_vendor", tr("Vendor", "전장 제조사"), VENDORS)}
      ${setting("plc_vendor", "PLC", PLCS)}
      ${setting("document_language", tr("Language of the documents", "산출물 언어"), DOCUMENT_LANGUAGES)}
    </div>
    ${table(
      [[tr("Tag", "태그"), "mono"], tr("Description", "부하명"), tr("Type", "종류"), ["kW", "num"], [tr("Voltage", "전압"), "num"], [tr("Qty", "수량"), "num"]],
      p.loads.map((u) => [u.tag, u.name, loadTypeName(u.load_type), u.phases ? u.power_kw : "–", u.phases ? `${u.voltage} V ${u.phases}~` : "24 V DC", u.quantity]),
      { scroll: "preview" },
    )}
    <p class="muted">${tr("You can change every value after the project is created.", "프로젝트를 만든 뒤에도 모든 값을 바꿀 수 있습니다.")}</p>`;
}

export function openNewProject() {
  const draft = { name: tr("New control panel", "새 제어반"), client: "", spec: "" };
  let result = null;

  const dialog = openDialog({
    title: tr("New project", "새 프로젝트"),
    subtitle: tr("Describe the machine to get a first load list, or start empty.", "설비를 설명하면 부하 목록 초안을 만들어 드립니다. 빈 프로젝트로 시작할 수도 있습니다."),
    wide: true,
    submit: tr("Analyze", "분석"),
    cancel: tr("Cancel", "취소"),
    body: "",
    onSubmit: async ({ form, value, showError }) => {
      if (result) {
        const project = structuredClone(result.suggested_project);
        const before = supplyOf(project.settings.power_system);
        for (const name of Object.keys(project.settings)) if (form.elements[name]) project.settings[name] = value(name);
        const after = supplyOf(project.settings.power_system);
        for (const load of project.loads) {
          if (load.voltage === before.voltage && load.phases === before.phases) Object.assign(load, after);
        }
        await createProject({ ...project, name: draft.name, client: draft.client || project.client });
        return true;
      }
      readDraft();
      const file = form.elements.file.files[0];
      if (!file && !draft.spec) {
        showError(tr("Enter a specification or choose a document.", "사양을 입력하거나 문서를 선택하세요."));
        return false;
      }
      result = file
        ? await api.parseSpecFile(state.tenantId, file, draft.name)
        : await api.parseSpec({ prompt: draft.spec, tenant_id: state.tenantId, project_name: draft.name });
      show();
      return false;
    },
  });
  const body = dialog.el.querySelector(".modal-body");
  const extra = dialog.el.querySelector(".modal-extra");
  const submit = dialog.el.querySelector("[type=submit]");

  function readDraft() {
    for (const name of ["name", "client", "spec"]) draft[name] = dialog.value(name);
  }
  function show() {
    mount(body, result ? previewStep(result) : inputStep(draft));
    mount(extra, result
      ? html`<button type="button" class="btn btn-secondary" data-action="back">${tr("Back", "이전")}</button>`
      : html`<button type="button" class="btn btn-secondary" data-action="empty">${tr("Create empty project", "빈 프로젝트 만들기")}</button>`);
    submit.textContent = result ? tr("Create project", "프로젝트 만들기") : tr("Analyze", "분석");
  }
  show();

  on(dialog.el, "click", "[data-example]", (el) => {
    dialog.form.elements.spec.value = EXAMPLES[el.dataset.example].text[getLang() === "ko" ? 1 : 0];
  });
  on(dialog.el, "click", "[data-action]", (el) => {
    if (el.dataset.action === "back") {
      result = null;
      show();
    } else if (dialog.form.reportValidity()) {
      readDraft();
      dialog.busy(async () => {
        await createProject(emptyProject(draft.name, draft.client));
        dialog.close();
      });
    }
  });
}
