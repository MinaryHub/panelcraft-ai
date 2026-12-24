/** Sign-in gate, account panel and user administration. */

import { api, getServerUrl, isNativeApp, setAuthToken, setServerUrl } from "../api.js";
import { askConfirm, askForm } from "../dialog.js";
import { html } from "../html.js";
import { getLang } from "../i18n.js";

const tr = (en, ko) => (getLang() === "ko" ? ko : en);
const ROLES = () => [
  ["viewer", tr("Viewer (read-only)", "열람자 (읽기 전용)")],
  ["designer", tr("Designer (edit, draft revisions)", "설계자 (편집·초안 리비전)")],
  ["reviewer", tr("Reviewer (approve and release)", "검토자 (승인·발행)")],
  ["admin", tr("Admin (users and organization)", "관리자 (사용자·조직)")],
];
const PASSWORD_HINT = () => tr("At least 10 characters.", "10자 이상으로 정하세요.");

/** Full-screen sign-in. Resolves once the user is signed in. */
export function showLoginGate(message = "") {
  const gate = document.getElementById("loginGate");
  const form = document.getElementById("loginForm");
  const error = document.getElementById("loginError");
  const server = document.getElementById("loginServer");
  document.getElementById("loginServerField").hidden = !isNativeApp();
  server.value = getServerUrl();
  error.textContent = message;
  error.hidden = !message;
  gate.hidden = false;
  document.getElementById("loginEmail").focus();

  return new Promise((resolve) => {
    form.onsubmit = async (event) => {
      event.preventDefault();
      const button = form.querySelector("[type=submit]");
      button.disabled = true;
      error.hidden = true;
      try {
        if (isNativeApp()) setServerUrl(server.value);
        const res = await api.login(form.email.value.trim(), form.password.value);
        setAuthToken(res.access_token);
        form.password.value = "";
        gate.hidden = true;
        resolve(res.user);
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
      } finally {
        button.disabled = false;
      }
    };
  });
}

export function changePassword() {
  return askForm({
    title: tr("Change password", "비밀번호 변경"),
    fields: [
      { name: "current", label: tr("Current password", "현재 비밀번호"), type: "password", required: true },
      { name: "next", label: tr("New password", "새 비밀번호"), type: "password", required: true, hint: PASSWORD_HINT() },
      { name: "again", label: tr("New password again", "새 비밀번호 확인"), type: "password", required: true },
    ],
    onSubmit: async (v) => {
      if (v.next !== v.again) throw new Error(tr("The new passwords differ.", "새 비밀번호가 서로 다릅니다."));
      const res = await api.changePassword(v.current, v.next);
      setAuthToken(res.access_token);
    },
  });
}

/** User table for administrators. */
export async function renderUserAdmin(container, { tenants, tenantId, me, showToast }) {
  let users;
  try {
    users = await api.listUsers(tenantId);
  } catch {
    container.replaceChildren(); // no permission
    return;
  }
  const refresh = () => renderUserAdmin(container, { tenants, tenantId, me, showToast });
  const org = tenants.find((x) => x.id === tenantId)?.name || tenantId;
  container.innerHTML = html`
    <div class="user-admin">
      <div class="user-admin-head">
        <strong>${tr("Users", "사용자")} · ${org} (${users.length})</strong>
        <button type="button" class="btn btn-secondary btn-sm" data-add>${tr("Add user", "사용자 추가")}</button>
      </div>
      <div class="table-wrap" style="max-height:220px;overflow-y:auto">
        <table class="data-table">
          <tbody>
            ${users.map(
              (u) => html`
              <tr data-user="${u.id}">
                <td><strong>${u.full_name}</strong><br /><span class="mono" style="font-size:11.5px">${u.email}</span></td>
                <td>
                  <select class="input-inline" data-role ${u.id === me?.id ? "disabled" : ""}>
                    ${ROLES().map(([value, text]) => html`<option value="${value}" ${value === u.role ? "selected" : ""}>${text}</option>`)}
                  </select>
                </td>
                <td style="white-space:nowrap">
                  <button type="button" class="btn btn-secondary btn-sm" data-reset>${tr("Reset password", "비밀번호 재설정")}</button>
                  ${u.id === me?.id ? "" : html`<button type="button" class="btn btn-danger-ghost" data-delete>${tr("Delete", "삭제")}</button>`}
                </td>
              </tr>`
            )}
          </tbody>
        </table>
      </div>
    </div>`;

  container.querySelector("[data-add]").addEventListener("click", async () => {
    const done = await askForm({
      title: tr("Add user", "사용자 추가"),
      message: org,
      fields: [
        { name: "email", label: tr("Email", "이메일"), type: "email", required: true },
        { name: "full_name", label: tr("Name", "이름"), required: true },
        { name: "role", label: tr("Role", "권한"), options: ROLES(), value: "designer" },
        { name: "password", label: tr("Initial password", "초기 비밀번호"), type: "password", required: true, hint: PASSWORD_HINT() },
      ],
      onSubmit: (v) => api.createUser({ ...v, tenant_id: tenantId }),
    });
    if (done) await refresh();
  });

  for (const row of container.querySelectorAll("[data-user]")) {
    const user = users.find((u) => u.id === row.dataset.user);
    row.querySelector("[data-role]").addEventListener("change", async (event) => {
      try {
        await api.updateUser(user.id, { role: event.target.value });
        showToast(tr(`${user.full_name}: role changed.`, `${user.full_name}: 권한을 변경했습니다.`));
      } catch (err) {
        showToast(err.message);
      }
      await refresh();
    });
    row.querySelector("[data-reset]").addEventListener("click", async () => {
      const done = await askForm({
        title: tr("Reset password", "비밀번호 재설정"),
        message: `${user.full_name} (${user.email})`,
        fields: [{ name: "new_password", label: tr("New password", "새 비밀번호"), type: "password", required: true, hint: PASSWORD_HINT() }],
        onSubmit: (v) => api.updateUser(user.id, v),
      });
      if (done) showToast(tr("Password reset. The user must sign in again.", "비밀번호를 재설정했습니다. 해당 사용자는 다시 로그인해야 합니다."));
    });
    row.querySelector("[data-delete]")?.addEventListener("click", async () => {
      const ok = await askConfirm(tr("Delete this account?", "이 계정을 삭제할까요?"), `${user.full_name} (${user.email})`, tr("Delete", "삭제"));
      if (!ok) return;
      try {
        await api.deleteUser(user.id);
      } catch (err) {
        showToast(err.message);
      }
      await refresh();
    });
  }
}
