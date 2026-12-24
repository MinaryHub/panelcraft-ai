/** Step 2: electrical sizing, short circuit, cooling and bill of materials. */

import { html, mount } from "../dom.js";
import { tr, wireSize, won } from "../i18n.js";
import { badge, exportButton, facts, panel, table } from "../ui.js";

const unknown = () => tr("unknown", "미확인");
const icu = (ka) => (ka ? `Icu ${ka} kA` : `Icu ${unknown()}`);

const itemName = (item) =>
  ({
    breaker: tr("Breaker", "차단기"), contactor: tr("Contactor", "전자접촉기"), drive: tr("Drive", "드라이브"), wire: tr("Wire", "전선"),
    emi_filter: tr("EMI filter", "EMI 필터"), smps: tr("24 V supply", "DC 24V 전원"), transformer: tr("Transformer", "변압기"), plc_rack: tr("PLC rack", "PLC 랙"),
  })[item] || item;

function unresolvedPanel(parts) {
  if (!parts.length) return "";
  return html`
    <section class="notice notice-error">
      <h2>${tr(`${parts.length} parts still have to be selected`, `선정되지 않은 부품이 ${parts.length}건 있습니다`)}</h2>
      <p>${tr("The catalog has no part with these ratings. Import a suitable company part or change the design.", "카탈로그에 해당 정격의 부품이 없습니다. 맞는 사내 부품을 가져오거나 설계를 변경하세요.")}</p>
      <ul>${parts.map((p) => html`<li><strong class="mono">${p.target_tag}</strong> ${itemName(p.item)}: ${p.required}</li>`)}</ul>
    </section>`;
}

function powerPanel({ project, power_summary: s }) {
  const smpsLoad = s.smps_capacity_a ? Math.round((s.total_dc24v_current_a / s.smps_capacity_a) * 100) : 0;
  return panel({
    title: tr("Power supply", "전원 및 주회로"),
    subtitle: `${project.settings.standard_profile} · ${project.settings.power_system.replaceAll("_", " ")}`,
    content: facts([
      [tr("Connected / demand power", "설비 용량 / 수용 용량"), html`${s.total_connected_kw} kW / <strong>${s.total_demand_kw} kW</strong>`],
      [tr("Rated / demand current", "정격 전류 / 수용 전류"), html`${s.total_rated_current_a} A / <strong>${s.total_demand_current_a} A</strong>`],
      [tr("Main breaker (-Q0)", "주 차단기 (-Q0)"), html`<strong>${s.main_breaker_part}</strong> (${s.main_breaker_rating_a} A, ${icu(s.main_breaker_icu_ka)})`],
      [tr("Panel short-circuit rating (SCCR)", "제어반 단락 정격 (SCCR)"), s.panel_sccr_ka ? `${s.panel_sccr_ka} kA` : unknown()],
      [tr("Main cable", "인입 케이블"), html`<strong>${wireSize(s.main_wire_sq, s.main_wire_parallel)}</strong> (${s.main_wire_awg}, Iz ${s.main_wire_ampacity_a} A)`],
      [tr("Step-down transformer (-T1)", "강압 변압기 (-T1)"), s.transformer_part ? html`<strong>${s.transformer_part}</strong> (${s.transformer_kva} kVA, ${s.transformer_phases}~)` : tr("Not required", "불필요")],
      [tr("24 V DC supply", "DC 24V 전원"), html`<strong>${s.smps_count > 1 && `${s.smps_count}× `}${s.smps_selected_part}</strong> (${s.total_dc24v_current_a} / ${s.smps_capacity_a} A, ${smpsLoad} %)`],
    ]),
  });
}

function thermalPanel({ project, power_summary: s }) {
  const t = s.thermal_analysis;
  const limit = project.settings.max_internal_temp_c;
  const mode = { NATURAL: tr("Natural convection", "자연 방열"), FILTER_FAN: tr("Filter fan", "필터 팬"), PANEL_AC: tr("Panel cooler", "판넬 쿨러") };
  const temperature = (value) => html`<strong class="${value > limit ? "text-err" : "text-ok"}">${value} °C</strong>`;
  return panel({
    title: tr("Enclosure and cooling (IEC 60890)", "외함 및 냉각 (IEC 60890)"),
    subtitle: tr(`Ambient ${project.settings.ambient_temp_c} °C, limit ${limit} °C`, `주위 온도 ${project.settings.ambient_temp_c} °C, 허용 온도 ${limit} °C`),
    actions: t && (t.cooling_sufficient ? badge("INFO", mode[t.cooling_mode]) : badge("ERROR", tr("Cooling not sufficient", "냉각 부족"))),
    content: facts([
      [tr("Enclosure (W × H × D)", "외함 (W × H × D)"), html`<strong>${s.enclosure_size_mm}</strong> (${s.enclosure_part})`],
      [tr("Heat loss", "총 발열량"), `${s.total_heat_loss_w} W`],
      ...(t ? [
        [tr("Dissipated by the surface", "외함 표면 방열"), `${t.natural_dissipation_w} W (${t.effective_surface_m2} m²)`],
        [tr("Temperature without / with cooling", "냉각 전 / 냉각 후 온도"), html`${temperature(t.predicted_uncooled_temp_c)} / ${temperature(t.predicted_cooled_temp_c)}`],
        [tr("Required cooling / airflow", "필요 냉각량 / 풍량"), `${t.net_cooling_required_w} W / ${t.required_airflow_m3h} m³/h`],
        [tr("Selected cooling", "선정 냉각 장치"), html`<strong>${t.cooling_units > 1 && `${t.cooling_units}× `}${t.recommended_cooling_part}</strong>`],
      ] : []),
    ]),
  });
}

function selectivityPanel({ power_summary: s }) {
  const level = { TOTAL: ["INFO", tr("Selective", "완전 협조")], PARTIAL: ["WARNING", tr("Partial", "부분 협조")], NON_SELECTIVE: ["ERROR", tr("Not selective", "협조 불가")] };
  return panel({
    title: tr("Short circuit and selectivity (IEC 60909)", "단락전류 및 보호협조 (IEC 60909)"),
    subtitle: tr(
      `Main busbar: Ik3 ${s.ik3_main_ka} kA, peak ${s.ip_peak_ka} kA, minimum Ik1 ${s.ik1_min_ka} kA`,
      `주모선: Ik3 ${s.ik3_main_ka} kA, 최대 비대칭 ${s.ip_peak_ka} kA, 최소 Ik1 ${s.ik1_min_ka} kA`,
    ),
    content: table(
      [
        [tr("Tag", "태그"), "mono"], tr("Circuit", "회로"), [tr("Upstream", "상위 차단기"), "mono"], [tr("Downstream", "하위 차단기"), "mono"],
        ["Ik3", "num"], [tr("Ratio", "정격비"), "num"], tr("Selectivity", "협조"), tr("Breaking capacity", "차단용량"), tr("Note", "비고"),
      ],
      s.selectivity_checks.map((c) => [
        c.tag, c.name, `${c.upstream_part} (${c.upstream_rating_a} A)`, `${c.downstream_part} (${c.downstream_rating_a} A, ${icu(c.downstream_icu_ka)})`,
        `${c.ik3_branch_ka} kA`, `${c.selectivity_ratio}×`, badge(...level[c.coordination_status]),
        !c.downstream_icu_ka ? badge("WARNING", unknown()) : c.breaking_ok ? badge("INFO", "OK") : badge("ERROR", tr("Too low", "부족")), c.note,
      ]),
      { empty: tr("No AC circuits.", "교류 회로가 없습니다."), scroll: "selectivity" },
    ),
  });
}

function status(text) {
  if (text === "Active") return "";
  const names = {
    "Confirm part number": tr("Confirm part number", "품번 확인 필요"),
    Unresolved: tr("To be selected", "미선정"),
    "Estimated length": tr("Estimated length", "추정 길이"),
  };
  const level = { Unresolved: "ERROR", "Confirm part number": "WARNING" }[text] || "INFO";
  return badge(level, names[text] || text);
}

function bomPanel(design) {
  const { bom } = design;
  const toConfirm = bom.filter((b) => b.lifecycle_status === "Confirm part number").length;
  return panel({
    title: tr("Bill of materials", "부품표 (BOM)"),
    subtitle: html`${tr("Reference prices in KRW, without tax.", "참고용 단가이며 부가세 별도입니다.")}
      ${toConfirm > 0 && tr(` ${toConfirm} part numbers have to be confirmed with the manufacturer before ordering.`, ` 품번 ${toConfirm}건은 발주 전에 제조사 확인이 필요합니다.`)}`,
    actions: [
      exportButton("dossier_html", tr("Report", "계산서")), exportButton("bom_csv", "CSV"),
      exportButton("schedules_xlsx", "Excel"), exportButton("eplan_parts_csv", tr("EPLAN parts", "EPLAN 부품")),
    ],
    content: table(
      [
        ["#", "num"], tr("Category", "분류"), [tr("Tags", "태그"), "mono"], tr("Manufacturer", "제조사"), [tr("Part number", "품번"), "mono"],
        tr("Specification", "사양"), tr("Status", "상태"), [tr("Qty", "수량"), "num"], [tr("Price", "단가"), "num"], [tr("Total", "금액"), "num"],
        [tr("Lead time", "납기"), "num"],
      ],
      bom.map((b) => [
        b.line_no, html`<strong>${b.category}</strong>`, b.iec_tags.join(", "), b.manufacturer, b.part_number, b.spec, status(b.lifecycle_status),
        `${b.quantity}${b.unit === "EA" ? "" : ` ${b.unit.toLowerCase()}`}`, won(b.unit_price_krw), won(b.total_price_krw), tr(`${b.lead_time_days} d`, `${b.lead_time_days}일`),
      ]),
      { footer: html`<tr class="total-row"><td colspan="9">${tr("Total", "합계")}</td><td class="num">${won(design.bom_total_krw)}</td><td></td></tr>`, scroll: "bom" },
    ),
  });
}

function calculationPanel({ load_calculations: calcs }) {
  return panel({
    title: tr("Branch circuits", "분기 회로 계산"),
    subtitle: tr("Rated current, protection, wire and voltage drop with the applied formula", "정격전류·보호·전선·전압강하와 적용 수식"),
    content: table(
      [
        [tr("Tag", "태그"), "mono"], tr("Load", "부하"), [tr("Devices", "기기"), "mono"], [tr("Rated", "정격"), "num"], [tr("Starting", "기동"), "num"],
        [tr("Breaker", "차단기"), "mono"], [tr("Drive / contactor", "드라이브 / 접촉기"), "mono"], [tr("Wire", "전선"), "num"], ["Iz", "num"],
        [tr("Voltage drop", "전압강하"), "num"], [tr("Heat", "발열"), "num"], [tr("Formula", "수식"), "mono small"], tr("EPLAN macro", "EPLAN 매크로"),
      ],
      calcs.map((c) => [
        c.tag, c.name, c.iec_device_tag, `${c.rated_current_a} A`, c.phases ? `${c.starting_current_a} A` : "–",
        `${c.breaker_part} (${c.breaker_rating_a} A${c.breaker_icu_ka ? `, ${c.breaker_icu_ka} kA` : ""})`, c.drive_part || c.contactor_part || "–",
        html`${wireSize(c.wire_sq, c.wire_parallel)}<br /><span class="muted">${c.wire_awg}</span>`, `${c.wire_ampacity_a} A`, `${c.voltage_drop_pct} %`,
        `${c.heat_loss_w} W`, c.formula_trace,
        html`<button type="button" class="btn-link mono" data-export="eplan_ema" data-params="${JSON.stringify({ macro_file: c.eplan_macro })}">${c.eplan_macro} (${c.eplan_macro_variant})</button>`,
      ]),
      { empty: tr("No loads.", "부하가 없습니다."), scroll: "circuits" },
    ),
  });
}

export function renderSizing(container, design) {
  mount(container, html`
    ${unresolvedPanel(design.power_summary.unresolved_parts)}
    <div class="grid-2">${powerPanel(design)}${thermalPanel(design)}</div>
    ${selectivityPanel(design)}${bomPanel(design)}${calculationPanel(design)}`);
}
