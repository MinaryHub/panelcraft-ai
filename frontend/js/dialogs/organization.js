/** Organization profile, members, and creation of organizations. */

import { api } from "../api.js";
import { html, mount, on, openDialog, options, toast } from "../dom.js";
import { roleName, tr } from "../i18n.js";
import { PLCS, STANDARDS, VENDORS, field, loading, select, table } from "../ui.js";
import { refresh, state, tenant } from "../workspace.js";

const ROLES = ["designer", "reviewer", "admin", "viewer"];
const roleHints = () => ({
  designer: tr("edits projects and creates revisions", "프로젝트 편집, 리비전 작성"),
  reviewer: tr("also releases and restores revisions", "편집 + 리비전 승인·배포와 복원"),
  admin: tr("also manages members and settings", "검토자 권한 + 구성원·설정 관리"),
  viewer: tr("reads and downloads", "열람과 내려받기만 가능"),
});

const profileFields = (org) => html`
  <div class="grid-2">
    ${field(tr("Company", "회사명"), html`<input class="input" name="name" value="${org?.name}" maxlength="200" required />`)}
    ${field(tr("Industry", "업종"), html`<input class="input" name="industry" value="${org?.industry}" maxlength="200" />`)}
    ${field(tr("Company name in the title block", "도면 표제란 회사명"), html`<input class="input" name="titleblock_company" value="${org?.titleblock_company}" maxlength="200" />`)}
    ${field(tr("Default standard", "기본 규격"), select(html`name="default_standard"`, STANDARDS, org?.default_standard))}
    ${field(tr("Default vendor", "기본 전장 제조사"), select(html`name="default_vendor"`, VENDORS, org?.default_vendor))}
    ${field(tr("Default PLC", "기본 PLC"), select(html`name="default_plc"`, PLCS, org?.default_plc))}
  </div>`;

async function saveProfile(org, { value }) {
  const body = { ...org };
  for (const name of ["name", "industry", "titleblock_company", "default_standard", "default_vendor", "default_plc"]) body[name] = value(name);
  body.titleblock_company ||= body.name;
  const saved = await api.saveTenant(body);
  state.tenants = await api.tenants();
  return saved;
}

export function openNewOrganization(onCreated) {
  openDialog({
    title: tr("New organization", "새 조직"),
    subtitle: tr("Projects, parts and settings are separate for each organization.", "프로젝트·부품·설정은 조직별로 분리됩니다."),
    body: profileFields(null),
    submit: tr("Create", "만들기"),
    cancel: tr("Cancel", "취소"),
    onSubmit: async (dialog) => {
      const id = `TENANT-${[...crypto.getRandomValues(new Uint8Array(5))].map((b) => b.toString(16).padStart(2, "0")).join("").toUpperCase()}`;
      const saved = await saveProfile({ id }, dialog);
      await onCreated(saved.id);
    },
  });
}

export function openOrganization() {
  const org = tenant();
  const dialog = openDialog({
    title: org.name,
    subtitle: tr("Organization and members", "조직 및 구성원"),
    wide: true,
    submit: tr("Save profile", "조직 정보 저장"),
    cancel: tr("Close", "닫기"),
    body: html`
      ${profileFields(org)}
      <h3>${tr("Members", "구성원")}</h3>
      <div id="memberList">${loading()}</div>
      <div><button type="button" class="btn btn-secondary btn-sm" data-action="add">+ ${tr("Add member", "구성원 추가")}</button></div>`,
    onSubmit: async (d) => {
      await saveProfile(org, d);
      toast(tr("Saved.", "저장했습니다."), { type: "success" });
      refresh();
    },
  });
  const list = dialog.el.querySelector("#memberList");

  const showMembers = async () => {
    const members = await api.members(org.id);
    mount(list, table(
      [tr("Name", "이름"), tr("Email", "이메일"), tr("Role", "역할"), tr("Access", "접근")],
      members.map((m) => [
        m.full_name, m.email,
        html`<select class="input-inline" data-role="${m.id}" aria-label="${m.full_name}: ${tr("role", "역할")}">${options(ROLES.map((r) => [r, roleName(r)]), m.role)}</select>`,
        html`<label class="check"><input type="checkbox" data-active="${m.id}" ${m.is_active && "checked"} />${tr("Active", "사용")}</label>`,
      ]),
      { empty: tr("No members with an account.", "계정이 있는 구성원이 없습니다.") },
    ));
  };
  dialog.busy(showMembers);

  on(list, "change", "[data-role], [data-active]", (el) => {
    const id = el.dataset.role || el.dataset.active;
    const role = list.querySelector(`[data-role="${CSS.escape(id)}"]`).value;
    const is_active = list.querySelector(`[data-active="${CSS.escape(id)}"]`).checked;
    dialog.busy(async () => {
      try {
        await api.changeMember(org.id, id, { role, is_active });
      } finally {
        await showMembers();
      }
    });
  });
  on(dialog.el, "click", "[data-action=add]", () => openNewMember(org.id, () => dialog.busy(showMembers)));
}

function openNewMember(tenantId, onAdded) {
  const hints = roleHints();
  openDialog({
    title: tr("Add member", "구성원 추가"),
    submit: tr("Add", "추가"),
    cancel: tr("Cancel", "취소"),
    body: html`
      ${field(tr("Name", "이름"), html`<input class="input" name="full_name" maxlength="200" required />`)}
      ${field(tr("Email", "이메일"), html`<input class="input" type="email" name="email" autocomplete="off" maxlength="254" required />`)}
      ${field(tr("Role", "역할"), html`<select class="input" name="role">${options(ROLES.map((r) => [r, `${roleName(r)}: ${hints[r]}`]), "designer")}</select>`)}
      ${field(tr("First password", "초기 비밀번호"), html`<input class="input mono" name="password" minlength="10" maxlength="128" autocomplete="off" required />`,
        tr("At least 10 characters. Send it to the member, who can change it in the account menu.", "10자 이상. 구성원에게 전달하면 계정 메뉴에서 바꿀 수 있습니다."))}`,
    onSubmit: async ({ form }) => {
      await api.addMember(tenantId, Object.fromEntries(new FormData(form)));
      onAdded();
    },
  });
}
