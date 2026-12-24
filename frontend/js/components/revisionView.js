/** Step 7: save a revision, release it, compare and go back. */

import { api } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html } from "../html.js";
import { tr } from "../i18n.js";
import { fold, optionTags, won } from "../ui.js";

const MIN_WAIVER_LEN = 10; // same limit as the server
const STATUSES = () => [
  ["Draft", tr("Draft", "초안")],
  ["In Review", tr("In review", "검토 중")],
  ["Released", tr("Released", "발행")],
];

/** Rev.A ... Rev.Z, Rev.AA ...: the first letter code that is not used yet. */
function nextVersionTag(revisions) {
  const used = new Set(revisions.map((r) => r.version_tag));
  for (let n = 1; ; n += 1) {
    let code = "";
    for (let k = n; k > 0; k = Math.floor((k - 1) / 26)) code = String.fromCharCode(65 + ((k - 1) % 26)) + code;
    if (!used.has(`Rev.${code}`)) return `Rev.${code}`;
  }
}

/** Releasing a design with open ERROR findings needs a written reason. Returns null if the user cancels. */
async function askWaiver(errorCount) {
  if (!errorCount) return "";
  const v = await askForm({
    title: tr(`Release with ${errorCount} open errors?`, `오류 ${errorCount}건이 남은 채로 발행할까요?`),
    message: tr("A reason is required. It is printed on every document and kept in the change log.", "사유가 필요합니다. 사유는 모든 출력 도서와 변경 기록에 남습니다."),
    fields: [{ name: "reason", label: tr("Reason", "예외 승인 사유"), type: "textarea", required: true, hint: tr(`At least ${MIN_WAIVER_LEN} characters`, `${MIN_WAIVER_LEN}자 이상`) }],
    submitLabel: tr("Release with this reason", "사유를 남기고 발행"),
    danger: true,
    onSubmit: ({ reason }) => {
      if (reason.trim().length < MIN_WAIVER_LEN) throw new Error(tr(`Enter at least ${MIN_WAIVER_LEN} characters.`, `사유를 ${MIN_WAIVER_LEN}자 이상 입력하세요.`));
      return { reason: reason.trim() };
    },
  });
  return v && v.reason;
}

const signed = (n, text) => `${n >= 0 ? "+" : "−"}${text(Math.abs(n))}`;

function diffHtml(diff) {
  const kind = { ADDED: tr("added", "추가"), REMOVED: tr("removed", "삭제"), MODIFIED: tr("changed", "변경") };
  const list = (title, rows) => html`
    <div>
      <h3 style="margin:0 0 6px;font-size:13.5px">${title} ${rows.length}</h3>
      ${rows.length ? rows.map((row) => html`<div style="padding:5px 0;border-bottom:1px solid var(--border-subtle)">${row}</div>`) : html`<span class="text-muted">${tr("No changes", "변경 없음")}</span>`}
    </div>`;
  const badge = (type) => html`<span class="diff-badge diff-${type}">${kind[type] ?? type}</span>`;
  return html`
    <div class="stack-gap">
      <div>${tr("Material", "자재비")} <b>${signed(diff.bom_cost_delta_krw, won)}</b> · ${tr("PLC points", "PLC 접점")} <b>${signed(diff.io_points_delta, String)}</b></div>
      <div class="grid-2">
        ${list(tr("Loads", "부하"), diff.load_changes.map((c) => html`${badge(c.type)} <b class="mono">${c.tag}</b> ${c.detail}`))}
        ${list(tr("Parts", "부품"), diff.bom_changes.map((b) => html`${badge(b.type)} <b class="mono">${b.part_number}</b> ${b.qty_delta} <span class="sub-text">${b.spec}</span>`))}
      </div>
      ${diff.setting_changes.length ? list(tr("Design conditions", "설계 조건"), diff.setting_changes.map((c) => html`<b class="mono">${c.field}</b> ${String(c.before)} → ${String(c.after)}`)) : ""}
    </div>`;
}

export async function renderRevisionsView(container, design, onReloadDesign, showToast, me) {
  const { project } = design;
  const [revisions, auditLogs] = await Promise.all([
    api.listRevisions(project.id),
    api.listAuditLogs(project.tenant_id).catch(() => null), // not every role may read the log
  ]);
  const refresh = () => onReloadDesign(design);
  const errorCount = design.rule_checks.filter((c) => c.severity === "ERROR").length;
  const nextVer = nextVersionTag(revisions);
  const statuses = STATUSES();

  const history = html`
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>${tr("Revision", "리비전")}</th>
            <th>${tr("Status", "상태")}</th>
            <th>${tr("What changed", "변경 내용")}</th>
            <th>${tr("By", "작성자")}</th>
            <th class="num">${tr("Material", "자재비")}</th>
            <th class="num">${tr("Errors", "오류")}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          ${revisions.map(
            (r) => html`
            <tr>
              <td><b class="mono">${r.version_tag}</b><div class="sub-text">${r.created_at.replace("T", " ").slice(0, 16)}</div></td>
              <td><select class="input-inline" data-rev-status="${r.id}" style="width:104px" aria-label="${tr("Status", "상태")}">${optionTags(statuses, r.status)}</select></td>
              <td>${r.summary || "-"}${r.waiver_reason ? html`<div class="sub-text text-err">${tr("Released with open errors", "예외 승인")}: ${r.waiver_reason}</div>` : ""}</td>
              <td>${r.author}${r.released_by ? html`<div class="sub-text">${tr("Released by", "발행")}: ${r.released_by}</div>` : ""}</td>
              <td class="num">${won(r.bom_total_krw)}</td>
              <td class="num">${r.error_count ? html`<b class="text-err">${r.error_count}</b>` : html`<span class="text-ok">0</span>`}</td>
              <td style="white-space:nowrap">
                <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "package_zip", { revision_id: r.id })}">${tr("All files", "전체 묶음")}</a>
                <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "dossier_html", { revision_id: r.id })}">${tr("Report", "계산서")}</a>
                <button class="btn btn-secondary btn-sm" data-restore-rev="${r.id}" data-rev-tag="${r.version_tag}" type="button">${tr("Go back to this", "되돌리기")}</button>
              </td>
            </tr>`
          )}
        </tbody>
      </table>
    </div>`;

  const revOptions = (value) => optionTags(revisions.map((r) => [r.id, r.version_tag]), value);

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${tr("Save the current design as a revision", "지금 설계를 리비전으로 저장")}</h2>
            <p class="panel-subtitle">${tr("The revision keeps its drawings and lists, even if the design changes later.", "나중에 설계를 바꿔도 이때의 도면과 목록이 그대로 남습니다.")}</p>
          </div>
          ${errorCount ? html`<button type="button" class="check-btn err" data-go="verify">${tr(`${errorCount} errors open →`, `남은 오류 ${errorCount}건 →`)}</button>` : ""}
        </div>
        <div class="panel-body">
          <div class="settings-grid">
            <label class="field-group"><span class="field-label">${tr("Revision", "리비전")}</span><input id="revTag" class="input mono" value="${nextVer}" /></label>
            <label class="field-group"><span class="field-label">${tr("Status", "상태")}</span><select id="revStatus" class="input">${optionTags(statuses, "Draft")}</select></label>
            <label class="field-group" ${me ? "hidden" : ""}><span class="field-label">${tr("By", "작성자")}</span><input id="revAuthor" class="input" value="${me?.full_name || ""}" /></label>
            <label class="field-group" style="grid-column:span 2"><span class="field-label">${tr("What changed", "변경 내용")}</span><input id="revSummary" class="input" placeholder="${tr("e.g. conveyor changed to 2.2 kW", "예: 컨베이어 2.2kW로 변경")}" /></label>
          </div>
          <div class="btn-row" style="margin-top:14px"><button id="btnSaveRevision" class="btn btn-primary" type="button">${tr("Save revision", "리비전 저장")}</button></div>
        </div>
      </div>

      ${revisions.length ? html`<div class="panel"><div class="panel-header"><h2 class="panel-title">${tr("Saved revisions", "저장한 리비전")} <span class="text-muted">${revisions.length}</span></h2></div>${history}</div>` : ""}

      ${
        revisions.length >= 2
          ? fold(
              "diff",
              tr("Compare revisions", "리비전 비교"),
              "",
              html`
              <div class="btn-row" style="margin-bottom:14px">
                <select id="diffBase" class="input" style="width:140px" aria-label="${tr("From", "이전")}">${revOptions(revisions[1].id)}</select>
                →
                <select id="diffTarget" class="input" style="width:140px" aria-label="${tr("To", "이후")}">${revOptions(revisions[0].id)}</select>
              </div>
              <div id="diffOutput"></div>`
            )
          : ""
      }

      ${
        auditLogs?.length
          ? fold(
              "audit",
              tr("Change log", "변경 기록"),
              tr("Who changed what in this organization", "조직 안에서 누가 무엇을 바꿨는지"),
              html`
              <div class="table-wrap" style="max-height:360px;overflow-y:auto">
                <table class="data-table">
                  <thead><tr><th>${tr("Time", "일시")}</th><th>${tr("By", "담당자")}</th><th>${tr("Project", "프로젝트")}</th><th>${tr("Action", "작업")}</th><th>${tr("Detail", "내용")}</th></tr></thead>
                  <tbody>
                    ${auditLogs.map(
                      (a) => html`
                      <tr>
                        <td style="white-space:nowrap">${a.created_at.replace("T", " ").slice(0, 16)}</td>
                        <td>${a.actor}</td>
                        <td class="mono">${a.project_id}</td>
                        <td class="mono sub-text">${a.action}</td>
                        <td>${a.detail}</td>
                      </tr>`
                    )}
                  </tbody>
                </table>
              </div>`
            )
          : ""
      }
    </div>`;

  container.querySelector("#btnSaveRevision").addEventListener("click", async () => {
    const value = (id) => container.querySelector(`#${id}`).value.trim();
    const payload = { version_tag: value("revTag") || nextVer, status: value("revStatus"), author: value("revAuthor"), summary: value("revSummary") };
    if (!payload.author) {
      showToast(tr("Enter who saves this revision.", "작성자 이름을 입력하세요."));
      return;
    }
    try {
      if (payload.status === "Released") {
        payload.waiver_reason = await askWaiver(errorCount);
        if (payload.waiver_reason === null) return;
      }
      await api.createRevision(project.id, payload);
      showToast(tr(`${payload.version_tag} saved.`, `${payload.version_tag} 저장했습니다.`));
      await refresh();
    } catch (err) {
      showToast(err.message);
    }
  });

  container.querySelectorAll("[data-rev-status]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const rev = revisions.find((x) => x.id === sel.dataset.revStatus);
      try {
        const reason = sel.value === "Released" ? await askWaiver(rev.error_count) : "";
        if (reason !== null) {
          await api.updateRevisionStatus(project.id, rev.id, sel.value, reason);
          showToast(`${rev.version_tag}: ${statuses.find(([v]) => v === sel.value)[1]}`);
        }
      } catch (err) {
        showToast(err.message);
      }
      await refresh();
    });
  });

  container.querySelectorAll("[data-restore-rev]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const { restoreRev: revId, revTag } = btn.dataset;
      const ok = await askConfirm(
        tr(`Go back to ${revTag}?`, `${revTag} 상태로 되돌릴까요?`),
        tr("Loads, conditions and layout of the current design are replaced. Save a revision first if you need them.", "지금 설계의 부하·조건·배치가 이 리비전 내용으로 바뀝니다. 필요하면 먼저 리비전으로 저장하세요."),
        tr("Go back", "되돌리기")
      );
      if (!ok) return;
      try {
        await onReloadDesign(await api.restoreRevision(project.id, revId));
        showToast(tr(`Back at ${revTag}.`, `${revTag} 상태로 되돌렸습니다.`));
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  if (revisions.length >= 2) {
    const [base, target, out] = ["#diffBase", "#diffTarget", "#diffOutput"].map((x) => container.querySelector(x));
    const compare = async () => {
      try {
        out.innerHTML = diffHtml(await api.diffRevisions(project.id, base.value, target.value));
      } catch (err) {
        out.textContent = err.message;
      }
    };
    base.addEventListener("change", compare);
    target.addEventListener("change", compare);
    await compare();
  }
}
