/** Step 3: PLC I/O list, modules, program and interlock drafts. */

import { api } from "../api.js";
import { html } from "../html.js";
import { tr } from "../i18n.js";
import { fold } from "../ui.js";

const TYPES = ["DI", "DO", "AI", "AO"];

function saveText(text, filename) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function renderIoPlcView(container, design, { showToast, canEdit }) {
  const { project, plc_modules: modules, plc_channels: channels, plc_st_code: stCode } = design;
  const typeName = { DI: tr("inputs", "입력"), DO: tr("outputs", "출력"), AI: tr("analog in", "아날로그 입력"), AO: tr("analog out", "아날로그 출력") };
  const counts = TYPES.map((type) => [type, channels.filter((c) => c.io_type === type).length]).filter(([, n]) => n);

  const rack = modules.map((m) => {
    const pct = m.channels > 0 ? Math.round((m.used_channels / m.channels) * 100) : 0;
    return html`
      <div class="plc-slot">
        <div class="plc-slot-head"><span>${tr("Slot", "슬롯")} ${m.slot}</span><span class="tag-pill pill-${m.module_type.toLowerCase()}">${m.module_type}</span></div>
        <div class="plc-slot-pn">${m.part_number}</div>
        ${
          m.channels > 0
            ? html`<div class="sub-text">${tr(`${m.used_channels} of ${m.channels} used`, `${m.channels}점 중 ${m.used_channels}점 사용`)}</div>
                <div class="plc-slot-bar"><div class="plc-slot-fill" style="width:${pct}%"></div></div>
                <div class="mono sub-text">${m.start_address} ~ ${m.end_address}</div>`
            : html`<div class="sub-text">${m.manufacturer}</div>`
        }
      </div>`;
  });

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">${tr("I/O list", "입출력 목록")} <span class="text-muted">${channels.length}</span></h2>
          <div class="btn-row">
            <div class="sheet-tabs" id="ioTypeFilter">
              <button type="button" class="sheet-tab active" data-io-type="">${tr("All", "전체")} ${channels.length}</button>
              ${counts.map(([type, n]) => html`<button type="button" class="sheet-tab" data-io-type="${type}">${typeName[type]} ${n}</button>`)}
            </div>
            <input id="ioSearchInput" class="input" type="search" placeholder="${tr("Search", "주소·태그·신호 찾기")}" style="width:180px" />
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "io_csv")}">${tr("Download list", "목록 내려받기")}</a>
          </div>
        </div>
        <div class="table-wrap" style="max-height:460px;overflow-y:auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>${tr("Type", "구분")}</th>
                <th>${tr("PLC address", "PLC 주소")}</th>
                <th>${tr("Load", "부하")}</th>
                <th>${tr("Signal", "신호")}</th>
                <th>${tr("Terminal", "단자")}</th>
                <th>${tr("Wire no.", "전선 번호")}</th>
                <th>${tr("Slot", "슬롯")}</th>
                <th>${tr("Level", "전압")}</th>
              </tr>
            </thead>
            <tbody id="ioTableBody"></tbody>
          </table>
        </div>
      </div>

      ${fold("rack", tr("PLC modules", "PLC 모듈 구성"), tr(`${project.settings.plc_vendor}, ${modules.length} modules, ${Math.round(project.settings.io_spare_ratio * 100)}% spare`, `${project.settings.plc_vendor}, 모듈 ${modules.length}개, 예비 ${Math.round(project.settings.io_spare_ratio * 100)}%`), html`<div class="plc-rack">${rack}</div>`)}

      ${canEdit ? fold(
        "interlock",
        tr("Interlock draft", "인터록 초안 만들기"),
        tr("Describe the conditions in words and get alarms and ST code", "조건을 글로 적으면 알람 목록과 ST 코드 초안을 만듭니다"),
        html`
          <div class="stack-gap">
            <div class="preset-chips">
              <span class="chip-label">${tr("Examples:", "예시:")}</span>
              <button type="button" class="chip-btn" data-il-preset="${tr(
                "On E-Stop or safety door open, immediately stop all conveyors and servos and turn on red tower lamp & buzzer. Stop line on any inverter fault or overload. Require servo HOME complete before auto cycle start.",
                "비상정지 또는 안전문 열림 시 모든 컨베이어와 서보를 즉시 정지하고 적색 경광등과 부저를 켠다. 인버터 이상이나 과부하 시 라인을 정지한다. 서보 원점복귀가 끝나야 자동 운전을 시작한다."
              )}">${tr("Conveyors and servos", "컨베이어 · 서보")}</button>
              <button type="button" class="chip-btn" data-il-preset="${tr(
                "On E-Stop cut all drives and heaters immediately. If chamber heater exceeds 185C or OTP trips, cut heater SSR output and latch alarm until temperature drops and manual reset PB is pressed.",
                "비상정지 시 모든 구동기와 히터를 즉시 차단한다. 히터가 185C를 넘거나 과승온 보호가 동작하면 히터 SSR 출력을 끊고, 온도가 내려가고 리셋 버튼을 누를 때까지 알람을 유지한다."
              )}">${tr("Heater over-temperature", "히터 과승온")}</button>
            </div>
            <textarea id="txtInterlockReq" class="textarea-full" rows="3" placeholder="${tr("When … happens, stop …", "예: 비상정지 시 모든 모터를 정지한다")}"></textarea>
            <div class="btn-row"><button id="btnGenInterlock" class="btn btn-primary" type="button">${tr("Create draft", "초안 만들기")}</button></div>
            <div id="interlockOutput" hidden class="stack-gap"></div>
          </div>`
      ) : ""}

      ${fold(
        "st",
        tr("PLC code", "PLC 코드 (ST)"),
        tr("Framework for the program, to be completed and tested", "프로그램 뼈대입니다. 보완하고 시험한 뒤 쓰세요"),
        html`
          <div class="btn-row" style="margin-bottom:10px">
            <button id="btnCopySt" class="btn btn-secondary btn-sm" type="button">${tr("Copy", "복사")}</button>
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "plc_st")}">${tr("Download .st", ".st 내려받기")}</a>
          </div>
          <pre class="code-block" id="stCodePre">${stCode}</pre>`
      )}
    </div>`;

  // --- I/O list ---

  const tbody = container.querySelector("#ioTableBody");
  const searchEl = container.querySelector("#ioSearchInput");
  const typeButtons = [...container.querySelectorAll("[data-io-type]")];
  let ioType = "";

  const renderRows = () => {
    const q = searchEl.value.trim().toLowerCase();
    const rows = channels.filter(
      (ch) => (!ioType || ch.io_type === ioType) && [ch.plc_address, ch.unit_tag, ch.signal_name, ch.wire_number, ch.terminal_tag].some((x) => x.toLowerCase().includes(q))
    );
    tbody.innerHTML = html`${rows.map(
      (ch) => html`
        <tr>
          <td><span class="tag-pill pill-${ch.io_type.toLowerCase()}">${ch.io_type}</span></td>
          <td class="mono"><b>${ch.plc_address}</b></td>
          <td class="mono">${ch.unit_tag}</td>
          <td>${ch.signal_name}</td>
          <td class="mono">${ch.terminal_tag}</td>
          <td class="mono">${ch.wire_number}</td>
          <td class="mono">${ch.slot}.${String(ch.point_index).padStart(2, "0")}</td>
          <td>${ch.voltage}</td>
        </tr>`
    )}${rows.length ? "" : html`<tr><td colspan="8" class="text-muted">${tr("Nothing found", "찾은 항목이 없습니다")}</td></tr>`}`;
  };

  typeButtons.forEach((btn) =>
    btn.addEventListener("click", () => {
      ioType = btn.dataset.ioType;
      typeButtons.forEach((b) => b.classList.toggle("active", b === btn));
      renderRows();
    })
  );
  searchEl.addEventListener("input", renderRows);
  renderRows();

  container.querySelector("#btnCopySt").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(stCode);
      showToast(tr("Copied.", "복사했습니다."));
    } catch {
      showToast(tr("Select the text and copy it.", "글을 선택해 복사하세요."));
    }
  });

  // --- Interlock draft ---

  const reqText = container.querySelector("#txtInterlockReq");
  const output = container.querySelector("#interlockOutput");
  const btnGenerate = container.querySelector("#btnGenInterlock");
  if (!btnGenerate) return;

  container.querySelectorAll("[data-il-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      reqText.value = btn.dataset.ilPreset;
    });
  });

  btnGenerate.addEventListener("click", async () => {
    const text = reqText.value.trim();
    if (!text) {
      showToast(tr("Describe the conditions or choose an example.", "조건을 입력하거나 예시를 고르세요."));
      return;
    }
    btnGenerate.disabled = true;
    try {
      const res = await api.generateInterlock(project.id, text);
      output.hidden = false;
      output.innerHTML = html`
        <div class="notice-panel">
          <strong>${tr("Check before use", "사용 전 확인할 사항")}</strong>
          <ul>${res.notes.map((note) => html`<li>${note}</li>`)}</ul>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>${tr("Alarm", "알람")}</th>
                <th>${tr("Condition", "발생 조건")}</th>
                <th>${tr("Action", "동작")}</th>
                <th>${tr("Reset", "복구")}</th>
                <th>${tr("PLC signals", "관련 신호")}</th>
              </tr>
            </thead>
            <tbody>
              ${res.alarms.map(
                (a) => html`
                <tr>
                  <td class="mono"><b>${a.alarm_code}</b></td>
                  <td>${a.condition}</td>
                  <td>${a.action}</td>
                  <td>${a.reset_policy}</td>
                  <td class="mono">${a.related_io.join(", ") || "-"}</td>
                </tr>`
              )}
            </tbody>
          </table>
        </div>
        <div class="btn-row">
          <button id="btnDownloadIlSt" class="btn btn-secondary btn-sm" type="button">${tr("Download .st", ".st 내려받기")}</button>
          <span class="sub-text">${res.engine_used}</span>
        </div>
        <pre class="code-block" id="ilCodePre">${res.st_code}</pre>`;
      output.querySelector("#btnDownloadIlSt").addEventListener("click", () => saveText(res.st_code, `${project.id}_FB_InterlockAndAlarm.st`));
    } catch (err) {
      showToast(err.message);
    } finally {
      btnGenerate.disabled = false;
    }
  });
}
