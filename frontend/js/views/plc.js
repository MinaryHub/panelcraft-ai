/** Step 3: PLC rack, interlock generator, I/O list and Structured Text. */

import { api } from "../api.js";
import { copyText, html, mount, on, options, toast } from "../dom.js";
import { getLang, tr } from "../i18n.js";
import { exportButton, panel, table } from "../ui.js";

const TYPES = ["DI", "DO", "AI", "AO"];
const filter = { type: "", text: "" };
const interlocks = new Map(); // project id -> { text, result }
let interlock;

const EXAMPLES = [
  {
    name: ["Conveyor line", "컨베이어 라인"],
    text: [
      "On E-Stop, immediately stop all conveyors and servos and turn on the red tower lamp and buzzer. Stop the line on any inverter fault or overload. Reset manually.",
      "비상정지 시 모든 컨베이어와 서보를 즉시 정지하고 적색 경광등과 부저를 켠다. 인버터 이상이나 과부하 시 라인을 정지한다. 수동으로 리셋한다.",
    ],
  },
  {
    name: ["Heater protection", "히터 보호"],
    text: [
      "If a heater reports overtemperature, switch off the heater outputs and latch the alarm until the reset button is pressed. On E-Stop switch off all drives and heaters.",
      "히터 과승온 시 히터 출력을 차단하고 리셋 버튼을 누를 때까지 알람을 유지한다. 비상정지 시 모든 드라이브와 히터를 차단한다.",
    ],
  },
];

const typeTag = (type) => html`<span class="tag-pill pill-${type.toLowerCase()}">${type}</span>`;

function rackPanel({ project, plc_modules: modules, plc_channels: channels }) {
  return panel({
    title: tr("PLC rack", "PLC 랙 구성"),
    subtitle: tr(
      `${project.settings.plc_vendor} · ${modules.length} modules · ${channels.length} I/O points · ${Math.round(project.settings.io_spare_ratio * 100)} % spare`,
      `${project.settings.plc_vendor} · 모듈 ${modules.length}개 · I/O ${channels.length}점 · 예비율 ${Math.round(project.settings.io_spare_ratio * 100)} %`,
    ),
    actions: [exportButton("plcopen_xml", "PLCopen XML"), exportButton("plc_st", "ST"), exportButton("eplan_aml", "EPLAN AML")],
    body: html`<div class="plc-rack" data-scroll="rack" tabindex="0">${modules.map((m) => html`
      <div class="plc-slot">
        <div class="plc-slot-head"><span>${tr("Slot", "슬롯")} ${m.slot}</span>${TYPES.includes(m.module_type) ? typeTag(m.module_type) : html`<span class="tag-pill">${m.module_type}</span>`}</div>
        <div class="plc-slot-pn">${m.part_number}</div>
        ${m.channels > 0
          ? html`<progress max="${m.channels}" value="${m.used_channels}" aria-label="${tr("Used channels", "사용 채널")}"></progress>
              <div class="small">${m.used_channels} / ${m.channels} ${tr("used", "점 사용")}</div>
              <div class="mono small">${m.start_address} – ${m.end_address}</div>`
          : html`<div class="small muted">${m.description}</div>`}
      </div>`)}</div>`,
  });
}

function interlockResult(result) {
  return html`
    ${result.notes.length > 0 && html`<ul class="notes">${result.notes.map((n) => html`<li>${n}</li>`)}</ul>`}
    ${table(
      [[tr("Alarm", "알람"), "mono"], tr("Condition", "조건"), tr("Action", "조치"), tr("Reset", "리셋"), [tr("I/O", "관련 I/O"), "mono"]],
      result.alarms.map((a) => [a.alarm_code, a.condition, a.action, a.reset_policy, a.related_io.join(", ")]),
      { empty: tr("No alarms.", "알람이 없습니다.") },
    )}
    <div class="code-head">
      <span class="muted">${tr("Check and simulate the code before you load it into a PLC.", "PLC에 적용하기 전에 코드를 검토하고 시뮬레이션하세요.")} (${result.engine_used})</span>
      <button type="button" class="btn btn-secondary btn-sm" data-copy="interlock">${tr("Copy", "복사")}</button>
    </div>
    <pre class="code-block" tabindex="0">${result.st_code}</pre>`;
}

function interlockPanel() {
  const index = getLang() === "ko" ? 1 : 0;
  return panel({
    title: tr("Interlock generator", "인터록 생성"),
    subtitle: tr("Describe the interlocks and alarms. The code uses the symbols of the I/O list below.", "인터록과 알람을 문장으로 적으면 아래 I/O 목록의 심볼로 ST 코드를 만듭니다."),
    body: html`
      <div class="chips"><span class="muted">${tr("Examples", "예시")}</span>
        ${EXAMPLES.map((e, i) => html`<button type="button" class="chip-btn" data-example="${i}">${e.name[index]}</button>`)}
      </div>
      <textarea class="input" id="interlockText" rows="3" maxlength="20000" aria-label="${tr("Interlock requirements", "인터록 요구사항")}"
        placeholder="${tr("For example: On E-Stop, stop all drives and turn on the buzzer.", "예: 비상정지 시 모든 드라이브를 정지하고 부저를 켠다.")}">${interlock.text}</textarea>
      <div><button type="button" class="btn btn-primary" data-action="generate">${tr("Generate code", "코드 생성")}</button></div>
      <div id="interlockResult" class="stack" aria-live="polite">${interlock.result && interlockResult(interlock.result)}</div>`,
  });
}

function channelTable(channels) {
  const words = filter.text.toLowerCase();
  const rows = channels.filter((ch) =>
    (!filter.type || ch.io_type === filter.type)
    && [ch.plc_address, ch.symbol, ch.unit_tag, ch.signal_name, ch.wire_number, ch.terminal_tag].some((v) => v.toLowerCase().includes(words)));
  return table(
    [
      tr("Type", "구분"), [tr("Address", "주소"), "mono"], [tr("Symbol", "심볼"), "mono"], [tr("Slot", "슬롯"), "mono"], [tr("Terminal", "단자"), "mono"],
      [tr("Wire", "선번"), "mono"], [tr("Device", "기기"), "mono"], tr("Signal", "신호"), [tr("Level", "전압"), "mono"],
    ],
    rows.map((ch) => [
      typeTag(ch.io_type), html`<strong>${ch.plc_address}</strong>`, ch.symbol, `${ch.slot}.${String(ch.point_index).padStart(2, "0")}`, ch.terminal_tag,
      ch.wire_number, ch.unit_tag, ch.signal_name, ch.voltage,
    ]),
    { empty: tr("No matching signals.", "일치하는 신호가 없습니다."), scroll: "channels" },
  );
}

export function renderPlc(container, design) {
  const { project, plc_channels: channels, plc_st_code: code } = design;
  if (!interlocks.has(project.id)) interlocks.set(project.id, { text: "", result: null });
  interlock = interlocks.get(project.id);
  const count = (type) => channels.filter((c) => c.io_type === type).length;

  const root = mount(container, html`
    ${rackPanel(design)}
    ${panel({
      title: tr("I/O list", "I/O 목록"),
      actions: html`
        <select class="input" id="ioType" aria-label="${tr("Signal type", "신호 구분")}">
          ${options([["", tr(`All (${channels.length})`, `전체 (${channels.length})`)], ...TYPES.map((t) => [t, `${t} (${count(t)})`])], filter.type)}
        </select>
        <input class="input" type="search" id="ioSearch" value="${filter.text}" placeholder="${tr("Search address, tag, signal", "주소·태그·신호 검색")}" aria-label="${tr("Search", "검색")}" />
        ${exportButton("io_csv", "CSV")}`,
      content: html`<div id="ioTable">${channelTable(channels)}</div>`,
    })}
    ${interlockPanel()}
    ${panel({
      title: tr("PLC program (IEC 61131-3 ST)", "PLC 프로그램 (IEC 61131-3 ST)"),
      actions: html`<button type="button" class="btn btn-secondary btn-sm" data-copy="program">${tr("Copy", "복사")}</button>${exportButton("plc_st", tr("Download", "내려받기"), { primary: true })}`,
      body: html`<pre class="code-block" data-scroll="code" tabindex="0">${code}</pre>`,
    })}`);

  const ioTable = root.querySelector("#ioTable");
  const showChannels = () => mount(ioTable, channelTable(channels));
  root.querySelector("#ioType").addEventListener("change", (evt) => {
    filter.type = evt.target.value;
    showChannels();
  });
  root.querySelector("#ioSearch").addEventListener("input", (evt) => {
    filter.text = evt.target.value.trim();
    showChannels();
  });

  const text = root.querySelector("#interlockText");
  text.addEventListener("input", () => (interlock.text = text.value));
  on(root, "click", "[data-example]", (el) => {
    text.value = EXAMPLES[el.dataset.example].text[getLang() === "ko" ? 1 : 0];
    interlock.text = text.value;
  });
  on(root, "click", "[data-action=generate]", async (el) => {
    if (!text.value.trim()) {
      text.focus();
      toast(tr("Describe the interlocks first.", "먼저 인터록 조건을 입력하세요."), { type: "error" });
      return;
    }
    const current = interlock;
    el.disabled = true;
    el.textContent = tr("Generating…", "생성 중…");
    try {
      current.result = await api.interlock(project.id, text.value.trim());
      const box = document.getElementById("interlockResult");
      if (box && current === interlock) mount(box, interlockResult(current.result));
    } catch (err) {
      toast(err.message, { type: "error" });
    } finally {
      el.disabled = false;
      el.textContent = tr("Generate code", "코드 생성");
    }
  });

  on(root, "click", "[data-copy]", async (el) => {
    try {
      await copyText(el.dataset.copy === "program" ? code : interlock.result.st_code);
      toast(tr("Copied.", "복사했습니다."), { type: "success" });
    } catch (err) {
      toast(err.message, { type: "error" });
    }
  });
}
