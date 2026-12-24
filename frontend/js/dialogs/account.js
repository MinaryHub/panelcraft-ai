/** Sign-in page and account dialog. */

import { api, getServer, isMobileApp, setServer, setToken } from "../api.js";
import { html, mount, on, openDialog, toast } from "../dom.js";
import { getLang, roleName, tr } from "../i18n.js";
import { facts, field } from "../ui.js";
import { state } from "../workspace.js";

const DEMO_LOGINS = [
  ["admin", "admin@panelcraft.ai", "admin1234"],
  ["reviewer", "reviewer@panelcraft.ai", "review1234"],
  ["designer", "designer@panelcraft.ai", "design1234"],
  ["viewer", "viewer@panelcraft.ai", "view1234"],
];

const password = (name, autocomplete, isNew) =>
  html`<input class="input" type="password" name="${name}" autocomplete="${autocomplete}" maxlength="128" ${isNew && html`minlength="10"`} required />`;
const newPasswordHint = () => tr("At least 10 characters", "10자 이상");

const loginFields = () => html`
  ${field(tr("Email", "이메일"), html`<input class="input" type="email" name="email" autocomplete="username" maxlength="254" required />`)}
  ${field(tr("Password", "비밀번호"), password("password", "current-password"))}`;

const registerFields = () => html`
  ${field(tr("Company", "회사명"), html`<input class="input" name="organization_name" autocomplete="organization" maxlength="200" required />`)}
  ${field(tr("Your name", "이름"), html`<input class="input" name="full_name" autocomplete="name" maxlength="200" required />`)}
  ${field(tr("Email", "이메일"), html`<input class="input" type="email" name="email" autocomplete="username" maxlength="254" required />`)}
  ${field(tr("Password", "비밀번호"), password("password", "new-password", true), newPasswordHint())}`;

const brand = html`<div class="brand"><img class="brand-icon" src="/icons/icon-64.png" alt="" width="36" height="36" /><span class="brand-title">PanelCraft AI</span></div>`;

/** Full page. ``onDone`` runs once the user has a session, ``onLanguage`` after a language switch. */
export function renderSignIn(container, { signupAllowed, message, onDone, onLanguage }) {
  let registering = false;

  const show = () => {
    const root = mount(container, html`
      <main class="sign-in">
        <form class="sign-in-card stack">
          ${brand}
          <h1>${registering ? tr("Create an account for your company", "회사 계정 만들기") : tr("Sign in", "로그인")}</h1>
          ${message && !registering && html`<p class="muted">${message}</p>`}
          ${registering ? registerFields() : loginFields()}
          <p class="modal-error" role="alert" hidden></p>
          <button type="submit" class="btn btn-primary">${registering ? tr("Create account", "계정 만들기") : tr("Sign in", "로그인")}</button>
          ${signupAllowed
            ? html`<button type="button" class="btn-link" data-action="switch">${registering ? tr("I already have an account", "이미 계정이 있습니다") : tr("Create an account for a new company", "새 회사 계정 만들기")}</button>
                ${registering && html`<p class="muted small">${tr("To join a company that already uses PanelCraft AI, ask its administrator for an account.", "이미 사용 중인 회사에 참여하려면 해당 회사 관리자에게 계정을 요청하세요.")}</p>`}`
            : html`<p class="muted small">${tr("Ask your administrator for an account.", "계정은 관리자에게 요청하세요.")}</p>`}
          <div class="sign-in-footer">
            <button type="button" class="btn-link" data-action="language">${getLang() === "ko" ? "English" : "한국어"}</button>
            ${isMobileApp && html`<button type="button" class="btn-link" data-action="server">${tr("Change server", "서버 변경")}</button>`}
          </div>
        </form>
      </main>`, "page");

    const form = root.querySelector("form");
    const error = root.querySelector(".modal-error");
    form.addEventListener("submit", async (evt) => {
      evt.preventDefault();
      const values = Object.fromEntries(new FormData(form));
      const button = form.querySelector("[type=submit]");
      button.disabled = true;
      error.hidden = true;
      try {
        const session = registering ? await api.register(values) : await api.login(values.email, values.password);
        setToken(session.access_token);
        await onDone();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        button.disabled = false;
      }
    });
    on(root, "click", "[data-action]", (el) => {
      if (el.dataset.action === "language") onLanguage();
      else if (el.dataset.action === "server") renderServerSetup(container, onDone);
      else {
        registering = !registering;
        show();
      }
    });
    form.querySelector("input").focus();
  };
  show();
}

/** The mobile app asks once for the address of the server. */
export function renderServerSetup(container, onDone, message = "") {
  const root = mount(container, html`
    <main class="sign-in">
      <form class="sign-in-card stack">
        ${brand}
        <h1>${tr("Connect to your server", "서버 연결")}</h1>
        ${message && html`<p class="modal-error" role="alert">${message}</p>`}
        ${field(tr("Server address", "서버 주소"), html`<input class="input mono" type="url" name="server" value="${getServer()}" placeholder="https://panelcraft.example.com" pattern="https://.+" required />`,
          tr("Starts with https://. Your administrator can tell you the address.", "https://로 시작합니다. 주소는 관리자에게 문의하세요."))}
        <button type="submit" class="btn btn-primary">${tr("Connect", "연결")}</button>
      </form>
    </main>`, "page");
  root.querySelector("form").addEventListener("submit", (evt) => {
    evt.preventDefault();
    setToken("");
    setServer(evt.target.elements.server.value.trim());
    onDone();
  });
}

/** ``onSession`` reloads the workspace after the user changed. */
export function openAccount(onSession) {
  const { me } = state;
  const user = me.user;
  const dialog = openDialog({
    title: tr("Account", "계정"),
    submit: user && tr("Change password", "비밀번호 변경"),
    cancel: tr("Close", "닫기"),
    body: html`
      ${user
        ? html`${facts([
            [tr("Name", "이름"), user.full_name], [tr("Email", "이메일"), user.email], [tr("Role", "역할"), roleName(user.role)],
            [tr("Organization", "조직"), state.tenants.find((t) => t.id === user.tenant_id)?.name || user.tenant_id],
          ])}
          <h3>${tr("Change password", "비밀번호 변경")}</h3>
          ${field(tr("Current password", "현재 비밀번호"), password("current", "current-password"))}
          ${field(tr("New password", "새 비밀번호"), password("fresh", "new-password", true), `${newPasswordHint()}. ${tr("All other sessions will be signed out.", "다른 기기의 로그인은 모두 해제됩니다.")}`)}`
        : html`<p>${tr("You are using the local workspace on this computer. It needs no account and has all permissions.", "이 컴퓨터의 로컬 작업공간을 사용 중입니다. 계정이 필요 없으며 모든 권한을 가집니다.")}</p>`}
      ${me.demo_accounts && html`
        <h3>${tr("Try the roles", "역할 체험")}</h3>
        <p class="muted">${tr("Demo accounts exist only on this computer.", "데모 계정은 이 컴퓨터에서만 동작합니다.")}</p>
        <div class="chips">${DEMO_LOGINS.map(([role], i) => html`<button type="button" class="chip-btn" data-demo="${i}">${roleName(role)}</button>`)}</div>`}`,
    onSubmit: async ({ value }) => {
      const session = await api.changePassword(value("current"), value("fresh"));
      setToken(session.access_token);
      toast(tr("Password changed.", "비밀번호를 변경했습니다."), { type: "success" });
    },
  });
  if (user) {
    const signOut = document.createElement("button");
    signOut.type = "button";
    signOut.className = "btn btn-secondary";
    signOut.textContent = tr("Sign out", "로그아웃");
    signOut.addEventListener("click", () => {
      setToken("");
      dialog.close();
      onSession();
    });
    dialog.el.querySelector(".modal-extra").append(signOut);
  }
  on(dialog.el, "click", "[data-demo]", (el) =>
    dialog.busy(async () => {
      const [, email, secret] = DEMO_LOGINS[el.dataset.demo];
      setToken((await api.login(email, secret)).access_token);
      dialog.close();
      await onSession();
    }));
}
