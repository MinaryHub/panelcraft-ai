/** AI engine, MCP server, and version dialogs. */

import { api } from "../api.js";
import { copyText, html, mount, on, openDialog, options, toast, webUrl } from "../dom.js";
import { dateTime, tr } from "../i18n.js";
import { facts, failed, field, loading, select } from "../ui.js";
import { isPlatformAdmin, openTenant, state } from "../workspace.js";


// --- AI engine ---

export function openAiEngine() {
  const tenantId = state.tenantId;
  let stored;
  const dialog = openDialog({
    title: tr("AI engine", "AI 엔진"),
    subtitle: tr("Reads specifications and writes interlock code. All electrical calculations are done without AI.", "사양 해석과 인터록 코드 작성에 사용합니다. 전기 계산에는 AI를 사용하지 않습니다."),
    submit: tr("Save", "저장"),
    cancel: tr("Cancel", "취소"),
    body: loading(),
    onSubmit: async () => {
      await api.saveLlmConfig(tenantId, read());
      toast(tr("Saved.", "저장했습니다."), { type: "success" });
    },
  });
  const body = dialog.el.querySelector(".modal-body");

  const read = () => {
    const key = dialog.value("api_key");
    return {
      ...stored, provider: dialog.value("provider"), base_url: dialog.value("base_url"), model: dialog.value("model"),
      api_key: key, has_api_key: !key && stored.has_api_key && !stored.server_default, timeout_sec: Number(dialog.value("timeout_sec")),
    };
  };
  const show = () => {
    mount(body, html`
      ${field(tr("Engine", "엔진"), select(html`name="provider"`, [
        ["builtin", tr("Built-in, offline", "내장 엔진 (오프라인)")],
        ["ollama", tr("Ollama on your own server", "자체 서버의 Ollama")],
        ["openai_compat", tr("OpenAI-compatible API", "OpenAI 호환 API")],
      ], stored.provider))}
      <div class="stack" id="llmServer">
        ${stored.server_default && html`<p class="muted">${tr("These are the defaults of this server. Saving creates settings for your organization.", "이 서버의 기본값입니다. 저장하면 조직 전용 설정이 만들어집니다.")}</p>`}
        ${field(tr("Address", "주소"), html`<input class="input mono" type="url" name="base_url" value="${stored.base_url}" maxlength="500" required />`,
          tr("For example http://localhost:11434 for Ollama or https://api.openai.com/v1", "예: Ollama는 http://localhost:11434, OpenAI는 https://api.openai.com/v1"))}
        <div class="grid-2">
          ${field(tr("Model", "모델"), html`<input class="input mono" name="model" value="${stored.model}" maxlength="200" required />`)}
          ${field(tr("Timeout (s)", "제한 시간 (초)"), html`<input class="input mono" type="number" name="timeout_sec" value="${stored.timeout_sec}" min="5" max="120" required />`)}
        </div>
        ${field(tr("API key", "API 키"), html`<input class="input mono" type="password" name="api_key" autocomplete="off" maxlength="500" />`,
          stored.has_api_key && !stored.server_default
            ? tr("A key is saved. Leave this empty to keep it. If you change the address, enter the key again.", "저장된 키가 있습니다. 그대로 쓰려면 비워 두세요. 주소를 바꾸면 키를 다시 입력해야 합니다.")
            : tr("Not needed for most local servers. The text of your specifications is sent to this address.", "로컬 서버는 대개 필요 없습니다. 사양 원문이 이 주소로 전송됩니다."))}
        <div><button type="button" class="btn btn-secondary btn-sm" data-action="test">${tr("Test connection", "연결 시험")}</button></div>
        <p id="llmTest" class="muted" aria-live="polite"></p>
      </div>`);
    const provider = dialog.form.elements.provider;
    const toggle = () => {
      const server = body.querySelector("#llmServer");
      server.hidden = provider.value === "builtin";
      server.querySelectorAll("input").forEach((el) => (el.disabled = server.hidden)); // hidden fields must not block saving
    };
    provider.addEventListener("change", toggle);
    toggle();
  };
  on(dialog.el, "click", "[data-action=test]", () =>
    dialog.form.reportValidity() && dialog.busy(async () => {
      const output = body.querySelector("#llmTest");
      output.textContent = tr("Connecting…", "연결 중…");
      try {
        const answer = await api.testLlmConfig(tenantId, read());
        output.textContent = [answer.message, ...(answer.available_models || [])].join(" · ");
      } catch (err) {
        output.textContent = "";
        throw err;
      }
    }));
  dialog.busy(async () => {
    try {
      stored = await api.llmConfig(tenantId);
      show();
    } catch (err) {
      mount(body, failed());
      throw err;
    }
  });
}

// --- MCP ---

function exampleArguments(tool) {
  const project = state.design?.project.id || "";
  const args = {};
  for (const name of tool.inputSchema.required || []) {
    const { type, enum: allowed } = tool.inputSchema.properties[name];
    args[name] = name === "project_id" ? project : allowed ? allowed[0] : type === "string" ? "" : 0;
  }
  return JSON.stringify(args, null, 2);
}

export function openMcp() {
  let info;
  let output = "";
  let transport = "streamable_http";
  const dialog = openDialog({
    title: tr("MCP server", "MCP 서버"),
    subtitle: tr("Connects AI assistants such as Claude Desktop or Cursor to your projects.", "Claude Desktop, Cursor 같은 AI 도구를 프로젝트에 연결합니다."),
    wide: true,
    cancel: tr("Close", "닫기"),
    body: loading(),
  });
  const body = dialog.el.querySelector(".modal-body");
  const config = () => JSON.stringify(info.client_configs[transport === "stdio" ? "claude_desktop_stdio" : transport], null, 2);
  const selected = () => info.tools.find((t) => t.name === dialog.form.elements.tool.value);

  const show = () => {
    mount(body, html`
      ${facts([
        [tr("Address", "주소"), html`<span class="mono">${info.transports.streamable_http}</span>`],
        [tr("Protocol", "프로토콜"), info.protocol_version], [tr("Tools", "도구"), info.tools_count],
      ])}
      <h3>${tr("Client configuration", "클라이언트 설정")}</h3>
      <div class="chips">
        <button type="button" class="chip-btn" data-transport="streamable_http" aria-pressed="${transport === "streamable_http"}">HTTP</button>
        <button type="button" class="chip-btn" data-transport="stdio" aria-pressed="${transport === "stdio"}">${tr("Local program (stdio)", "로컬 실행 (stdio)")}</button>
        <button type="button" class="btn btn-secondary btn-sm" data-action="copy">${tr("Copy", "복사")}</button>
      </div>
      <pre class="code-block" tabindex="0">${config()}</pre>
      <h3>${tr("Try a tool", "도구 실행")}</h3>
      ${field(tr("Tool", "도구"), html`<select class="input mono" name="tool">${options(info.tools.map((t) => [t.name, t.name]))}</select>`)}
      <p class="muted" id="toolText"></p>
      ${field(tr("Arguments (JSON)", "인수 (JSON)"), html`<textarea class="input mono" name="args" rows="6" spellcheck="false"></textarea>`)}
      <div><button type="button" class="btn btn-primary btn-sm" data-action="run">${tr("Run", "실행")}</button></div>
      <pre class="code-block" id="toolOutput" tabindex="0" ${!output && "hidden"}>${output}</pre>`);
    const showTool = () => {
      body.querySelector("#toolText").textContent = selected().description;
      dialog.form.elements.args.value = exampleArguments(selected());
    };
    dialog.form.elements.tool.addEventListener("change", showTool);
    showTool();
  };

  on(dialog.el, "click", "[data-transport]", (el) => {
    transport = el.dataset.transport;
    body.querySelector(".code-block").textContent = config();
    body.querySelectorAll("[data-transport]").forEach((b) => b.setAttribute("aria-pressed", String(b === el)));
  });
  on(dialog.el, "click", "[data-action=copy]", () =>
    dialog.busy(async () => {
      await copyText(config());
      toast(tr("Copied.", "복사했습니다."), { type: "success" });
    }));
  on(dialog.el, "click", "[data-action=run]", () =>
    dialog.busy(async () => {
      const tool = selected();
      const args = JSON.parse(dialog.value("args") || "{}");
      const answer = await api.mcpCall(tool.name, args);
      const text = answer.result?.content?.map((c) => c.text).join("\n") || JSON.stringify(answer.error || answer, null, 2);
      const box = body.querySelector("#toolOutput");
      box.textContent = text;
      box.hidden = false;
      if (!tool.annotations?.readOnlyHint) await openTenant(state.tenantId, state.design?.project.id);
    }));
  dialog.busy(async () => {
    info = await api.mcpInfo();
    show();
  });
}

// --- Version ---

export function openAbout() {
  const { version } = state;
  const links = version.github_links;
  const link = (href, text) => html`<a href="${webUrl(href)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
  const admin = isPlatformAdmin();
  const dialog = openDialog({
    title: `PanelCraft AI ${version.app_version}`,
    subtitle: `${version.os} ${version.arch} · Python ${version.python_version}`,
    submit: admin && tr("Save", "저장"),
    cancel: tr("Close", "닫기"),
    body: html`
      <nav class="link-row">${link(links.new_bug_url, tr("Report a problem", "문제 신고"))}${link(links.new_feature_url, tr("Request a feature", "기능 제안"))}
        ${link(links.discussions_url, tr("Questions", "질문하기"))}${link(links.releases_url, tr("Installers", "설치 파일"))}</nav>
      <h3>${tr("Updates", "업데이트")}</h3>
      <fieldset class="stack" ${!admin && "disabled"}>
        <div class="grid-2">
          ${field(tr("GitHub repository", "GitHub 저장소"), html`<input class="input mono" name="github_repo" value="${version.update_config.github_repo}" pattern="[A-Za-z0-9_.\\-]+/[A-Za-z0-9_.\\-]+" required />`)}
          ${field(tr("Channel", "채널"), select(html`name="channel"`, [["stable", tr("Stable", "안정")], ["beta", tr("Beta", "베타")]], version.update_config.channel))}
        </div>
        <label class="check"><input type="checkbox" name="auto" ${version.update_config.auto_check_on_startup && "checked"} />${tr("Check at startup", "시작할 때 확인")}</label>
      </fieldset>
      <div><button type="button" class="btn btn-secondary btn-sm" data-action="check">${tr("Check now", "지금 확인")}</button></div>
      <div id="updateResult" aria-live="polite"></div>
      <h3>${tr("Changes", "변경 내역")}</h3>
      <div class="changelog" tabindex="0">${version.changelog.map((entry) => html`
        <h4>${entry.version} <span class="muted">${entry.date}</span></h4>
        <ul>${entry.items.map((item) => html`<li>${item.replaceAll("**", "").replaceAll("`", "")}</li>`)}</ul>`)}</div>`,
    onSubmit: async () => {
      version.update_config = await api.saveUpdateConfig(read());
      state.version = await api.version();
      toast(tr("Saved.", "저장했습니다."), { type: "success" });
    },
  });
  const read = () => ({
    github_repo: dialog.value("github_repo"), channel: dialog.value("channel"), auto_check_on_startup: dialog.form.elements.auto.checked,
  });
  on(dialog.el, "click", "[data-action=check]", () =>
    dialog.busy(async () => {
      const update = await api.checkUpdates(admin ? read() : undefined);
      mount(dialog.el.querySelector("#updateResult"), html`
        <p>${update.message} <span class="muted">${dateTime(update.checked_at)}</span></p>
        ${update.assets.length > 0 && html`<ul>${update.assets.map((a) => html`<li>${link(a.download_url, a.name)} (${a.platform}, ${a.size_mb} MB)</li>`)}</ul>`}`);
    }));
}
