/** Step 7: revisions, comparison and the activity log. */

import { api } from "../api.js";
import { confirmDialog, html, mount, on, options, toast } from "../dom.js";
import { dateTime, tr, won } from "../i18n.js";
import { badge, failed, field, loading, panel, revisionStatusName, table } from "../ui.js";
import { can, changeProject, invalidate, refresh, resource, state } from "../workspace.js";

const STATUSES = ["Draft", "In Review", "Released"];
let compared = { projectId: "", base: "", target: "", result: null };

/** Rev.A … Rev.Z, Rev.AA, Rev.AB … */
function nextTag(revisions) {
  const used = new Set(revisions.map((r) => r.version_tag));
  for (let n = 0; ; n += 1) {
    const letters = (n >= 26 ? String.fromCharCode(64 + Math.floor(n / 26)) : "") + String.fromCharCode(65 + (n % 26));
    if (!used.has(`Rev.${letters}`)) return `Rev.${letters}`;
  }
}

const mayChange = (from, to) => can([from, to].includes("Released") ? "release_revision" : "create_revision");

function createPanel(revisions) {
  const statuses = STATUSES.filter((s) => mayChange(s, s));
  return panel({
    title: tr("Create revision", "리비전 만들기"),
    subtitle: tr("Saves the current settings, loads, positions and bill of materials.", "현재 설정·부하·배치·BOM을 그대로 저장합니다."),
    body: html`
      <form id="revisionForm" class="settings-grid">
        ${field(tr("Revision", "리비전"), html`<input class="input mono" name="version_tag" value="${nextTag(revisions)}" maxlength="200" required />`)}
        ${field(tr("Status", "상태"), html`<select class="input" name="status">${options(statuses.map((s) => [s, revisionStatusName(s)]), "Draft")}</select>`)}
        ${state.me.local_workspace && field(tr("Author", "작성자"), html`<input class="input" name="author" id="revisionAuthor" maxlength="200" required />`)}
        ${field(tr("Reason for the change", "변경 사유"), html`<input class="input" name="summary" id="revisionSummary" maxlength="2000" required />`)}
        <div class="field-button"><button type="submit" class="btn btn-primary">${tr("Create", "만들기")}</button></div>
      </form>`,
  });
}

function historyPanel(revisions) {
  const statusCell = (r) => {
    const allowed = STATUSES.filter((s) => s === r.status || (mayChange(r.status, s) && !(s === "Released" && r.error_count)));
    if (allowed.length < 2) return revisionStatusName(r.status);
    return html`<select class="input-inline" data-status="${r.id}" data-key="status-${r.id}" aria-label="${r.version_tag}: ${tr("status", "상태")}">
      ${options(allowed.map((s) => [s, revisionStatusName(s)]), r.status)}</select>`;
  };
  return panel({
    title: tr(`Revisions (${revisions.length})`, `리비전 이력 (${revisions.length})`),
    subtitle: tr("A revision with verification errors cannot be released.", "검증 오류가 있는 리비전은 승인·배포할 수 없습니다."),
    content: table(
      [
        [tr("Revision", "리비전"), "mono"], tr("Status", "상태"), tr("Reason", "변경 사유"), tr("Author", "작성자"), ["BOM", "num"], ["I/O", "num"],
        tr("Checks", "검증"), tr("Created", "작성일"), "",
      ],
      revisions.map((r) => [
        r.version_tag, statusCell(r), r.summary || "–", r.author, won(r.bom_total_krw), r.total_io_points,
        r.error_count ? badge("ERROR", tr(`${r.error_count} errors`, `오류 ${r.error_count}건`)) : badge("INFO", tr("OK", "정상")), dateTime(r.created_at),
        can("rollback_revision") && html`<button type="button" class="btn-link" data-restore="${r.id}">${tr("Restore", "복원")}</button>`,
      ]),
      { empty: tr("No revisions yet.", "저장된 리비전이 없습니다."), scroll: "revisions" },
    ),
  });
}

function changeList(title, changes, describe) {
  return html`<div><h3>${title} (${changes.length})</h3>
    ${changes.length ? html`<ul class="changes">${changes.map((c) => html`<li>${describe(c)}</li>`)}</ul>` : html`<p class="muted">${tr("No changes", "변경 없음")}</p>`}</div>`;
}

function comparison(diff) {
  const kind = (type) => html`<span class="diff-badge diff-${type}">${{ ADDED: tr("Added", "추가"), REMOVED: tr("Removed", "삭제"), MODIFIED: tr("Changed", "변경") }[type]}</span>`;
  const signed = (n, text) => `${n > 0 ? "+" : n < 0 ? "−" : "±"}${text(Math.abs(n))}`;
  return html`
    <p>${diff.base_version} → ${diff.target_version}:
      <strong>BOM ${signed(diff.bom_cost_delta_krw, won)}</strong>, <strong>I/O ${signed(diff.io_points_delta, String)}</strong></p>
    <div class="grid-2">
      ${changeList(tr("Loads", "부하"), diff.load_changes, (c) => html`${kind(c.type)} <strong class="mono">${c.tag}</strong> ${c.detail}`)}
      ${changeList(tr("Parts", "부품"), diff.bom_changes, (c) => html`${kind(c.type)} <strong class="mono">${c.part_number}</strong> <strong>${c.qty_delta}</strong> ${c.spec}`)}
    </div>
    ${diff.setting_changes.length > 0 && changeList(tr("Settings", "설정"), diff.setting_changes, (c) => html`<span class="mono">${c.field}</span>: ${c.from} → ${c.to}`)}`;
}

function comparePanel(revisions) {
  if (revisions.length < 2) return "";
  const entries = revisions.map((r) => [r.id, `${r.version_tag} (${dateTime(r.created_at)})`]);
  return panel({
    title: tr("Compare revisions", "리비전 비교"),
    actions: html`
      <select class="input" id="compareBase" aria-label="${tr("From", "이전")}">${options(entries, compared.base || revisions[1].id)}</select>
      <span aria-hidden="true">→</span>
      <select class="input" id="compareTarget" aria-label="${tr("To", "이후")}">${options(entries, compared.target || revisions[0].id)}</select>
      <button type="button" class="btn btn-secondary btn-sm" data-action="compare">${tr("Compare", "비교")}</button>`,
    body: compared.result ? comparison(compared.result) : html`<p class="muted">${tr("Choose two revisions.", "비교할 리비전 두 개를 선택하세요.")}</p>`,
  });
}

function activityPanel(log) {
  return panel({
    title: tr("Activity", "작업 이력"),
    subtitle: tr("Last 100 changes in the organization", "조직의 최근 변경 100건"),
    content: log === undefined ? loading() : log === null ? failed() : table(
      [tr("Time", "일시"), tr("User", "사용자"), [tr("Project", "프로젝트"), "mono"], tr("Change", "내용")],
      log.map((a) => [dateTime(a.created_at), a.actor, a.project_id, a.detail]),
      { empty: tr("No changes yet.", "기록이 없습니다."), scroll: "activity" },
    ),
  });
}

export function renderRevisions(container, design) {
  const { project } = design;
  const revisions = resource("revisions", project.id, () => api.revisions(project.id));
  const log = resource("audit", project.tenant_id, () => api.audit(project.tenant_id));
  if (compared.projectId !== project.id) compared = { projectId: project.id, base: "", target: "", result: null };

  const root = mount(container, html`
    ${revisions === undefined ? loading() : revisions === null ? failed() : html`
      ${can("create_revision") && createPanel(revisions)}${historyPanel(revisions)}${comparePanel(revisions)}`}
    ${activityPanel(log)}`);

  const run = async (request, message) => {
    try {
      const result = await request();
      invalidate("revisions", "audit");
      if (message) toast(message, { type: "success" });
      refresh();
      return result;
    } catch (err) {
      toast(err.message, { type: "error" });
      refresh();
      return null;
    }
  };

  root.querySelector("#revisionForm")?.addEventListener("submit", (evt) => {
    evt.preventDefault();
    const form = evt.target;
    const body = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
    form.reset();
    run(() => api.createRevision(project.id, body), tr(`Created ${body.version_tag}.`, `${body.version_tag}을(를) 만들었습니다.`));
  });
  on(root, "change", "[data-status]", (el) =>
    run(() => api.setRevisionStatus(project.id, el.dataset.status, el.value), tr("Status changed.", "상태를 변경했습니다.")));
  on(root, "click", "[data-restore]", async (el) => {
    const revision = revisions.find((r) => r.id === el.dataset.restore);
    const sure = await confirmDialog({
      title: tr(`Restore ${revision.version_tag}?`, `${revision.version_tag}(으)로 복원할까요?`),
      message: tr("The current state of the project will be replaced. Create a revision first if you want to keep it.", "현재 프로젝트 내용이 대체됩니다. 보관하려면 먼저 리비전을 만드세요."),
      confirm: tr("Restore", "복원"), cancel: tr("Cancel", "취소"), danger: true,
    });
    if (!sure) return;
    invalidate("audit");
    if (await changeProject((id) => api.restoreRevision(id, revision.id))) {
      toast(tr(`Restored ${revision.version_tag}.`, `${revision.version_tag}(으)로 복원했습니다.`), { type: "success" });
    }
  });
  on(root, "click", "[data-action=compare]", async () => {
    compared.base = root.querySelector("#compareBase").value;
    compared.target = root.querySelector("#compareTarget").value;
    try {
      compared.result = await api.compareRevisions(project.id, compared.base, compared.target);
    } catch (err) {
      toast(err.message, { type: "error" });
    }
    refresh();
  });
}
