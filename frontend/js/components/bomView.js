/** Step 2: parts list first, then the calculations behind it. */

import { api } from "../api.js";
import { html } from "../html.js";
import { tr } from "../i18n.js";
import { bindPhotos, fetchMakerPhotos, importPhotos, photoCell } from "../photos.js";
import { fold, isUnselected, won } from "../ui.js";

const price = (n) => (n > 0 ? won(n) : html`<span class="text-err">${tr("no price", "단가 없음")}</span>`);
const part = (name) => (isUnselected(name) ? html`<b class="text-err">${name}</b>` : html`<b>${name}</b>`);
const ka = (value) => (value > 0 ? `${value} kA` : tr("unknown", "미확정"));
const facts = (rows) => html`<table class="data-table"><tbody>${rows.map(([label, value]) => html`<tr><td>${label}</td><td class="num">${value}</td></tr>`)}</tbody></table>`;

export function renderBomView(container, design, ctx) {
  const { project, power_summary: s, load_calculations: calcs, bom, bom_total_krw } = design;
  const { settings } = project;
  const thm = s.thermal_analysis;
  const isUL = settings.standard_profile === "UL 508A";
  const wire = (sq, awg) => `${sq} SQ${isUL ? ` / ${awg}` : ""}`;
  const unpriced = bom.filter((b) => b.unit_price_krw <= 0).length;
  const smpsPct = Math.round((s.total_dc24v_current_a / Math.max(s.smps_capacity_a, 0.1)) * 100);
  const voltageDropBad = new Set(design.rule_checks.filter((r) => r.rule_id === "ERC-001").map((r) => r.target_tag));
  const hot = thm && thm.predicted_uncooled_temp_c > settings.max_internal_temp_c;

  const photoCtx = { ...ctx, tenantId: project.tenant_id };
  const isPart = (b) => b.source !== "unselected" && b.manufacturer !== "-"; // "-": type still to be specified
  const withPart = bom.filter(isPart);
  const photos = withPart.filter((b) => b.photo_id).length;

  const bomRows = bom.map((b, index) => {
    const own = b.lifecycle_status.includes("사내표준");
    return html`
      <tr>
        ${isPart(b) ? photoCell(b, index, ctx.canEdit) : html`<td></td>`}
        <td><b>${b.category}</b></td>
        <td class="mono" style="font-size:12px">${b.iec_tags.map((tag, i) => html`${i ? ", " : ""}<span class="nowrap">${tag}</span>`)}</td>
        <td>${b.manufacturer}</td>
        <td class="mono">${part(b.part_number)}<div class="sub-text ${own ? "text-ok" : ""}" title="${b.lifecycle_status}">${b.lifecycle_status.replace(/ \(.*/, "")}</div></td>
        <td>${b.spec}</td>
        <td class="num">${b.quantity} ${b.unit && b.unit !== "EA" ? b.unit : ""}</td>
        <td class="num">${price(b.unit_price_krw)}</td>
        <td class="num">${b.unit_price_krw > 0 ? won(b.total_price_krw) : "-"}</td>
        <td class="num">${b.lead_time_days ? `${b.lead_time_days}${tr(" d", "일")}` : "-"}</td>
      </tr>`;
  });

  const grade = {
    TOTAL: html`<span class="text-ok">${tr("full", "완전")}</span>`,
    PARTIAL: html`<span class="text-warn">${tr("partial", "부분")}</span>`,
    NON_SELECTIVE: html`<b class="text-err">${tr("none", "안 됨")}</b>`,
  };
  const supplies = s.supply_circuits;
  const supplyName = (c) =>
    ({ "-T1": tr("transformer", "변압기"), "-G1": tr("24V supply", "24V 전원") })[c.device_tag] ??
    (c.device_tag.startsWith("-A_COOL") ? tr("cooler", "냉각기") : c.device_tag.startsWith("-M_FAN") ? tr("filter fan", "필터팬") : tr("PLC supply", "PLC 전원"));
  const checks = s.selectivity_checks;
  const failed = checks.filter((c) => c.coordination_status === "NON_SELECTIVE" || !c.breaking_ok).length;
  const partial = checks.filter((c) => c.coordination_status === "PARTIAL" && c.breaking_ok).length;
  const coordination = [
    failed && html`<b class="text-err">${tr(`${failed} insufficient`, `${failed}회로 부족`)}</b>`,
    partial && tr(`${partial} partial`, `${partial}회로 부분 협조`),
    !failed && !partial && tr("no findings", "이상 없음"),
  ].filter(Boolean);

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${tr("Parts list", "부품표")} <span class="text-muted">${bom.length}</span></h2>
            <p class="panel-subtitle">${tr("Confirm reference parts with the maker before ordering.", "‘참고품목’은 주문 전에 제조사 자료로 형번과 단가를 확인하세요.")}</p>
          </div>
          <div class="btn-row">
            ${ctx.canEdit && photos < withPart.length ? html`<button class="btn btn-secondary btn-sm" data-act="maker-photos" type="button">${tr("Fill in makers' photos", "제조사 사진 채우기")}</button>` : ""}
            ${ctx.canEdit && withPart.length ? html`<button class="btn btn-secondary btn-sm" data-act="photos" type="button">${tr(`Add photos (${photos}/${withPart.length})`, `사진 여러 장 넣기 (${photos}/${withPart.length})`)}</button>` : ""}
            <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "bom_csv")}">${tr("Download parts list", "부품표 내려받기")}</a>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>${tr("Photo", "사진")}</th>
                <th>${tr("Item", "품목")}</th>
                <th>${tr("Tag", "태그")}</th>
                <th>${tr("Maker", "제조사")}</th>
                <th>${tr("Part number", "형번")}</th>
                <th>${tr("Specification", "사양")}</th>
                <th class="num">${tr("Quantity", "수량")}</th>
                <th class="num">${tr("Price", "단가")}</th>
                <th class="num">${tr("Total", "금액")}</th>
                <th class="num">${tr("Delivery", "납기")}</th>
              </tr>
            </thead>
            <tbody>
              ${bomRows}
              <tr class="total-row">
                <td colspan="8" style="text-align:right">${tr("Total before tax", "합계 (부가세 별도)")}${unpriced ? html` <span class="text-err">${tr(`${unpriced} without price not included`, `단가 없는 ${unpriced}건 제외`)}</span>` : ""}</td>
                <td class="num">${won(bom_total_krw)}</td>
                <td></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      ${fold(
        "power",
        tr("Supply and main breaker", "주전원 · 주 차단기"),
        tr(`${s.total_demand_current_a} A demand, short circuit ${s.ik3_main_ka} kA`, `수용 전류 ${s.total_demand_current_a} A, 단락전류 ${s.ik3_main_ka} kA`),
        facts([
          [tr("Connected / demand power", "연결 용량 / 수용 용량"), html`<b>${s.total_connected_kw} kW</b> / ${s.total_demand_kw} kW`],
          [tr("Rated / demand current", "정격 전류 / 수용 전류"), html`${s.total_rated_current_a} A / <b>${s.total_demand_current_a} A</b>`],
          [tr("Main breaker (-Q0)", "주 차단기 (-Q0)"), html`${part(s.main_breaker_part)} (${s.main_breaker_rating_a} A, Icu ${ka(s.main_breaker_icu_ka)})`],
          [tr("Short-circuit current at the main bus (IEC 60909)", "주모선 단락전류 (IEC 60909)"), html`<b>${s.ik3_main_ka} kA</b> · ${tr("peak", "피크")} ${s.ip_peak_ka} kA · ${tr("breaker margin", "차단용량 여유")} ${s.main_breaker_icu_ka > 0 ? `${s.main_breaking_margin_pct}%` : "-"}`],
          [tr("Main cable", "주 인입 전선"), html`<b>${wire(s.main_wire_sq, s.main_wire_awg)}</b>`],
          [tr("Transformer (-T1)", "변압기 (-T1)"), s.transformer_part ? html`${part(s.transformer_part)} (${s.transformer_kva} kVA)` : tr("not needed", "필요 없음")],
          [tr("24V supply", "24V 전원 (SMPS)"), html`${part(s.smps_selected_part)} (${s.smps_capacity_a} A, ${tr("load", "부하율")} ${smpsPct}%)`],
          [tr("Panel SCCR", "반 단락전류 정격 (SCCR)"), ka(s.panel_sccr_ka)],
        ])
      )}

      ${fold(
        "supply",
        tr("Transformer, 24V supply and cooling circuits", "변압기 · 24V 전원 · 냉각 회로"),
        tr(`${supplies.length} circuits`, `${supplies.length}회로`),
        html`
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Breaker", "차단기")}</th>
                  <th>${tr("Supplies", "공급 대상")}</th>
                  <th>${tr("From", "전원")}</th>
                  <th class="num">${tr("Current", "전류")}</th>
                  <th class="num">${tr("Wire", "전선")}</th>
                  <th>${tr("Part number", "형번")}</th>
                </tr>
              </thead>
              <tbody>
                ${supplies.map(
                  (c) => html`
                  <tr>
                    <td><b class="mono">${c.breaker_tag}</b></td>
                    <td><span class="mono">${c.device_tag}</span> ${supplyName(c)}</td>
                    <td class="mono">${c.source_tag} ${c.voltage_v} V ${c.phases}~</td>
                    <td class="num">${c.current_a} A</td>
                    <td class="num">${wire(c.wire_sq, c.wire_awg)}</td>
                    <td class="mono">${part(c.breaker_part)} (${c.breaker_rating_a} A)</td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}

      ${fold(
        "heat",
        tr("Heat and cooling", "발열 · 냉각"),
        thm ? tr(`${s.total_heat_loss_w} W, inside ${thm.predicted_cooled_temp_c}°C (limit ${settings.max_internal_temp_c}°C)`, `${s.total_heat_loss_w} W, 내부 ${thm.predicted_cooled_temp_c}°C (허용 ${settings.max_internal_temp_c}°C)`) : `${s.total_heat_loss_w} W`,
        facts([
          [tr("Heat inside the panel", "반 내부 발열"), html`<b>${s.total_heat_loss_w} W</b>`],
          ...(thm
            ? [
                [tr("Given off by the enclosure itself (IEC 60890)", "외함 자연 방열 (IEC 60890)"), `${thm.natural_dissipation_w} W (${thm.effective_surface_m2} m²)`],
                [tr("Inside temperature without cooling", "냉각하지 않을 때 내부 온도"), html`<b class="${hot ? "text-err" : "text-ok"}">${thm.predicted_uncooled_temp_c}°C</b>`],
                [tr("With the selected cooling", "선정한 냉각을 쓸 때"), html`<b>${thm.predicted_cooled_temp_c}°C</b>`],
                [tr("Cooling needed", "필요 냉각량"), `${thm.net_cooling_required_w} W · ${s.cooling_required_m3h} m³/h`],
              ]
            : []),
          [tr("Cooling unit", "냉각 장치"), thm ? html`${part(thm.recommended_cooling_part)} (${thm.recommended_cooling_capacity_w} W)` : s.cooling_solution],
          [tr("Enclosure (W×H×D)", "외함 (폭×높이×깊이)"), html`<b>${s.enclosure_size_mm}</b> (${s.enclosure_part})`],
        ])
      )}

      ${fold(
        "selectivity",
        tr("Breaker coordination", "차단기 보호협조"),
        html`${tr(`${checks.length} circuits: `, `${checks.length}회로 중 `)}${coordination.map((x, i) => html`${i ? ", " : ""}${x}`)}`,
        html`
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Circuit", "회로")}</th>
                  <th>${tr("Main breaker", "주 차단기")}</th>
                  <th>${tr("Branch breaker", "분기 차단기")}</th>
                  <th class="num">${tr("Short circuit", "단락전류")}</th>
                  <th>${tr("Breaking capacity", "차단용량")}</th>
                  <th class="num">${tr("Ratio", "정격비")}</th>
                  <th>${tr("Selectivity", "선택 차단")}</th>
                  <th>${tr("Note", "비고")}</th>
                </tr>
              </thead>
              <tbody>
                ${checks.map(
                  (c) => html`
                  <tr>
                    <td><b class="mono">${c.tag}</b> ${c.name}</td>
                    <td class="mono">${c.upstream_part} (${c.upstream_rating_a} A)</td>
                    <td class="mono">${c.downstream_part} (${c.downstream_rating_a} A)</td>
                    <td class="num">${c.ik3_branch_ka} kA</td>
                    <td>${c.breaking_ok ? html`<span class="text-ok">${c.downstream_icu_ka} kA</span>` : html`<b class="text-err">${ka(c.downstream_icu_ka)}${c.downstream_icu_ka > 0 ? tr(" too low", " 부족") : ""}</b>`}</td>
                    <td class="num">${c.selectivity_ratio}×</td>
                    <td>${grade[c.coordination_status] ?? c.coordination_status}</td>
                    <td class="sub-text">${c.note}</td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}

      ${fold(
        "calc",
        tr("Calculation for each circuit", "회로별 계산 근거"),
        tr(`${calcs.length} circuits with formulas`, `${calcs.length}회로, 적용 수식 포함`),
        html`
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>${tr("Circuit", "회로")}</th>
                  <th class="num">${tr("Rated", "정격 전류")}</th>
                  <th class="num">${tr("Starting", "기동 전류")}</th>
                  <th class="num">${tr("Wire", "전선")}</th>
                  <th class="num">${tr("Voltage drop", "전압강하")}</th>
                  <th>${tr("Breaker", "차단기")}</th>
                  <th class="num">${tr("Heat", "발열")}</th>
                  <th>${tr("Formula", "적용 수식")}</th>
                  <th>EPLAN</th>
                </tr>
              </thead>
              <tbody>
                ${calcs.map(
                  (c) => html`
                  <tr>
                    <td><b class="mono">${c.tag}</b> ${c.name}</td>
                    <td class="num">${c.rated_current_a} A</td>
                    <td class="num">${c.starting_current_a} A</td>
                    <td class="num">${wire(c.wire_sq, c.wire_awg)}</td>
                    <td class="num ${voltageDropBad.has(c.tag) ? "text-err" : ""}">${c.voltage_drop_pct}%</td>
                    <td class="mono">${part(c.breaker_part)}${c.breaker_icu_ka > 0 ? ` (${c.breaker_icu_ka} kA)` : ""}</td>
                    <td class="num">${c.heat_loss_w} W</td>
                    <td class="mono sub-text">${c.formula_trace}</td>
                    <td><a href="${api.exportEmaUrl(project.id, c.eplan_macro)}" title="${c.eplan_macro}">.ema</a></td>
                  </tr>`
                )}
              </tbody>
            </table>
          </div>`
      )}
    </div>`;

  bindPhotos(container, bom, photoCtx);
  const makers = container.querySelector('[data-act="maker-photos"]');
  makers?.addEventListener("click", () => fetchMakerPhotos(withPart, photoCtx, makers).catch((err) => ctx.showToast(err.message)));
  container.querySelector('[data-act="photos"]')?.addEventListener("click", () => importPhotos(withPart, photoCtx).catch((err) => ctx.showToast(err.message)));
}
