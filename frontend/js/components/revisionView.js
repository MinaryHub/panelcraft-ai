/** View 07: Project Version Management (Snapshots, Status Promotion, Rollback & ECN Diff) */

import { api } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html } from "../html.js";
import { getLang, t } from "../i18n.js";

const MIN_WAIVER_LEN = 10; // same limit as the server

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
async function askWaiver(errorCount, isKo) {
  if (!errorCount) return "";
  const v = await askForm({
    title: isKo ? `미해결 ERROR ${errorCount}건: 예외 승인` : `${errorCount} open ERROR findings: waiver`,
    message: isKo ? "오류가 남은 설계를 발행하려면 사유가 필요합니다. 사유는 모든 출력 도서와 감사 로그에 기록됩니다." : "A reason is required to release a design with open errors. It is printed on every document and kept in the audit log.",
    fields: [{ name: "reason", label: isKo ? "예외 승인 사유" : "Reason", type: "textarea", required: true, hint: isKo ? `${MIN_WAIVER_LEN}자 이상` : `At least ${MIN_WAIVER_LEN} characters` }],
    submitLabel: isKo ? "사유를 남기고 발행" : "Release with this reason",
    danger: true,
    onSubmit: ({ reason }) => {
      if (reason.trim().length < MIN_WAIVER_LEN) throw new Error(isKo ? `사유를 ${MIN_WAIVER_LEN}자 이상 입력하세요.` : `Enter at least ${MIN_WAIVER_LEN} characters.`);
      return { reason: reason.trim() };
    },
  });
  return v && v.reason;
}

function won(n) {
  return `₩${Number(n || 0).toLocaleString()}`;
}

export async function renderRevisionsView(container, design, onReloadDesign, showToast, me) {
  const { project } = design;
  const [revisions, auditLogs] = await Promise.all([
    api.listRevisions(project.id),
    api.listAuditLogs(project.tenant_id).catch(() => []), // not every role may read the log
  ]);
  const refresh = () => onReloadDesign(design);
  const errorCount = design.rule_checks.filter((c) => c.severity === "ERROR").length;
  const nextVer = nextVersionTag(revisions);
  const isKo = getLang() === "ko";

  const revRows = revisions.length
    ? revisions
        .map(
          (r) => html`
          <tr>
            <td class="mono" style="font-weight:700">${r.version_tag}</td>
            <td>
              <select class="input-inline" data-rev-status="${r.id}" style="font-weight:600;width:118px">
                <option value="Draft" ${r.status === "Draft" ? "selected" : ""}>Draft</option>
                <option value="In Review" ${r.status === "In Review" ? "selected" : ""}>In Review</option>
                <option value="Released" ${r.status === "Released" ? "selected" : ""}>Released</option>
              </select>
            </td>
            <td>${r.summary || "-"}${r.waiver_reason ? html`<div style="font-size:11.5px;color:var(--err-red)">${isKo ? "예외 승인" : "Waiver"}: ${r.waiver_reason}</div>` : ""}</td>
            <td>${r.author}${r.released_by ? html`<div style="font-size:11px;color:var(--ink-muted)">${isKo ? "승인" : "Released by"}: ${r.released_by}</div>` : ""}</td>
            <td class="num">${won(r.bom_total_krw)}</td>
            <td class="num">${r.total_io_points} pt</td>
            <td class="num">${r.error_count === 0 ? html`<span class="sev-badge sev-INFO">0 ERR</span>` : html`<span class="sev-badge sev-ERROR">${r.error_count} ERR</span>`}</td>
            <td class="mono" style="font-size:12px;color:var(--ink-muted)">${r.created_at}</td>
            <td style="white-space:nowrap">
              <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "package_zip", { revision_id: r.id })}">ZIP</a>
              <a class="btn btn-secondary btn-sm" href="${api.exportUrl(project.id, "dossier_html", { revision_id: r.id })}">${isKo ? "계산서" : "Dossier"}</a>
              <button class="btn btn-secondary btn-sm" data-restore-rev="${r.id}" data-rev-tag="${r.version_tag}" type="button">${t("btnRestore")}</button></td>
          </tr>`
        )
    : html`<tr><td colspan="9" style="text-align:center;color:var(--ink-muted);padding:24px">${isKo ? "아직 저장된 리비전이 없습니다. 첫 리비전 스냅샷(Rev.A)을 발행해 보세요." : "No revisions saved yet. Create your first baseline snapshot (Rev.A) above."}</td></tr>`;

  const optionsHtml = revisions
    .map((r) => html`<option value="${r.id}">${r.version_tag} (${r.created_at})</option>`);

  container.innerHTML = html`
    <div class="stack-gap">
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${t("v7SnapTitle")}</h2>
            <p class="panel-subtitle">${t("v7SnapSub")}</p>
          </div>
        </div>
        <div class="panel-body">
          <div class="settings-grid">
            <div class="field-group">
              <label class="field-label" for="revTag">${t("lblRevTag")}</label>
              <input id="revTag" class="input mono" value="${nextVer}" />
            </div>
            <div class="field-group">
              <label class="field-label" for="revStatus">${t("lblRevStatus")}</label>
              <select id="revStatus" class="input">
                <option value="Draft">Draft</option>
                <option value="In Review">In Review</option>
                <option value="Released">Released</option>
              </select>
            </div>
            <div class="field-group">
              <label class="field-label" for="revAuthor">${t("lblAuthor")}</label>
              <input id="revAuthor" class="input" value="${me?.full_name || ""}" ${me ? "disabled" : ""} placeholder="${isKo ? "작성자 이름" : "Your name"}" />
            </div>
            <div class="field-group" style="grid-column:span 2">
              <label class="field-label" for="revSummary">${t("lblSummary")}</label>
              <input id="revSummary" class="input" placeholder="${isKo ? "예: 초도 출도 / 컨베이어 2.2kW 증설 반영" : "e.g., Initial baseline release / Added 2.2kW conveyor"}" />
            </div>
          </div>
          <div style="margin-top:12px;display:flex;justify-content:flex-end">
            <button id="btnSaveRevision" class="btn btn-primary" type="button">${t("btnSaveRev")}</button>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${t("v7HistoryTitle")} (${revisions.length})</h2>
            <p class="panel-subtitle">${t("v7HistorySub")}</p>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>${isKo ? "버전" : "Version"}</th>
                <th>${isKo ? "상태 (승격)" : "Status"}</th>
                <th>${isKo ? "변경 사유" : "Change Notes"}</th>
                <th>${isKo ? "담당자" : "Author"}</th>
                <th class="num">BOM</th>
                <th class="num">PLC I/O</th>
                <th class="num">ERC</th>
                <th>${isKo ? "발행 일시" : "Created"}</th>
                <th>${isKo ? "출도 · 롤백" : "Export · Rollback"}</th>
              </tr>
            </thead>
            <tbody>${revRows}</tbody>
          </table>
        </div>
      </div>

      ${
        revisions.length >= 2
          ? html`
      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${t("v7DiffTitle")}</h2>
            <p class="panel-subtitle">${t("v7DiffSub")}</p>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <select id="diffBase" class="input" style="width:200px">${optionsHtml}</select>
            <span style="font-weight:700">→</span>
            <select id="diffTarget" class="input" style="width:200px">${optionsHtml}</select>
            <button id="btnRunDiff" class="btn btn-secondary btn-sm" type="button">${t("btnRunDiff")}</button>
          </div>
        </div>
        <div class="panel-body" id="diffOutput"></div>
      </div>`
          : ""
      }

      <div class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">${isKo ? "테넌트 워크스페이스 감사 로그 (Audit Trail)" : "Organization Workspace Audit Log"}</h2>
            <p class="panel-subtitle">${isKo ? "설계 수정, 표준 매크로 삽입, 패키지 출도 이력을 조직 단위로 기록합니다." : "Tracks project edits, EPLAN macro insertions, revisions, and package exports per manufacturer tenant."}</p>
          </div>
          <span class="tag-pill">${auditLogs.length} ${isKo ? "건" : "events"}</span>
        </div>
        <div class="table-wrap" style="max-height:260px;overflow-y:auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>${isKo ? "작업" : "Action"}</th>
                <th>${isKo ? "프로젝트" : "Project"}</th>
                <th>${isKo ? "상세 내역" : "Detail"}</th>
                <th>${isKo ? "담당자" : "Actor"}</th>
                <th>${isKo ? "일시" : "Timestamp"}</th>
              </tr>
            </thead>
            <tbody>
              ${
                auditLogs.length
                  ? auditLogs
                      .map(
                        (a) => html`
                      <tr>
                        <td><span class="tag-pill">${a.action}</span></td>
                        <td class="mono">${a.project_id}</td>
                        <td>${a.detail}</td>
                        <td>${a.actor}</td>
                        <td class="mono" style="font-size:11.5px;color:var(--ink-muted)">${a.created_at}</td>
                      </tr>`
                      )
                  : html`<tr><td colspan="5" style="text-align:center;color:var(--ink-muted);padding:18px">${isKo ? "기록된 감사 로그가 아직 없습니다." : "No audit events recorded yet."}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  container.querySelector("#btnSaveRevision").addEventListener("click", async () => {
    const payload = {
      version_tag: container.querySelector("#revTag").value.trim() || nextVer,
      status: container.querySelector("#revStatus").value,
      author: container.querySelector("#revAuthor").value.trim(),
      summary: container.querySelector("#revSummary").value.trim(),
    };
    if (!payload.author) {
      showToast(isKo ? "작성자 이름을 입력하세요." : "Enter the author's name.");
      return;
    }
    try {
      if (payload.status === "Released") {
        payload.waiver_reason = await askWaiver(errorCount, isKo);
        if (payload.waiver_reason === null) return;
      }
      await api.createRevision(project.id, payload);
      showToast(isKo ? `${payload.version_tag} 리비전이 저장되었습니다.` : `Saved revision ${payload.version_tag}.`);
      await refresh();
    } catch (err) {
      showToast(err.message);
    }
  });

  // Status promotion
  container.querySelectorAll("[data-rev-status]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const rev = revisions.find((x) => x.id === sel.dataset.revStatus);
      try {
        const reason = sel.value === "Released" ? await askWaiver(rev.error_count, isKo) : "";
        if (reason !== null) {
          await api.updateRevisionStatus(project.id, rev.id, sel.value, reason);
          showToast(isKo ? `${rev.version_tag}: ${sel.value}` : `${rev.version_tag} is now ${sel.value}.`);
        }
      } catch (err) {
        showToast(err.message);
      }
      await refresh();
    });
  });

  // Snapshot rollback / restore
  container.querySelectorAll("[data-restore-rev]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const { restoreRev: revId, revTag } = btn.dataset;
      const ok = await askConfirm(
        isKo ? `${revTag} 상태로 되돌릴까요?` : `Go back to ${revTag}?`,
        isKo ? "현재 작업본의 부하·설정·배치가 이 리비전 내용으로 바뀝니다. 필요하면 먼저 리비전으로 저장하세요." : "Loads, settings and layout of the working copy are replaced. Save a revision first if you need them.",
        t("btnRestore")
      );
      if (!ok) return;
      try {
        const restored = await api.restoreRevision(project.id, revId);
        showToast(isKo ? `${revTag} 스냅샷 시점으로 복원되었습니다.` : `Restored project state to ${revTag}.`);
        await onReloadDesign(restored);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  if (revisions.length >= 2) {
    const baseSel = container.querySelector("#diffBase");
    const targSel = container.querySelector("#diffTarget");
    baseSel.selectedIndex = 1;
    targSel.selectedIndex = 0;

    const runDiff = async () => {
      let diff;
      try {
        diff = await api.diffRevisions(project.id, baseSel.value, targSel.value);
      } catch (err) {
        showToast(err.message);
        return;
      }
      const out = container.querySelector("#diffOutput");
      const costSign = diff.bom_cost_delta_krw >= 0 ? "+" : "";
      const ioSign = diff.io_points_delta >= 0 ? "+" : "";
      out.innerHTML = html`
        <div class="stack-gap">
          <div style="display:flex;gap:12px;flex-wrap:wrap">
            <span class="tag-pill">${diff.base_version} → ${diff.target_version}</span>
            <span class="tag-pill">BOM Delta: ${costSign}${won(diff.bom_cost_delta_krw)}</span>
            <span class="tag-pill">PLC I/O Delta: ${ioSign}${diff.io_points_delta} pt</span>
          </div>
          ${
            diff.setting_changes.length
              ? html`<div>
                  <h3 style="margin:0 0 8px;font-size:13.5px">${isKo ? "프로젝트 설정 변경" : "Setting Changes"} (${diff.setting_changes.length})</h3>
                  ${diff.setting_changes.map((c) => html`<div style="padding:4px 0"><strong class="mono">${c.field}</strong> ${String(c.before)} → ${String(c.after)}</div>`)}
                </div>`
              : ""
          }
          <div class="grid-2">
            <div>
              <h3 style="margin:0 0 8px;font-size:13.5px">${isKo ? "기능 유닛 변경" : "Load Unit Changes"} (${diff.load_changes.length})</h3>
              ${
                diff.load_changes.length
                  ? diff.load_changes
                      .map(
                        (c) => html`<div style="padding:6px 0;border-bottom:1px solid var(--border-subtle)">
                          <span class="diff-badge diff-${c.type}">${c.type}</span>
                          <strong class="mono" style="margin:0 6px">${c.tag}</strong>
                          <span>${c.detail}</span>
                        </div>`
                      )
                  : html`<span style="color:var(--ink-muted)">${isKo ? "변경 없음" : "No load changes"}</span>`
              }
            </div>
            <div>
              <h3 style="margin:0 0 8px;font-size:13.5px">${isKo ? "BOM 부품 변경" : "BOM Part Changes"} (${diff.bom_changes.length})</h3>
              ${
                diff.bom_changes.length
                  ? diff.bom_changes
                      .map(
                        (b) => html`<div style="padding:6px 0;border-bottom:1px solid var(--border-subtle)">
                          <span class="diff-badge diff-${b.type}">${b.type}</span>
                          <strong class="mono" style="margin:0 6px">${b.part_number}</strong>
                          <span class="mono" style="font-weight:700">${b.qty_delta}</span>
                          <span style="color:var(--ink-muted);font-size:12px"> (${b.spec})</span>
                        </div>`
                      )
                  : html`<span style="color:var(--ink-muted)">${isKo ? "변경 없음" : "No BOM changes"}</span>`
              }
            </div>
          </div>
        </div>
      `;
    };

    container.querySelector("#btnRunDiff").addEventListener("click", runDiff);
    await runDiff();
  }
}
