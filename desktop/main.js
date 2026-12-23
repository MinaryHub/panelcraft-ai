/**
 * PanelCraft AI — Electron main process.
 *
 * Starts the bundled Python backend on 127.0.0.1, shows a splash screen until it answers
 * /api/health, then loads the web UI. Hardened per the Electron security checklist:
 * sandboxed renderers, context isolation, no Node in pages, navigation locked to the app
 * origin, external links opened in the OS browser, permission requests denied.
 *
 * Per-user files (never the install directory):
 *   <userData>/data/panelcraft.db      project database (PANELCRAFT_DB_PATH)
 *   <logs>/backend.log, main.log       logs (<userData>/logs on Windows/Linux, ~/Library/Logs on macOS)
 *   <userData>/desktop-state.json      window bounds and the preferred local port
 */

"use strict";

const { app, BrowserWindow, Menu, dialog, nativeTheme, screen, session, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");

const APP_NAME = "PanelCraft AI";
const APP_ID = "ai.panelcraft.desktop";
const REPO_URL = "https://github.com/MinaryHub/panelcraft-ai";
// A fixed port keeps the page origin stable, so UI preferences kept in localStorage
// (language, theme, column layout) survive restarts. Falls back to a free port if taken.
const DEFAULT_PORT = 47821;
const BACKEND_START_TIMEOUT_MS = 90_000; // first launch after install can be slow (AV scans)
const BACKEND_STOP_TIMEOUT_MS = 6_000;
const LOG_MAX_BYTES = 5 * 1024 * 1024;
const LOG_KEEP = 3;
const UPDATE_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
const ALLOWED_PERMISSIONS = new Set(["clipboard-sanitized-write"]); // navigator.clipboard.writeText
const EXTERNAL_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

const devToolsAllowed = !app.isPackaged || process.env.PANELCRAFT_DEVTOOLS === "1";
const isKo = () => String(app.getLocale() || "").toLowerCase().startsWith("ko");
const tr = (en, ko) => (isKo() ? ko : en);

// ---------------------------------------------------------------------------
// Single instance — a second launch focuses the running window instead.
// ---------------------------------------------------------------------------
if (!app.requestSingleInstanceLock()) {
  app.quit();
  return; // CommonJS module scope: nothing else may run in the second instance
}

// Sandbox every renderer. Skipped only when Chromium's OS sandbox is explicitly disabled
// (`--no-sandbox`, e.g. running as root in a container), which enableSandbox() would override.
if (!app.commandLine.hasSwitch("no-sandbox")) app.enableSandbox();
if (process.platform === "win32") app.setAppUserModelId(APP_ID);
app.setAppLogsPath();

const paths = {
  userData: app.getPath("userData"),
  logs: app.getPath("logs"),
  get data() {
    return path.join(this.userData, "data");
  },
  get db() {
    return process.env.PANELCRAFT_DB_PATH || path.join(this.data, "panelcraft.db");
  },
  get backendLog() {
    return path.join(this.logs, "backend.log");
  },
  get mainLog() {
    return path.join(this.logs, "main.log");
  },
  get state() {
    return path.join(this.userData, "desktop-state.json");
  },
};

// ---------------------------------------------------------------------------
// Logging (size-rotated: file, file.1 … file.N)
// ---------------------------------------------------------------------------
function rotateLog(file) {
  try {
    if (fs.statSync(file).size < LOG_MAX_BYTES) return;
  } catch {
    return;
  }
  for (let i = LOG_KEEP - 1; i >= 1; i--) {
    try {
      fs.renameSync(`${file}.${i}`, `${file}.${i + 1}`);
    } catch {
      /* generation does not exist */
    }
  }
  try {
    fs.renameSync(file, `${file}.1`);
  } catch {
    /* ignore */
  }
}

function log(level, ...parts) {
  const text = parts
    .map((p) => (p instanceof Error ? p.stack || p.message : typeof p === "string" ? p : JSON.stringify(p)))
    .join(" ");
  const line = `${new Date().toISOString()} [${level}] ${text}\n`;
  if (!app.isPackaged) process.stdout.write(line);
  try {
    fs.appendFileSync(paths.mainLog, line);
  } catch {
    /* logging must never crash the app */
  }
}

try {
  fs.mkdirSync(paths.logs, { recursive: true });
  fs.mkdirSync(path.dirname(paths.db), { recursive: true });
} catch (err) {
  console.error(err); // surfaces later through the startup-failure dialog
}
rotateLog(paths.mainLog);
process.on("uncaughtException", (err) => log("error", "uncaughtException", err));
process.on("unhandledRejection", (err) => log("error", "unhandledRejection", err));

// ---------------------------------------------------------------------------
// Persistent desktop state
// ---------------------------------------------------------------------------
let state = {};
try {
  state = JSON.parse(fs.readFileSync(paths.state, "utf8")) || {};
} catch {
  state = {};
}

function saveState() {
  try {
    const tmp = `${paths.state}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(state, null, 2));
    fs.renameSync(tmp, paths.state);
  } catch (err) {
    log("warn", "could not save desktop state", err);
  }
}

function restoredBounds() {
  const defaults = { width: 1440, height: 920 };
  const saved = state.window;
  if (!saved || !Number.isFinite(saved.width) || !Number.isFinite(saved.height)) return defaults;
  const bounds = { width: Math.max(1024, saved.width), height: Math.max(680, saved.height) };
  if (Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
    // Restore the position only if the title bar would be on a connected display.
    const visible = screen
      .getAllDisplays()
      .some(
        ({ workArea: a }) =>
          saved.x + 100 < a.x + a.width && saved.x + bounds.width - 100 > a.x && saved.y >= a.y - 10 && saved.y + 40 < a.y + a.height
      );
    if (visible) Object.assign(bounds, { x: saved.x, y: saved.y });
  }
  return bounds;
}

function rememberWindow(win) {
  if (!win || win.isDestroyed()) return;
  const b = win.getNormalBounds();
  state.window = { x: b.x, y: b.y, width: b.width, height: b.height, maximized: win.isMaximized() };
  saveState();
}

// ---------------------------------------------------------------------------
// Backend process
// ---------------------------------------------------------------------------
const backend = { proc: null, port: 0, origin: "", stopping: false };
let mainWindow = null;
let quitting = false;

const isRunning = (proc) => Boolean(proc?.pid) && proc.exitCode === null && proc.signalCode === null;

function canListen(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once("error", () => resolve(null));
    srv.listen(port, "127.0.0.1", () => {
      const chosen = srv.address().port;
      srv.close(() => resolve(chosen));
    });
  });
}

async function choosePort() {
  const preferred = Number(state.port) || DEFAULT_PORT;
  const port = (await canListen(preferred)) || (await canListen(0));
  if (!port) throw new Error("No free local TCP port is available.");
  if (port !== state.port) {
    state.port = port;
    saveState();
  }
  return port;
}

function backendCommand(port) {
  const args = ["--host", "127.0.0.1", "--port", String(port), "--exit-with-stdin", "--log-file", paths.backendLog];
  if (app.isPackaged) {
    const bin = process.platform === "win32" ? "panelcraft-backend.exe" : "panelcraft-backend";
    const root = path.join(process.resourcesPath, "backend");
    // One-folder PyInstaller bundle (current) or the older one-file layout.
    const candidates = [path.join(root, "panelcraft-backend", bin), path.join(root, bin)];
    const cmd = candidates.find((c) => fs.existsSync(c));
    if (!cmd) throw new Error(`Backend executable not found in ${root}`);
    return { cmd, args, cwd: path.dirname(cmd) };
  }
  const repoRoot = path.resolve(__dirname, "..");
  const py = process.env.PANELCRAFT_PYTHON || (process.platform === "win32" ? "python" : "python3");
  return { cmd: py, args: [path.join(repoRoot, "packaging", "run_backend.py"), ...args], cwd: repoRoot };
}

function healthOk(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout: 2000 }, (res) => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", (c) => (body += c));
      res.on("end", () => resolve(res.statusCode === 200 && body.includes('"status"')));
    });
    req.on("timeout", () => req.destroy());
    req.on("error", () => resolve(false));
  });
}

async function waitForBackend(proc, port) {
  const deadline = Date.now() + BACKEND_START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (!isRunning(proc)) throw new Error(`The engine exited during startup (code ${proc.exitCode ?? proc.signalCode}).`);
    if (await healthOk(port)) return;
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`The engine did not answer within ${Math.round(BACKEND_START_TIMEOUT_MS / 1000)} s.`);
}

async function startBackend() {
  const port = await choosePort();
  const { cmd, args, cwd } = backendCommand(port);
  rotateLog(paths.backendLog);
  let logFd = null;
  try {
    logFd = fs.openSync(paths.backendLog, "a");
    fs.writeSync(logFd, `\n===== ${new Date().toISOString()} backend v${app.getVersion()} on port ${port} =====\n`);
  } catch (err) {
    log("warn", "cannot open backend log", err);
  }
  const out = app.isPackaged ? (logFd ?? "ignore") : "inherit";
  log("info", `starting backend: ${cmd} (port ${port}, db ${paths.db})`);

  let proc;
  try {
    proc = spawn(cmd, args, {
      cwd,
      stdio: ["pipe", out, out],
      windowsHide: true,
      env: {
        ...process.env,
        PANELCRAFT_DB_PATH: paths.db,
        PANELCRAFT_DESKTOP: "1",
        PYTHONUNBUFFERED: "1",
        PYTHONIOENCODING: "utf-8",
      },
    });
  } finally {
    if (logFd !== null) fs.closeSync(logFd); // the child keeps its own handle
  }

  Object.assign(backend, { proc, port, origin: `http://127.0.0.1:${port}`, stopping: false });
  const spawnError = new Promise((_, reject) => proc.once("error", reject));
  proc.stdin.on("error", () => {}); // EPIPE when the backend is already gone
  proc.once("exit", (code, signal) => {
    log(code === 0 || backend.stopping ? "info" : "error", `backend exited (code ${code}, signal ${signal})`);
    if (!quitting && !backend.stopping && backend.proc === proc && !booting) onBackendCrashed(code ?? signal);
  });

  await Promise.race([waitForBackend(proc, port), spawnError]);
  log("info", `backend ready at ${backend.origin}`);
  return backend.origin;
}

function stopBackend() {
  const proc = backend.proc;
  if (!isRunning(proc)) return Promise.resolve();
  backend.stopping = true;
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      log("warn", "backend did not stop in time; killing it");
      try {
        proc.kill("SIGKILL");
      } catch {
        /* already gone */
      }
      resolve();
    }, BACKEND_STOP_TIMEOUT_MS);
    proc.once("exit", () => {
      clearTimeout(timer);
      resolve();
    });
    // Closing stdin is the graceful signal on every OS (Windows has no SIGTERM);
    // SIGTERM is uvicorn's native graceful-shutdown signal on macOS/Linux.
    try {
      proc.stdin.end();
    } catch {
      /* ignore */
    }
    if (process.platform !== "win32") {
      try {
        proc.kill("SIGTERM");
      } catch {
        /* ignore */
      }
    }
  });
}

// ---------------------------------------------------------------------------
// Failure handling
// ---------------------------------------------------------------------------
async function failureDialog({ message, detail }) {
  for (;;) {
    const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
    const opts = {
      type: "error",
      title: APP_NAME,
      message,
      detail: `${detail}\n\n${tr("Log file", "로그 파일")}:\n${paths.backendLog}`,
      buttons: [tr("Restart", "다시 시작"), tr("Open Logs Folder", "로그 폴더 열기"), tr("Quit", "종료")],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    };
    const { response } = parent ? await dialog.showMessageBox(parent, opts) : await dialog.showMessageBox(opts);
    if (response === 1) {
      await shell.openPath(paths.logs);
      continue;
    }
    return response === 0 ? "restart" : "quit";
  }
}

async function onBackendCrashed(code) {
  const choice = await failureDialog({
    message: tr("The PanelCraft AI engine stopped unexpectedly.", "PanelCraft AI 설계 엔진이 예기치 않게 종료되었습니다."),
    detail: tr(`Exit code: ${code}. Changes that were already saved are kept.`, `종료 코드: ${code}. 이미 저장된 변경 내용은 유지됩니다.`),
  });
  if (choice === "restart") await boot();
  else app.quit();
}

// ---------------------------------------------------------------------------
// Web contents hardening
// ---------------------------------------------------------------------------
function isAppUrl(url) {
  try {
    return Boolean(backend.origin) && new URL(url).origin === backend.origin;
  } catch {
    return false;
  }
}

function openExternalSafe(url) {
  try {
    if (EXTERNAL_PROTOCOLS.has(new URL(url).protocol)) {
      shell.openExternal(url).catch((err) => log("warn", "openExternal failed", err));
      return;
    }
  } catch {
    /* malformed URL */
  }
  log("warn", `blocked navigation to ${String(url).slice(0, 200)}`);
}

function windowBackground() {
  return nativeTheme.shouldUseDarkColors ? "#0b1222" : "#f3f5f9";
}

function secureWebPreferences(extra = {}) {
  return {
    contextIsolation: true,
    nodeIntegration: false,
    nodeIntegrationInWorker: false,
    nodeIntegrationInSubFrames: false,
    sandbox: true,
    webSecurity: true,
    allowRunningInsecureContent: false,
    webviewTag: false,
    navigateOnDragDrop: false,
    spellcheck: false,
    devTools: devToolsAllowed,
    ...extra,
  };
}

app.on("web-contents-created", (_event, contents) => {
  contents.on("will-attach-webview", (e) => e.preventDefault());
  const guard = (e, url) => {
    if (isAppUrl(url)) return;
    e.preventDefault();
    openExternalSafe(url);
  };
  contents.on("will-navigate", guard);
  contents.on("will-redirect", guard);
  contents.setWindowOpenHandler(({ url }) => {
    // Same-origin pages (e.g. the printable calculation report) open in an app window.
    if (isAppUrl(url)) {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          autoHideMenuBar: true,
          backgroundColor: windowBackground(),
          webPreferences: secureWebPreferences(),
        },
      };
    }
    openExternalSafe(url);
    return { action: "deny" };
  });
  contents.on("render-process-gone", (_e, details) => {
    log("error", "renderer gone", details);
    if (details.reason === "clean-exit" || quitting || contents.isDestroyed()) return;
    dialog
      .showMessageBox({
        type: "warning",
        title: APP_NAME,
        message: tr("The window stopped responding and will be reloaded.", "창이 응답하지 않아 다시 불러옵니다."),
        buttons: [tr("Reload", "다시 불러오기")],
      })
      .then(() => !contents.isDestroyed() && contents.reload());
  });
});

function setupSession() {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((wc, permission, callback, details) => {
    const ok = ALLOWED_PERMISSIONS.has(permission) && isAppUrl(details?.requestingUrl || wc.getURL());
    if (!ok) log("info", `denied permission request: ${permission}`);
    callback(ok);
  });
  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin) => ALLOWED_PERMISSIONS.has(permission) && isAppUrl(requestingOrigin));
  if (typeof ses.setDevicePermissionHandler === "function") ses.setDevicePermissionHandler(() => false);
}

// ---------------------------------------------------------------------------
// Windows
// ---------------------------------------------------------------------------
const SPLASH = path.join(__dirname, "splash.html");

function createWindow() {
  const win = new BrowserWindow({
    ...restoredBounds(),
    minWidth: 1024,
    minHeight: 680,
    show: false,
    title: APP_NAME,
    backgroundColor: windowBackground(),
    icon: process.platform === "linux" ? path.join(__dirname, "build", "icon.png") : undefined,
    webPreferences: secureWebPreferences({
      preload: path.join(__dirname, "preload.js"),
      additionalArguments: [`--panelcraft-version=${app.getVersion()}`],
    }),
  });
  if (state.window?.maximized) win.maximize();
  win.once("ready-to-show", () => win.show());
  win.on("close", () => rememberWindow(win));
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
  });
  win.loadFile(SPLASH).catch((err) => log("warn", "splash load failed", err));
  mainWindow = win;
  return win;
}

async function loadApp(win) {
  if (!win || win.isDestroyed()) return;
  try {
    await win.loadURL(`${backend.origin}/`);
  } catch (err) {
    // ERR_ABORTED is expected when the page navigates during load.
    if (!String(err?.message).includes("ERR_ABORTED")) log("error", "loading the app failed", err);
  }
}

let booting = null;
function boot() {
  if (booting) return booting;
  booting = (async () => {
    for (;;) {
      const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : createWindow();
      // Restarting after a crash: show the splash again instead of a dead page.
      if (isAppUrl(win.webContents.getURL())) await win.loadFile(SPLASH).catch(() => {});
      try {
        await stopBackend();
        await startBackend();
        await loadApp(mainWindow);
        return;
      } catch (err) {
        log("error", "backend startup failed", err);
        await stopBackend();
        const choice = await failureDialog({
          message: tr("PanelCraft AI could not start its design engine.", "PanelCraft AI 설계 엔진을 시작하지 못했습니다."),
          detail: String(err?.message || err),
        });
        if (choice !== "restart") {
          app.quit();
          return;
        }
      }
    }
  })().finally(() => {
    booting = null;
  });
  return booting;
}

// ---------------------------------------------------------------------------
// Menu
// ---------------------------------------------------------------------------
function bugReportUrl() {
  // Issue forms prefill fields from query parameters named after the field ids.
  const q = new URLSearchParams({
    template: "bug_report.yml",
    version: `v${app.getVersion()}`,
    os: `${process.platform} ${typeof process.getSystemVersion === "function" ? process.getSystemVersion() : ""} (${process.arch})`,
  });
  return `${REPO_URL}/issues/new?${q}`;
}

function showAbout() {
  const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
  const opts = {
    type: "info",
    title: tr(`About ${APP_NAME}`, `${APP_NAME} 정보`),
    message: `${APP_NAME} v${app.getVersion()}`,
    detail: [
      tr("Industrial electrical & control panel design automation.", "산업용 전기·제어반 설계 자동화"),
      "",
      `Electron ${process.versions.electron} · Chromium ${process.versions.chrome} · Node ${process.versions.node}`,
      `${process.platform} ${process.arch}`,
      "",
      `${tr("Data", "데이터")}: ${paths.db}`,
      `${tr("Logs", "로그")}: ${paths.logs}`,
      "",
      "Copyright © 2026 PanelCraft AI Contributors · MIT License",
    ].join("\n"),
    buttons: ["OK"],
    noLink: true,
  };
  return parent ? dialog.showMessageBox(parent, opts) : dialog.showMessageBox(opts);
}

function buildMenu() {
  const isMac = process.platform === "darwin";
  const updates = { label: tr("Check for Updates…", "업데이트 확인…"), click: () => checkForUpdates(true), visible: updaterSupported() };
  const about = { label: tr(`About ${APP_NAME}`, `${APP_NAME} 정보`), click: showAbout };
  const openLogs = { label: tr("Open Logs Folder", "로그 폴더 열기"), click: () => shell.openPath(paths.logs) };
  const template = [
    ...(isMac
      ? [
          {
            label: APP_NAME,
            submenu: [
              about,
              updates,
              { type: "separator" },
              { role: "services" },
              { type: "separator" },
              { role: "hide" },
              { role: "hideOthers" },
              { role: "unhide" },
              { type: "separator" },
              { role: "quit" },
            ],
          },
        ]
      : []),
    {
      label: tr("&File", "파일(&F)"),
      submenu: [
        { label: tr("Open Data Folder", "데이터 폴더 열기"), click: () => shell.openPath(path.dirname(paths.db)) },
        openLogs,
        { type: "separator" },
        isMac ? { role: "close" } : { role: "quit", label: tr("E&xit", "끝내기(&X)") },
      ],
    },
    { role: "editMenu" },
    {
      label: tr("&View", "보기(&V)"),
      submenu: [
        { role: "reload" },
        ...(devToolsAllowed ? [{ role: "forceReload" }, { role: "toggleDevTools" }] : []),
        { type: "separator" },
        { role: "resetZoom" },
        { role: "zoomIn" },
        { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
      ],
    },
    { role: "windowMenu" },
    {
      role: "help",
      label: tr("&Help", "도움말(&H)"),
      submenu: [
        { label: tr("Documentation", "문서"), click: () => openExternalSafe(`${REPO_URL}#readme`) },
        { label: tr("Release Notes", "릴리스 노트"), click: () => openExternalSafe(`${REPO_URL}/releases`) },
        { label: tr("Community Q&A", "커뮤니티 Q&A"), click: () => openExternalSafe(`${REPO_URL}/discussions`) },
        { type: "separator" },
        { label: tr("Report an Issue…", "문제 신고…"), click: () => openExternalSafe(bugReportUrl()) },
        openLogs,
        ...(isMac ? [] : [{ type: "separator" }, updates, about]),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ---------------------------------------------------------------------------
// Auto-update (GitHub Releases via electron-updater)
// ---------------------------------------------------------------------------
let autoUpdater = null;
let manualCheck = false;

function updaterSupported() {
  if (!app.isPackaged || process.env.PANELCRAFT_DISABLE_UPDATES === "1") return false;
  if (process.env.PORTABLE_EXECUTABLE_DIR) return false; // Windows portable build cannot self-update
  if (process.platform === "linux" && !process.env.APPIMAGE) return false; // .deb: updated by the package manager
  return true;
}

function updaterDialog(opts) {
  const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
  return parent ? dialog.showMessageBox(parent, opts) : dialog.showMessageBox(opts);
}

function setupAutoUpdater() {
  if (!updaterSupported() || autoUpdater) return;
  try {
    ({ autoUpdater } = require("electron-updater"));
  } catch (err) {
    log("warn", "electron-updater unavailable", err);
    return;
  }
  autoUpdater.logger = {
    info: (m) => log("info", "[updater]", String(m)),
    warn: (m) => log("warn", "[updater]", String(m)),
    error: (m) => log("error", "[updater]", String(m)),
    debug: () => {},
  };
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;

  autoUpdater.on("update-not-available", () => {
    if (!manualCheck) return;
    manualCheck = false;
    updaterDialog({ type: "info", title: APP_NAME, message: tr(`You're up to date (v${app.getVersion()}).`, `최신 버전입니다 (v${app.getVersion()}).`) });
  });
  autoUpdater.on("error", (err) => {
    if (!manualCheck) return;
    manualCheck = false;
    updaterDialog({
      type: "warning",
      title: APP_NAME,
      message: tr("Could not check for updates.", "업데이트를 확인하지 못했습니다."),
      detail: String(err?.message || err).slice(0, 500),
    });
  });
  autoUpdater.on("update-downloaded", async (info) => {
    manualCheck = false;
    const { response } = await updaterDialog({
      type: "info",
      buttons: [tr("Restart & Update", "재시작 후 업데이트"), tr("Later", "나중에")],
      defaultId: 0,
      cancelId: 1,
      title: tr(`${APP_NAME} Update Ready`, `${APP_NAME} 업데이트 준비 완료`),
      message: tr(
        `Version ${info.version} has been downloaded. Restart now to apply the update?`,
        `버전 ${info.version}을(를) 내려받았습니다. 지금 재시작하여 적용할까요?`
      ),
      detail: tr("Otherwise it is installed the next time you quit.", "지금 하지 않으면 다음 종료 시 설치됩니다."),
    });
    if (response !== 0) return;
    quitting = true;
    if (mainWindow && !mainWindow.isDestroyed()) rememberWindow(mainWindow);
    await stopBackend(); // release file locks in the install dir before the installer runs
    backend.proc = null;
    autoUpdater.quitAndInstall();
  });

  setTimeout(() => checkForUpdates(false), 10_000);
  setInterval(() => checkForUpdates(false), UPDATE_CHECK_INTERVAL_MS);
}

function checkForUpdates(manual) {
  if (!autoUpdater) return;
  manualCheck = manual;
  autoUpdater.checkForUpdates().catch((err) => log("warn", "update check failed", err));
}

// ---------------------------------------------------------------------------
// App lifecycle
// ---------------------------------------------------------------------------
function activate() {
  if (BrowserWindow.getAllWindows().length) return;
  if (isRunning(backend.proc) && !booting) loadApp(createWindow());
  else boot();
}

app.on("second-instance", () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  } else if (app.isReady()) {
    activate();
  }
});

app.whenReady().then(() => {
  log("info", `${APP_NAME} v${app.getVersion()} starting (${process.platform} ${process.arch}, packaged=${app.isPackaged})`);
  if (process.platform === "darwin") {
    app.setAboutPanelOptions({ applicationName: APP_NAME, applicationVersion: app.getVersion(), copyright: "© 2026 PanelCraft AI Contributors" });
  }
  setupSession();
  buildMenu();
  createWindow();
  boot().then(setupAutoUpdater);
  app.on("activate", activate);
});

app.on("window-all-closed", () => {
  // macOS keeps the app (and its engine) running until Quit; elsewhere closing the window quits.
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", (event) => {
  quitting = true;
  if (!isRunning(backend.proc)) return;
  event.preventDefault();
  stopBackend().finally(() => {
    backend.proc = null;
    app.quit();
  });
});
