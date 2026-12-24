/** Step 6: results of the design checks. */

import { html, mount, on } from "../dom.js";
import { getLang, tr } from "../i18n.js";
import { badge, exportButton, panel, severityName } from "../ui.js";
import { refresh } from "../workspace.js";

const ORDER = ["ERROR", "WARNING", "INFO"];
let shown = "";

const categoryName = (category) =>
  ({
    ERC: tr("Electrical", "전기"), DRC: tr("Design rule", "설계 규칙"), SAFETY: tr("Safety", "안전"), THERMAL: tr("Thermal", "열"),
    AI_REVIEW: tr("Good practice", "설계 권고"),
  })[category];

export function renderVerify(container, design) {
  const rules = [...design.rule_checks].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity));
  const korean = getLang() === "ko";
  const count = (severity) => rules.filter((r) => r.severity === severity).length;
  if (shown && !count(shown)) shown = "";
  const chip = (value, label, number) => html`
    <button type="button" class="chip-btn" data-show="${value}" data-key="show-${value}" aria-pressed="${shown === value}">${label} (${number})</button>`;

  const root = mount(container, panel({
    title: tr("Design checks", "설계 검증"),
    subtitle: tr(
      `Automatic checks for ${design.project.settings.standard_profile}. They support a review by a qualified engineer and do not replace it.`,
      `${design.project.settings.standard_profile} 기준 자동 검사입니다. 자격을 갖춘 엔지니어의 검토를 보조하며 대체하지 않습니다.`,
    ),
    actions: exportButton("fat_md", tr("FAT / SAT checklist", "FAT / SAT 체크시트"), { primary: true }),
    body: html`
      <div class="chips" role="group" aria-label="${tr("Filter", "필터")}">
        ${chip("", tr("All", "전체"), rules.length)}${ORDER.filter(count).map((s) => chip(s, severityName(s), count(s)))}
      </div>
      ${rules.filter((r) => !shown || r.severity === shown).map((r) => html`
        <article class="rule rule-${r.severity}">
          <header>
            ${badge(r.severity, severityName(r.severity))}
            <h3>${korean ? r.title : r.title_en}</h3>
            <span class="tag-pill">${r.target_tag}</span>
            <span class="rule-ref">${r.rule_id} · ${categoryName(r.category)} · ${r.standard_ref}</span>
          </header>
          <p>${korean ? r.detail : r.detail_en}</p>
          <p class="rule-advice">${korean ? r.recommendation : r.recommendation_en}</p>
        </article>`)}`,
  }));
  on(root, "click", "[data-show]", (el) => {
    shown = el.dataset.show;
    refresh();
  });
}
