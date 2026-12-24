/** Step 6: findings of the automatic checks, most urgent first, each with a way to the place where it is fixed. */

import { api } from "../api.js";
import { html } from "../html.js";
import { t, tr } from "../i18n.js";
import { fold } from "../ui.js";

/** Rules that are solved in the design conditions of step 1. */
const CONDITION_RULES = ["ERC-005", "ERC-011", "ERC-012", "THM-001", "DRC-002"];

/** Where a finding is fixed: step, name for the button, loads to mark, sections to open. Null if there is nothing to fix. */
function placeToFix({ rule_id: id, target_tag: target, recommendation }, loadTags) {
  const go = (tab, name, tags = "", folds = "") => ({ tab, name, tags, folds });
  if (id === "ERC-PASS") return null;
  if (id.startsWith("LAY")) return go("layout", t("navLayout"));
  if (id === "BOM-002" || recommendation.includes("사내 부품 DB")) return go("library", t("navLibrary"));
  const tags = target.split(", ").filter((x) => loadTags.has(x));
  if (tags.length) return go("loads", tags.length === 1 ? tags[0] : t("navLoads"), tags.join(","));
  if (CONDITION_RULES.includes(id)) return go("loads", tr("Design conditions", "설계 조건"), "", "conditions conditions-more");
  if (target.startsWith("PLC")) return go("io", t("navIo"));
  if (target === "BOM") return go("bom", t("navBom"));
  return go("loads", t("navLoads"));
}

export function renderVerifyView(container, design) {
  const { project, rule_checks: rules } = design;
  const loadTags = new Set(project.loads.map((u) => u.tag));
  const bySeverity = (severity) => rules.filter((r) => r.severity === severity);
  const [errors, warnings, infos] = ["ERROR", "WARNING", "INFO"].map(bySeverity);

  const card = (r) => {
    const place = placeToFix(r, loadTags);
    return html`
      <article class="rule-row ${r.severity}">
        <div>
          <span class="rule-title">${r.title}</span>
          <span class="rule-ref">${r.target_tag} · ${r.standard_ref} · ${r.rule_id}</span>
          <p>${r.detail}</p>
          <p class="rule-rec">→ ${r.recommendation}</p>
        </div>
        ${place ? html`<button type="button" class="btn btn-secondary btn-sm" data-go="${place.tab}" data-go-tag="${place.tags}" data-go-open="${place.folds}">${tr(`Go to ${place.name}`, `${place.name} 열기`)}</button>` : ""}
      </article>`;
  };
  const group = (title, cls, items) => (items.length ? html`<section class="rule-group"><h3 class="${cls}">${title} ${items.length}</h3>${items.map(card)}</section>` : "");

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${
              errors.length
                ? tr(`${errors.length} errors must be fixed before release`, `발행 전에 고쳐야 할 오류 ${errors.length}건`)
                : warnings.length
                  ? tr(`No errors. ${warnings.length} points to review.`, `오류 없음. 확인할 주의 ${warnings.length}건`)
                  : tr("No errors or warnings", "오류와 주의 없음")
            }</h2>
            <p class="panel-subtitle">${tr("Automatic checks do not replace the review by the responsible engineer.", "자동 검사는 책임 기술자의 검토를 대신하지 않습니다.")}</p>
          </div>
          <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "fat_md")}">${tr("FAT/SAT checklist", "시운전 점검표")}</a>
        </div>
        ${
          errors.length || warnings.length
            ? html`<div class="panel-body stack-gap">
                ${group(tr("Fix", "고치기"), "text-err", errors)}
                ${group(tr("Review", "확인하기"), "text-warn", warnings)}
              </div>`
            : ""
        }
      </div>
      ${infos.length ? fold("infos", tr("For information", "참고 사항"), tr(`${infos.length} items`, `${infos.length}건`), infos.map(card)) : ""}
    </div>`;
}
