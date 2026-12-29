/** Step 2: electrical sizing, short circuit, cooling and bill of materials. */

import { html, mount, on, options } from "../dom.js";
import { tr, wireSize, won } from "../i18n.js";
import { bindPhotos, openMakerPhotos, openPhotoImport, photoCell, photosOf } from "../photos.js";
import { badge, exportButton, facts, nextOrder, panel, sortable, table, tagList } from "../ui.js";
import { can } from "../workspace.js";

const unknown = () => tr("unknown", "미확인");
const price = (value) => (value ? won(value) : "–"); // 0 means that no price is known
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
      [tr("Short-circuit rating of the panel", "제어반 단락 정격 (SCCR)"), html`<strong>${s.panel_sccr_ka ? `${s.panel_sccr_ka} kA` : unknown()}</strong> <span class="muted">${s.sccr_basis}</span>`],
      [tr("Main cable", "인입 케이블"), html`<strong>${wireSize(s.main_wire_sq, s.main_wire_parallel)}</strong> (${s.main_wire_awg}, Iz ${s.main_wire_ampacity_a} A, dU ${s.main_wire_voltage_drop_pct} %)${s.feeder_sq_assumed ? "" : html` <span class="muted">${tr("existing cable", "기존 케이블")}</span>`}`],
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
  const low = s.selectivity_checks.filter((c) => c.downstream_icu_ka && !c.breaking_ok).length;
  const open = s.selectivity_checks.filter((c) => c.coordination_status !== "TOTAL").length;
  return panel({
    fold: "selectivity",
    result: low ? badge("ERROR", tr(`${low} × breaking capacity too low`, `차단용량 부족 ${low}건`))
      : open ? badge("WARNING", tr(`${open} × selectivity to check`, `협조 확인 ${open}건`)) : badge("INFO", "OK"),
    title: tr("Short circuit and selectivity (IEC 60909)", "단락전류 및 보호협조 (IEC 60909)"),
    subtitle: tr(
      `Main busbar: Ik3 ${s.ik3_main_ka} kA, peak ${s.ip_peak_ka} kA, minimum Ik1 ${s.ik1_min_ka} kA`,
      `주모선: Ik3 ${s.ik3_main_ka} kA, 피크 ${s.ip_peak_ka} kA, 최소 Ik1 ${s.ik1_min_ka} kA`,
    ),
    content: table(
      [
        [tr("Tag", "태그"), "mono"], tr("Circuit", "회로"), [tr("Upstream", "상위 차단기"), "mono"], [tr("Downstream", "하위 차단기"), "mono"],
        ["Ik3", "num"], [tr("Ratio", "정격비"), "num"], tr("Selectivity", "협조"), tr("Breaking capacity", "차단용량"), tr("Note", "비고"),
      ],
      s.selectivity_checks.map((c) => [
        c.tag, c.name, `${c.upstream_tag} ${c.upstream_part} (${c.upstream_rating_a} A)`, `${c.downstream_part} (${c.downstream_rating_a} A, ${icu(c.downstream_icu_ka)})`,
        `${c.ik3_branch_ka} kA`, `${c.selectivity_ratio}×`, badge(...level[c.coordination_status]),
        !c.downstream_icu_ka ? badge("WARNING", unknown()) : c.breaking_ok ? badge("INFO", "OK") : badge("ERROR", tr("Too low", "부족")), c.note,
      ]),
      { empty: tr("No AC circuits.", "교류 회로가 없습니다."), scroll: "selectivity" },
    ),
  });
}

const statusName = (text) =>
  ({
    "Catalog part": tr("Catalog part", "카탈로그 품목"),
    "Confirm part number": tr("Confirm part number", "품번 확인 필요"),
    Unresolved: tr("To be selected", "미선정"),
    "Estimated length": tr("Estimated length", "추정 길이"),
  })[text] || text;

function status(text) {
  if (text === "Catalog part") return ""; // the usual case needs no label
  return badge({ Unresolved: "ERROR", "Confirm part number": "WARNING" }[text] || "INFO", statusName(text));
}

// --- Bill of materials ---

let filter = { text: "", category: "", status: "" };
let order = { by: "", descending: false };

const SORT_KEYS = {
  category: (b) => b.category, maker: (b) => b.manufacturer, part: (b) => b.part_number, quantity: (b) => b.quantity,
  price: (b) => b.unit_price_krw, total: (b) => b.total_price_krw, lead: (b) => b.lead_time_days,
};

function visibleItems(bom) {
  const words = filter.text.toLowerCase().split(/\s+/).filter(Boolean);
  const items = bom.filter((b) => {
    const text = [b.category, b.manufacturer, b.part_number, b.spec, ...b.iec_tags].join(" ").toLowerCase();
    return words.every((word) => text.includes(word)) && (!filter.category || b.category === filter.category) && (!filter.status || b.lifecycle_status === filter.status);
  });
  const key = SORT_KEYS[order.by];
  if (!key) return items;
  const compare = (a, b) => (typeof key(a) === "number" ? key(a) - key(b) : key(a).localeCompare(key(b), undefined, { numeric: true }));
  return items.sort((a, b) => (order.descending ? compare(b, a) : compare(a, b)));
}

function bomPanel(design) {
  const { bom, project } = design;
  const toConfirm = bom.filter((b) => b.lifecycle_status === "Confirm part number").length;
  const categories = [...new Set(bom.map((b) => b.category))];
  const statuses = [...new Set(bom.map((b) => b.lifecycle_status))];
  // A category can disappear when the design changes.
  if (!categories.includes(filter.category)) filter.category = "";
  if (!statuses.includes(filter.status)) filter.status = "";
  const items = visibleItems(bom);
  const filtered = items.length < bom.length;
  const sum = items.reduce((total, b) => total + b.total_price_krw, 0);
  const photoOf = photosOf(project.tenant_id);
  const column = (title, name, cls = "") => [title, cls, sortable(name, order)];

  return panel({
    title: tr("Bill of materials", "부품표 (BOM)"),
    subtitle: html`${tr("Reference prices in KRW, without tax.", "참고용 단가이며 부가세 별도입니다.")}
      ${toConfirm > 0 && tr(` ${toConfirm} part numbers have to be confirmed with the manufacturer before ordering.`, ` 품번 ${toConfirm}건은 발주 전에 제조사 확인이 필요합니다.`)}`,
    actions: [
      exportButton("dossier_html", tr("Report", "계산서")), exportButton("bom_csv", "CSV"),
      exportButton("schedules_xlsx", "Excel"), exportButton("eplan_parts_csv", tr("EPLAN parts", "EPLAN 부품")),
    ],
    body: html`<div class="toolbar">
      <input class="input" type="search" data-bom="text" data-key="bom-text" value="${filter.text}" placeholder="${tr("Search part, tag, manufacturer…", "품번, 태그, 제조사 검색…")}" aria-label="${tr("Search the bill of materials", "부품표 검색")}" />
      <select class="input" data-bom="category" data-key="bom-category" aria-label="${tr("Category", "분류")}">${options([["", tr("All categories", "전체 분류")], ...categories.map((c) => [c, c])], filter.category)}</select>
      <select class="input" data-bom="status" data-key="bom-status" aria-label="${tr("Status", "상태")}">${options([["", tr("Any status", "전체 상태")], ...statuses.map((s) => [s, statusName(s)])], filter.status)}</select>
      ${can("manage_catalog") && html`<span class="toolbar-end">
        <button type="button" class="btn btn-secondary btn-sm" data-photos="makers">${tr("Photos of the manufacturers", "제조사 사진 채우기")}</button>
        <button type="button" class="btn btn-secondary btn-sm" data-photos="files">${tr("Add photos", "사진 여러 장 넣기")}</button></span>`}
    </div>`,
    content: table(
      [
        ["#", "num"], [tr("Photo", "사진"), "photo-cell"], column(tr("Category", "분류"), "category"), [tr("Tags", "태그"), "mono"],
        column(tr("Manufacturer", "제조사"), "maker"), column(tr("Part number", "품번"), "part", "mono"), tr("Specification", "사양"), tr("Status", "상태"),
        column(tr("Qty", "수량"), "quantity", "num"), column(tr("Price", "단가"), "price", "num"), column(tr("Total", "금액"), "total", "num"),
        column(tr("Lead time", "납기"), "lead", "num"),
      ],
      items.map((b) => [
        b.line_no, photoCell(b, photoOf(b)), html`<strong>${b.category}</strong>`, tagList(b.iec_tags), b.manufacturer, b.part_number, b.spec, status(b.lifecycle_status),
        `${b.quantity}${b.unit === "EA" ? "" : ` ${b.unit.toLowerCase()}`}`, price(b.unit_price_krw), price(b.total_price_krw),
        b.lead_time_days ? tr(`${b.lead_time_days} d`, `${b.lead_time_days}일`) : "–",
      ]),
      {
        empty: bom.length ? tr("No item matches the filter.", "조건에 맞는 품목이 없습니다.") : "–",
        footer: html`
          ${filtered && html`<tr><td colspan="10">${tr(`Shown: ${items.length} of ${bom.length} items`, `표시 중: ${bom.length}품목 중 ${items.length}품목`)}</td><td class="num">${won(sum)}</td><td></td></tr>`}
          <tr class="total-row"><td colspan="10">${tr("Total", "합계")}</td><td class="num">${won(design.bom_total_krw)}</td><td></td></tr>`,
        scroll: "bom",
      },
    ),
  });
}

function renderBom(container, design) {
  const root = mount(container, bomPanel(design), "");
  const tenantId = design.project.tenant_id;
  bindPhotos(root, tenantId);
  for (const event of ["input", "change"]) {
    on(root, event, "[data-bom]", (el) => {
      if (filter[el.dataset.bom] === el.value) return;
      filter = { ...filter, [el.dataset.bom]: el.value };
      renderBom(container, design);
    });
  }
  on(root, "click", "[data-sort]", (el) => {
    order = nextOrder(order, el.dataset.sort);
    renderBom(container, design);
  });
  on(root, "click", "[data-photos]", (el) => (el.dataset.photos === "makers" ? openMakerPhotos : openPhotoImport)(tenantId, design.bom));
}

function supplyPanel({ power_summary: s }) {
  return panel({
    fold: "supplies",
    title: tr("Supply circuits inside the panel", "내부 기기 전원 회로"),
    subtitle: tr("Transformer, 24 V supply, PLC, cooling and safety contactors", "변압기·DC 24V 전원·PLC·냉각 장치·안전 접촉기"),
    content: table(
      [
        [tr("Device", "기기"), "mono"], tr("Purpose", "용도"), [tr("Supplied from", "전원"), "mono"], [tr("Voltage", "전압"), "num"], [tr("Current", "전류"), "num"],
        [tr("Breaker / contactor", "차단기 / 접촉기"), "mono"], [tr("Wire", "전선"), "num"],
      ],
      [
        ...s.supply_circuits.map((c) => [c, [c.device_tag], c.name, `${c.breaker_tag} ${c.breaker_part} (${c.breaker_rating_a} A)`]),
        ...s.safety_groups.map((g) => [g, g.switch_tags, tr("Safety contactors, main contacts", "안전 접촉기 주접점"), `${g.contactor_part} (${g.contactor_rating_a} A)`]),
      ].map(([c, tags, name, part]) => [
        tagList(tags), name, c.source_tag, `${c.voltage_v} V ${c.phases}~`, `${c.current_a} A`, part,
        html`${wireSize(c.wire_sq, c.wire_parallel)}<br /><span class="muted">${c.wire_awg}</span>`,
      ]),
      { empty: tr("No supply circuits.", "전원 회로가 없습니다."), scroll: "supplies" },
    ),
  });
}

function calculationPanel({ load_calculations: calcs }) {
  return panel({
    fold: "circuits",
    title: tr("Branch circuits", "분기 회로 계산"),
    subtitle: tr("Rated current, protection, wire and voltage drop with the applied formula", "정격전류·보호·전선·전압강하와 적용 수식"),
    content: table(
      [
        [tr("Tag", "태그"), "mono"], tr("Load", "부하"), [tr("Devices / supply", "기기 / 전원"), "mono"], [tr("Rated", "정격"), "num"], [tr("Starting", "기동"), "num"],
        [tr("Breaker", "차단기"), "mono"], [tr("Drive / contactor", "드라이브 / 접촉기"), "mono"], [tr("Wire", "전선"), "num"], ["Iz", "num"],
        [tr("Voltage drop", "전압강하"), "num"], [tr("Heat", "발열"), "num"], [tr("Formula", "수식"), "mono small"], tr("EPLAN macro", "EPLAN 매크로"),
      ],
      calcs.map((c) => [
        c.tag, c.name, html`${tagList(c.iec_device_tag.split(", "))}<br /><span class="muted">${tagList([c.source_tag, ...c.safety_tags])}</span>`, `${c.rated_current_a} A`, c.phases ? `${c.starting_current_a} A` : "–",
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
  const root = mount(container, html`
    ${unresolvedPanel(design.power_summary.unresolved_parts)}
    <div class="grid-2">${powerPanel(design)}${thermalPanel(design)}</div>
    <div data-part="bom"></div>
    ${selectivityPanel(design)}${calculationPanel(design)}${supplyPanel(design)}`);
  renderBom(root.querySelector("[data-part=bom]"), design);
}
